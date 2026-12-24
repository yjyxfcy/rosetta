# -*- coding: utf-8 -*-
"""Split the E column into three quantities, for all three task batches.

Why: the reported "E" was ``compile AND wrote-the-construct``.  Compilation is a
*whole-document* property, not an E property, so a document that fell over on
its ordinary region was scored as "the agent got the new feature wrong".  Across
three batches that conflation produced a compat E advantage that is entirely a
compile effect: conditional on compiling, the bare condition's E is 100% in all
three (7/7, 19/19, 6/6).

  E-syntax     did the agent write the target construct at all
               (read off the delivered artifact; INDEPENDENT of compilation)
  E-measurable does the document compile, i.e. could E be judged at all
  E-behavior   does the RENDERED document actually exhibit the new feature
               (only computable when E-measurable)

For an HDL batch there is no rendering, so E-behavior is not separable from
E-syntax there -- the construct's presence in the delivered source IS the only
observable.  That is reported as N/A rather than silently equated.

Usage:
  uv run python experiments/texfix_5cond/_e_split.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from experiments.texfix_threeway.evaluate import compile_typst   # noqa: E402
from typst_oracle import render_text                             # noqa: E402
from compat_layer.adapters.typst_pipeline import (               # noqa: E402
    ConversionError, TypstPipeline,
)

PIPE = TypstPipeline(verbose=False)


def red_runs(src: str) -> int:
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "d.typ"
        f.write_text(src, encoding="utf-8")
        subprocess.run(["typst", "compile", str(f), str(Path(tmp) / "d-{p}.svg")],
                       capture_output=True, cwd=tmp)
        svgs = sorted(Path(tmp).glob("d-*.svg"))
        if not svgs:
            return 0
        svg = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in svgs)
    n = 0
    for h in re.findall(r'fill="#([0-9a-fA-F]{6})"', svg):
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        if r > 150 and g < 110 and b < 110:
            n += 1
    return n


# ---------------------------------------------------------------------------
# behavioural predicates, per E family (texfix)
# ---------------------------------------------------------------------------
def beh_cov(fam: str, delivered: str) -> bool:
    try:
        txt = render_text(delivered)
    except Exception:                                  # noqa: BLE001
        return False
    if fam == "show":
        return "DONE" in txt and "TODO" not in txt
    if fam == "restyle":
        return red_runs(delivered) > 0
    if fam == "dates":
        return ("14 Mar 2026" in txt or "14 Mar" in txt) and "2026-03-14" not in txt
    if fam == "state":
        return "Covered so far:" in txt
    if fam == "count":
        return bool(re.search(r"Line \d+ of \d+", txt))
    if fam == "toc":
        return bool(re.search(r"[-–—]\s*\d+", txt))
    return False


def beh_probe(delivered: str, patterns: list[str]) -> bool:
    """The probe batch's E is the `state` running recap, so the behavioural
    signature is the recap line itself.

    NOT the task's `e_check` patterns: those spell out the GOLD's section names
    ("Covered so far: Introduction, Methodology, Conclusion."), which is right
    for the escape probe they were written for and wrong as an agent-facing
    oracle -- an agent whose document uses its own section names renders a
    perfectly correct recap and fails them.  Content correctness is the
    checklist's job; this column asks only whether the feature is exhibited.
    """
    try:
        txt = render_text(delivered)
    except Exception:                                  # noqa: BLE001
        return False
    return "Covered so far:" in txt


def delivered_typ(cond: str, d: Path) -> str | None:
    ext = "typ" if cond == "bare_typst" else "tex"
    f = d / f"document.{ext}"
    if not f.exists():
        return None
    src = f.read_text(encoding="utf-8", errors="replace")
    if cond == "bare_typst":
        return src
    try:
        return PIPE.old_to_new(src, filepath=str(f)).content
    except ConversionError:
        return ""


def report(title: str, rows: list[dict]) -> None:
    print("=" * 78)
    print(title)
    print(f"{'condition':14s} {'n':>3s} {'E-syntax':>11s} {'E-measurable':>13s} "
          f"{'E-behavior':>11s}   E(旧口径)   R")
    for cond in ("bare_typst", "compat_typst", "bare_sv", "compat_sv"):
        rs = [r for r in rows if r["condition"] == cond]
        if not rs:
            continue
        n = len(rs)
        ma = [r for r in rs if r["measurable"]]
        nm = sum(r["syntax"] for r in rs)
        nb = sum(1 for r in ma if r["behavior"]) if ma else 0
        old = sum(r["syntax"] and r["measurable"] for r in rs)
        r_ok = sum(1 for r in rs if r["R"]) if rs and rs[0]["R"] is not None else None
        beh = f"{nb}/{len(ma)}" if ma and ma[0]["behavior"] is not None else "n/a"
        print(f"{cond:14s} {n:>3d} {nm:>8d}/{n} {len(ma):>10d}/{n} "
              f"{beh:>11s}   {old:>6d}/{n}   "
              + (f"{r_ok}/{n}" if r_ok is not None else "n/a"))


def batch_cov() -> list[dict]:
    from cov_tasks import TASKS_COV_BY_ID
    from cov_build import e_ok, r_ok
    res = json.loads((HERE / "results_cov.json").read_text(encoding="utf-8"))
    out = []
    for r in res:
        t = TASKS_COV_BY_ID[r["task"]]
        d = HERE / "runs" / r["task"] / r["condition"] / f"rep{r.get('rep', 1)}"
        dl = delivered_typ(r["condition"], d)
        if dl is None:
            out.append({**r, "syntax": False, "measurable": False, "behavior": None})
            continue
        m = compile_typst(dl) if dl else False
        out.append({"condition": r["condition"], "e_key": t["e_key"],
                    "syntax": bool(dl) and e_ok(dl, t),
                    "measurable": m, "behavior": beh_cov(t["e_key"], dl) if m else False,
                    "R": bool(m and r_ok(dl, t))})
    return out


def report_families(rows: list[dict]) -> None:
    """The same decomposition, per E family -- the aggregate hides the fact that
    one family (outline.entry) is 0 in BOTH conditions while the rest are fine."""
    fams = []
    for r in rows:
        if r["e_key"] not in fams:
            fams.append(r["e_key"])
    print(f"{'E family':10s} {'condition':14s} {'n':>3s} {'E-syntax':>10s} "
          f"{'E-measurable':>13s} {'E-behavior':>11s}")
    for fam in fams:
        for cond in ("bare_typst", "compat_typst"):
            rs = [r for r in rows if r["e_key"] == fam and r["condition"] == cond]
            if not rs:
                continue
            n = len(rs)
            ma = [r for r in rs if r["measurable"]]
            nb = sum(1 for r in ma if r["behavior"]) if ma else 0
            beh = f"{nb}/{len(ma)}" if ma else "n/a"
            print(f"{fam:10s} {cond:14s} {n:>3d} "
                  f"{sum(r['syntax'] for r in rs):>6d}/{n:<3d} "
                  f"{len(ma):>9d}/{n:<3d} {beh:>11s}")
        print()


def _probe_items(base_id: str):
    from tasks import TASKS, checklist_for
    T = {t["id"]: t for t in TASKS}
    return checklist_for(T[base_id], "typst") if base_id in T else []


def batch_probe() -> list[dict]:
    from tasks_probe import TASKS_PROBE
    T = {t["id"]: t for t in TASKS_PROBE}
    d = json.loads((HERE / "results_probe_rejudge.json").read_text(encoding="utf-8"))
    E_CHK = [r"\bstate\s*\(", r"\bcontext\b"]
    out = []
    for tid, cs in d.items():
        pats = (T[tid].get("e_check") or {}).get("patterns") or []
        for cond in ("bare_typst", "compat_typst"):
            for rep in cs.get(cond, {}):
                dl = delivered_typ(cond, HERE / "runs" / tid / cond / rep)
                if dl is None:
                    continue
                m = bool(dl) and compile_typst(dl)
                base = T[tid].get("base_id")
                rr = False
                if m and base:
                    items = _probe_items(base)
                    rr = all(len(re.findall(it["regex"], dl)) >= it.get("min", 1)
                             for it in items)
                out.append({"condition": cond,
                            "syntax": bool(dl) and all(re.search(p, dl) for p in E_CHK),
                            "measurable": m,
                            "behavior": beh_probe(dl, pats) if (m and pats) else False,
                            "R": bool(m and rr)})
    return out


def batch_eda() -> list[dict]:
    P = ROOT / "experiments" / "eda_4cond"
    res = json.loads((P / "results_stress.json").read_text(encoding="utf-8"))
    out = []
    for r in res:
        # HDL: no rendering, so E-behavior is not separable from E-syntax.
        out.append({"condition": r["condition"], "syntax": bool(r.get("checklist")),
                    "measurable": bool(r.get("compile")), "behavior": None,
                    "R": bool(r.get("compile") and r.get("behavior"))})
    return out


if __name__ == "__main__":
    report("cov 批（18 题 x 2 条件，遍数见 n）", batch_cov())
    report_families(batch_cov())
    report("texfix 缺口1探针批（8 题 x 2 条件 x 3 遍）", batch_probe())
    report("EDA 压力测试批（3 题 x 2 条件 x 3 遍）", batch_eda())
    print("=" * 78)
    print("注：E-behavior 只在 E-measurable（能编译）的 run 上有定义；HDL 批没有渲染，")
    print("    构造在交付源码里出现即是唯一可观测量，故记 n/a 而不是硬等同。")
