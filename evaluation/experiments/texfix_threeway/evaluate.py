"""Dual-oracle evaluation for the three-way agent experiment (multi-rep).

Oracle 1 (compile): does the output compile under the target engine?
Oracle 2 (checklist): do the task-required structures appear in the output source?

Aggregates over reps and reports per-condition compile rate (with binomial CI),
checklist mean +/- std, a joint "compile AND full-checklist" rate, and paired
statistical tests (McNemar for compile, paired t for checklist).

Usage:
  uv run python experiments/texfix_threeway/evaluate.py <runs_dir>
"""
import re
import subprocess
import tempfile
import sys
import json
import math
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "src"))

from experiments.texfix_threeway.tasks import TASKS, checklist_for


def compile_typst(src: str, timeout: float = 30.0) -> bool:
    if not src or not src.strip():
        return False
    with tempfile.TemporaryDirectory() as tmp:
        tf = Path(tmp) / "doc.typ"
        tf.write_text(src, encoding="utf-8")
        try:
            r = subprocess.run(
                ["typst", "compile", str(tf)],
                capture_output=True, timeout=timeout,
                encoding="utf-8", errors="replace", cwd=tmp,
            )
            return r.returncode == 0
        except Exception:
            return False


def compile_latex(src: str, timeout: float = 60.0) -> bool:
    if not src or not src.strip():
        return False
    with tempfile.TemporaryDirectory() as tmp:
        tf = Path(tmp) / "doc.tex"
        tf.write_text(src, encoding="utf-8")
        try:
            r = subprocess.run(
                ["xelatex", "-interaction=nonstopmode", "-halt-on-error",
                 "-no-shell-escape", str(tf.name)],
                capture_output=True, timeout=timeout,
                encoding="utf-8", errors="replace", cwd=tmp,
            )
            return r.returncode == 0
        except Exception:
            return False


def checklist_score(src: str, fmt: str, task: dict):
    """Return (score 0..1, per-item detail)."""
    items = checklist_for(task, fmt)
    detail = {}
    for it in items:
        try:
            cnt = len(re.findall(it["regex"], src))
        except re.error:
            cnt = 0
        detail[it["key"]] = {
            "label": it["label"],
            "count": cnt,
            "min": it["min"],
            "hit": cnt >= it["min"],
        }
    hit = sum(1 for d in detail.values() if d["hit"])
    return (hit / len(items)) if items else 0.0, detail


def evaluate_output(src: str, fmt: str, task: dict):
    compiles = compile_typst(src) if fmt == "typst" else compile_latex(src)
    ck_score, ck_detail = checklist_score(src, fmt, task)
    return {
        "compile": compiles,
        "checklist_score": ck_score,
        "checklist": ck_detail,
    }


