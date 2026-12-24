"""Dual-oracle evaluation for the 5-condition full-loop pilot.

Evaluates every manifest run on the file it actually delivers:
  bare_latex   -> document.tex   (latex)
  bare_typst   -> document.typ   (typst)
  typst_guide  -> document.typ   (typst)
  typst_retry  -> document.typ   (typst)
  compat_typst -> document.typ   (typst)  [written by translate.py]

Combines with per-run cost.json (tokens + wall-clock) if present, records
results.json, and prints per-condition compile / checklist / joint tables plus
paired McNemar statistics.

Usage:
  uv run python experiments/texfix_5cond/evaluate.py
"""
from __future__ import annotations
import json
import re
import sys
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent / "texfix_threeway"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from tasks import TASKS, checklist_for
from experiments.texfix_threeway.evaluate import (
    compile_typst, compile_latex, binomial_ci, mcnemar_exact_p, paired_t_p,
)

COND_FMT = {
    "bare_latex":    ("document.tex", "latex"),
    "bare_typst":    ("document.typ", "typst"),
    "typst_guide":   ("document.typ", "typst"),
    "typst_retry":   ("document.typ", "typst"),
    "compat_typst":  ("document.typ", "typst"),
    "typst_skill":   ("document.typ", "typst"),
}
CONDITIONS = list(COND_FMT)


def checklist_score(src: str, fmt: str, task: dict):
    items = checklist_for(task, fmt)
    detail = {}
    for it in items:
        try:
            cnt = len(re.findall(it["regex"], src))
        except re.error:
            cnt = 0
        detail[it["key"]] = {
            "label": it["label"], "count": cnt, "min": it["min"],
            "hit": cnt >= it["min"],
        }
    hit = sum(1 for d in detail.values() if d["hit"])
    return (hit / len(items)) if items else 0.0, detail


def evaluate_output(src: str, fmt: str, task: dict):
    compiles = compile_typst(src) if fmt == "typst" else compile_latex(src)
    ck_score, ck_detail = checklist_score(src, fmt, task)
    return {"compile": compiles, "checklist_score": ck_score, "checklist": ck_detail}


def load_costs(fname="costs.json"):
    """Load per-run {task, condition, rep} -> {tokens, wall_s} if present."""
    fp = HERE / fname
    if not fp.exists():
        return {}
    return json.loads(fp.read_text(encoding="utf-8"))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="manifest.json")
    ap.add_argument("--costs", default="costs.json")
    ap.add_argument("--out", default="results.json")
    args = ap.parse_args()
    costs = load_costs(args.costs)
    manifest = json.loads((HERE / args.manifest).read_text(encoding="utf-8"))
    tasks_by_id = {t["id"]: t for t in TASKS}

    per_run = []
    results = {}
    for m in manifest:
        tid, cond, rep = m["task"], m["condition"], m["rep"]
        task = tasks_by_id[tid]
        results.setdefault(tid, {}).setdefault(cond, {})
        rdir = Path(m["dir"])
        if not rdir.is_absolute():
            rdir = ROOT / rdir
        fname, fmt = COND_FMT[cond]
        f = rdir / fname
        r = {"missing": not f.exists()}
        if f.exists():
            src = f.read_text(encoding="utf-8")
            ev = evaluate_output(src, fmt, task)
            r = {**ev, "part": fname}
        cost = costs.get(f"{tid}|{cond}|{rep}", {})
        r["cost"] = cost
        results[tid][cond][f"rep{rep}"] = r
        per_run.append({"task": tid, "condition": cond, "rep": rep,
                        "compile": r.get("compile"), "checklist_score": r.get("checklist_score"),
                        **r.get("cost", {})})

    out = HERE / args.out
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out}")

    # aggregate
    print("\n== per-condition (present runs only) ==")
    print(f"{'condition':14s} {'n':>3s} {'compile':>9s} {'checklist':>12s} {'joint_pass':>12s} {'tokens':>12s} {'wall(s)':>9s}")
    agg = {}
    for cond in CONDITIONS:
        rows = [r for r in per_run if r["condition"] == cond]
        valid = [r for r in rows if r.get("compile") is not None]
        n = len(valid)
        if n == 0:
            agg[cond] = {"n": 0, "compile": 0, "checklist_mean": float("nan"), "joint": 0,
                         "tokens": 0, "wall_s": 0}
            print(f"{cond:14s} {0:3d}  (no documents yet)")
            continue
        comp = sum(r["compile"] for r in valid)
        ck = [r["checklist_score"] for r in valid]
        ck_mean = sum(ck) / len(ck) if ck else float("nan")
        joint = sum(1 for r in valid if r["compile"] and r["checklist_score"] >= 1.0)
        tok = sum(r.get("tokens", 0) for r in valid)
        wall = sum(r.get("wall_s", 0) for r in valid)
        lo, hi = binomial_ci(comp, n)
        agg[cond] = {"n": n, "compile": comp, "checklist_mean": ck_mean, "joint": joint,
                     "tokens": tok, "wall_s": wall}
        print(f"{cond:14s} {n:3d} {comp:>3d}/{n:<3d} {comp/n:>4.0%} "
              f"{ck_mean:>10.2f} {joint:>6d}/{n:<4d}{joint/n:>4.0%} "
              f"{tok:>12,} {wall:>9.1f}")

    summary_out = HERE / args.out.replace("results", "summary")
    summary_out.write_text(json.dumps(agg, indent=2), encoding="utf-8")

    # per-task compile (only tasks with any present run)
    print("\n== per-task compile (present/total-run-slots) ==")
    print(f"{'task':6s} " + "".join(f"{c:>14s}" for c in CONDITIONS))
    for t in TASKS:
        tid = t["id"]
        line = f"{tid:6s} "
        for cond in CONDITIONS:
            valid = [r for r in per_run if r["task"] == tid and r["condition"] == cond and r.get("compile") is not None]
            if not valid:
                line += f"{'':>10s}--    "
                continue
            k = sum(1 for r in valid if r["compile"])
            line += f"{k:>8d}/{len(valid):<3d}   "
        print(line)

    # paired McNemar on compile (all conditions vs compat_typst)
    print("\n== paired compile tests (McNemar exact, 2-sided) ==")
    for ca, cb in [("bare_typst", "compat_typst"),
                   ("typst_guide", "compat_typst"),
                   ("typst_retry", "compat_typst"),
                   ("bare_latex", "compat_typst"),
                   ("typst_skill", "compat_typst")]:
        a = {(r["task"], r["rep"]): r["compile"] for r in per_run
             if r["condition"] == ca and r.get("compile") is not None}
        b = {(r["task"], r["rep"]): r["compile"] for r in per_run
             if r["condition"] == cb and r.get("compile") is not None}
        common = set(a) & set(b)
        if not common:
            print(f"  {ca} vs {cb}: no paired runs present (manifest subset)")
            continue
        bc = cc = 0
        for k in common:
            if a[k] and not b[k]:
                bc += 1
            elif not a[k] and b[k]:
                cc += 1
        p = mcnemar_exact_p(bc, cc)
        print(f"  {ca} vs {cb}: n={len(common)} discordant {ca}-only={bc}, {cb}-only={cc}, p={p:.4f}")


if __name__ == "__main__":
    main()