def binomial_ci(k, n, z=1.96):
    """Wilson score interval for a proportion."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def mcnemar_exact_p(b, c):
    """Two-sided exact McNemar p-value for discordant counts b, c."""
    n = b + c
    if n == 0:
        return 1.0
    m = max(b, c)
    # P(X >= m) under Binomial(n, 0.5), doubled for two-sided.
    tail = 0.0
    for k in range(m, n + 1):
        tail += math.comb(n, k) * (0.5 ** n)
    return min(1.0, 2 * tail)


def paired_t_p(diffs):
    """Two-sided paired t-test p-value (normal approximation is fine for n large)."""
    n = len(diffs)
    if n < 2:
        return 1.0
    mean = sum(diffs) / n
    var = sum((d - mean) ** 2 for d in diffs) / (n - 1)
    if var == 0:
        return 0.0 if mean != 0 else 1.0
    t = mean / math.sqrt(var / n)
    # normal approximation to t with n-1 df (fine for n >= 30)
    z = abs(t)
    # approximate two-sided p via erf
    p = math.erfc(z / math.sqrt(2))
    return p


def main():
    runs_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if runs_dir is None:
        print("usage: evaluate.py <runs_dir>")
        return

    # Collect per (task, condition, rep) results.
    per_run = []  # list of dicts
    results = {}
    for task in TASKS:
        tid = task["id"]
        results[tid] = {}
        for cond, fmt, fname in [
            ("bare_typst", "typst", "output.typ"),
            ("compat_typst", "typst", "translated.typ"),
            ("bare_latex", "latex", "output.tex"),
        ]:
            cond_dir = runs_dir / tid / cond
            reps = {}
            rep_dirs = sorted(cond_dir.glob("rep*"), key=lambda p: int(p.name[3:])) if cond_dir.exists() else []
            for rdir in rep_dirs:
                f = rdir / fname
                if not f.exists():
                    reps[rdir.name] = {"missing": True}
                    continue
                src = f.read_text(encoding="utf-8")
                r = evaluate_output(src, fmt, task)
                reps[rdir.name] = r
                per_run.append({
                    "task": tid, "condition": cond, "rep": rdir.name,
                    "compile": r["compile"], "checklist_score": r["checklist_score"],
                })
            results[tid][cond] = reps

    out = runs_dir / "results.json"
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out}")

    # Aggregate per condition.
    conds = ["bare_typst", "compat_typst", "bare_latex"]
    agg = {}
    for cond in conds:
        rows = [r for r in per_run if r["condition"] == cond and "compile" in r]
        n = len(rows)
        comp = sum(r["compile"] for r in rows)
        ck = [r["checklist_score"] for r in rows]
        ck_mean = sum(ck) / n if n else 0.0
        ck_std = math.sqrt(sum((x - ck_mean) ** 2 for x in ck) / n) if n else 0.0
        joint = sum(1 for r in rows if r["compile"] and r["checklist_score"] >= 1.0)
        lo, hi = binomial_ci(comp, n)
        agg[cond] = {"n": n, "compile": comp, "checklist_mean": ck_mean,
                     "checklist_std": ck_std, "joint": joint,
                     "ci": (lo, hi)}

    print()
    print(f"{'condition':14s} {'compile':>16s} {'checklist':>16s} {'joint(full)':>13s}")
    for cond in conds:
        a = agg[cond]
        lo, hi = a["ci"]
        print(f"{cond:14s} {a['compile']:>3d}/{a['n']:<3d} {a['compile']/a['n']:>5.0%} [{lo:.0%}-{hi:.0%}]  "
              f"{a['checklist_mean']:.2f}±{a['checklist_std']:.2f}   "
              f"{a['joint']}/{a['n']} ({a['joint']/a['n']:.0%})")

    # Paired tests (compile): McNemar between conditions on shared (task, rep) units.
    print("\nPaired compile tests (McNemar exact, 2-sided):")
    for ca, cb in [("bare_typst", "compat_typst"), ("compat_typst", "bare_latex"), ("bare_typst", "bare_latex")]:
        key = {(r["task"], r["rep"]): r["compile"] for r in per_run if r["condition"] == ca}
        rows_b = {(r["task"], r["rep"]): r["compile"] for r in per_run if r["condition"] == cb}
        b = c = 0
        for k in key:
            if k not in rows_b:
                continue
            a_ok, b_ok = key[k], rows_b[k]
            if a_ok and not b_ok:
                b += 1
            elif not a_ok and b_ok:
                c += 1
        p = mcnemar_exact_p(b, c)
        print(f"  {ca} vs {cb}: discordant {ca}-only={b}, {cb}-only={c}, p={p:.4f}")

    # Paired checklist test.
    print("\nPaired checklist tests (paired t, 2-sided):")
    for ca, cb in [("bare_typst", "compat_typst"), ("compat_typst", "bare_latex"), ("bare_typst", "bare_latex")]:
        a_map = {(r["task"], r["rep"]): r["checklist_score"] for r in per_run if r["condition"] == ca}
        b_map = {(r["task"], r["rep"]): r["checklist_score"] for r in per_run if r["condition"] == cb}
        diffs = [a_map[k] - b_map[k] for k in a_map if k in b_map]
        p = paired_t_p(diffs)
        md = sum(diffs) / len(diffs) if diffs else 0.0
        print(f"  {ca} vs {cb}: mean diff={md:+.3f} (n={len(diffs)}), p={p:.4f}")

    # Per-task compile table.
    print("\nPer-task compile (out of 3 reps):")
    print(f"{'task':6s} " + "".join(f"{c:>12s}" for c in conds))
    for task in TASKS:
        tid = task["id"]
        line = f"{tid:6s} "
        for cond in conds:
            k = sum(1 for r in per_run if r["task"] == tid and r["condition"] == cond and r["compile"])
            line += f"{k:>9d}/3   "
        print(line)

    # Per-task checklist table (mean over reps).
    print("\nPer-task checklist mean (over 3 reps):")
    print(f"{'task':6s} " + "".join(f"{c:>12s}" for c in conds))
    for task in TASKS:
        tid = task["id"]
        line = f"{tid:6s} "
        for cond in conds:
            cks = [r["checklist_score"] for r in per_run if r["task"] == tid and r["condition"] == cond]
            m = sum(cks) / len(cks) if cks else float("nan")
            line += f"{m:>12.2f}"
        print(line)

    # Save aggregate summary.
    summary = {c: {**agg[c], "ci": list(agg[c]["ci"])} for c in conds}
    (runs_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nwrote {runs_dir / 'summary.json'}")


if __name__ == "__main__":
    main()
