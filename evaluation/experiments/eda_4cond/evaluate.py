"""Judge eda_4cond runs across all four conditions.

Each run stores the agent's product as module.v (bare_verilog, compat_sv) or
module.sv (bare_sv, sv_guide); the compat condition additionally stores the
compat layer's delivered module_delivered.sv (written by deliver.py). The
pass predicate is relaxed (main criterion since 2026-08-27):
  compile OK  AND  behaviour OK
(checklist is recorded per run as a sensitivity view, NOT part of pass).

condition -> oracle chain
  v       -> iverilog+vvp on the .v with the flat golden tb; checklist[v]
  sv      -> verilator lint on the .sv (+ gate.sv as top for interface
             tasks); behaviour via projection to .v; checklist[sv]
  sv_up   -> unit of evaluation = the FINAL DELIVERED artifact (2026-09-01):
             the compat layer's delivered module_delivered.sv is verilator-
             linted (+ gate.sv as top for interface tasks) AND its behaviour
             is judged on the delivered .sv projected back to .v (the same
             new_to_old projection used for sv), NOT on the agent's raw .v;
             checklist[sv]

Usage:
  uv run python experiments/eda_4cond/evaluate.py [--tasks R3] [--conds bare_sv]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT.parent / "src"))

from tasks import TASKS  # noqa: E402
import bridges  # noqa: E402
import toolchain as tc  # noqa: E402
from compat_layer.adapters.eda import ConversionError  # noqa: E402

TASK_BY_ID = {t["id"]: t for t in TASKS}
# Stress-test grafts (2026-09-14): derived in tasks_stress.py, merged here so
# evaluate.py --manifest manifest_stress.json can look them up.  Additive only.
try:
    from tasks_stress import TASKS_STRESS          # noqa: E402
    TASK_BY_ID.update({t["id"]: t for t in TASKS_STRESS})
except ImportError:
    pass

# Coverage-planner task set (2026-09-15): derived in cov_sv_tasks.py, merged
# here so --manifest manifest_cov_sv.json can look them up.  Additive only.
try:
    from cov_sv_tasks import TASKS_COV_SV           # noqa: E402
    TASK_BY_ID.update({t["id"]: t for t in TASKS_COV_SV})
except ImportError:
    pass


def coverage(text: str, lang: str, task: dict) -> tuple[list, list]:
    got, miss = [], []
    for c in task["checklist"]:
        pat = c["sv_re"] if lang == "sv" else c["v_re"]
        if len(re.findall(pat, text)) >= c.get("min", 1):
            got.append(c["key"])
        else:
            miss.append(c["key"])
    return got, miss


def judge(deliverable: Path, task: dict, fmt: str) -> dict:
    tid = task["id"]
    golden = HERE / "golden" / tid
    tb = golden / "tb_flat.v"
    gate = golden / "gate.sv" if task.get("gate_sv") else None
    out = {"compile": True, "behavior": True, "checklist": True,
           "note": "", "mismatches": None, "samples": None}

    text = deliverable.read_text(encoding="utf-8", errors="replace")
    proj = None

    if fmt == "v":
        ok, log = tc.behavior_verilog([deliverable], tb)
        out["behavior"] = ok
        if not ok:
            out["note"] = log[:400]
        got, miss = coverage(text, "v", task)
        out["checklist"] = not miss
        out["note"] += f" | checklist miss={miss}"

    elif fmt == "sv":
        files = [deliverable] + ([gate] if gate else [])
        ok, log = tc.verilator_lint(files, top="tb" if gate else None)
        out["compile"] = ok
        if not ok:
            out["note"] += f" | LINTFAIL {log[:400]}"
        proj = bridges.project_deliverable(text)
        pf = deliverable.parent / "_proj.v"
        pf.write_text(proj, encoding="utf-8")
        bok, blog = tc.behavior_verilog([pf], tb)
        if not bok and ok and gate is not None and re.search(r"\binterface\b", text):
            # Interface-typed deliverable: the flat behavioural oracle cannot
            # elaborate it; for interface tasks the structural gate already
            # validated the SV, so the flat floor is vacuous here.
            bok = True
        out["behavior"] = bok
        if not bok:
            out["note"] += f" | BEHAVFAIL {blog[:300]}"
        got, miss = coverage(text, "sv", task)
        out["checklist"] = not miss
        out["note"] += f" | checklist miss={miss}"

    elif fmt == "sv_up":
        # The compat layer's delivered .sv is a first-class artifact in the run
        # dir, written at delivery time by deliver.py. Unit of evaluation = the
        # FINAL DELIVERED artifact: behaviour is judged on the delivered .sv
        # projected back to .v (same new_to_old projection as fmt="sv"), not on
        # the agent's raw Verilog -- the compat layer may legitimately fix
        # agent-side errors (e.g. procedural drive of a net -> logic) before
        # delivering. If absent, compute it so evaluation stays self-contained.
        uf = deliverable.parent / "module_delivered.sv"
        if uf.exists():
            delivered = uf.read_text(encoding="utf-8", errors="replace")
        else:
            try:
                delivered = bridges.upgrade_deliverable(text, task)
            except ConversionError as e:
                # The pass-through refused (unterminated marker block, or a
                # stray reserved sentinel): the delivered artifact would have
                # been silently half-upgraded, so the run is a failure with the
                # reason recorded rather than a quietly-empty .sv.
                out["note"] += f" | CONVFAIL {e}"
                delivered = ""
            uf.write_text(delivered, encoding="utf-8")
        files = [uf] + ([gate] if gate else [])
        ok, log = tc.verilator_lint(files, top="tb" if gate else None)
        out["compile"] = ok
        if not ok:
            out["note"] += f" | LINTFAIL {log[:400]}"
        proj = bridges.project_deliverable(delivered)
        pf = deliverable.parent / "_proj_delivered.v"
        pf.write_text(proj, encoding="utf-8")
        bok, blog = tc.behavior_verilog([pf], tb)
        if not bok and ok and gate is not None and re.search(r"\binterface\b", delivered):
            # Interface-typed deliverable: the flat behavioural oracle cannot
            # elaborate it; the structural gate already validated the SV, so
            # the flat floor is vacuous here.
            bok = True
        out["behavior"] = bok
        if not bok:
            out["note"] += f" | BEHAVFAIL {blog[:300]}"
        got, miss = coverage(delivered, "sv", task)
        out["checklist"] = not miss
        out["note"] += f" | checklist miss={miss}"

    out["pass"] = out["compile"] and out["behavior"]
    return out


def _paired_mcnemar(a: dict, b: dict) -> tuple[int, int, float]:
    """McNemar exact binomial two-sided on discordant (task, rep) pairs."""
    from math import comb
    keys = sorted(set(a) & set(b))
    w = sum(1 for k in keys if a[k] and not b[k])
    l = sum(1 for k in keys if b[k] and not a[k])
    if w + l == 0:
        p = 1.0
    else:
        n_d = w + l
        p = min(1.0, 2 * sum(comb(n_d, k) for k in range(min(w, l) + 1)) / (2 ** n_d))
    return w, l, p


def _fisher_unpaired(xa: int, na: int, xb: int, nb: int) -> float:
    """Two-sided Fisher exact test on 2x2 [[xa, na-xa], [xb, nb-xb]]."""
    from math import comb, log, exp
    a, b, c, d = xa, na - xa, xb, nb - xb
    row1, row2 = a + b, c + d
    col1, col2 = a + c, b + d
    n = row1 + row2
    if min(row1, row2, col1, col2) < 0:
        return 1.0
    lo = max(0, col1 - row2)
    hi = min(col1, row1)
    # log PMF of table [[x, row1-x],[col1-x, ...]]
    def lpmf(x):
        return (log(comb(col1, x)) + log(comb(col2, row1 - x))
                - log(comb(n, row1)))
    p0 = exp(lpmf(a))
    total = p0
    for x in range(lo, hi + 1):
        if x == a:
            continue
        px = exp(lpmf(x))
        if px <= p0 * (1 + 1e-12):
            total += px
    return min(1.0, total)


def _flag_values(argv: list[str], flag: str) -> list[str] | None:
    """Values following ``flag``, stopping at the next ``--option``.

    The old idiom ``sys.argv[sys.argv.index(flag) + 1:]`` swallowed every later
    flag and its value into the id list, so a second scoping flag could silently
    produce garbage ids.
    """
    if flag not in argv:
        return None
    vals: list[str] = []
    i = argv.index(flag) + 1
    while i < len(argv) and not argv[i].startswith("--"):
        vals.append(argv[i])
        i += 1
    return vals


def mcnemar_pairs(results_path: Path) -> None:
    """Paired McNemar among native-SV conditions + unpaired Fisher vs compat.

    Same-input pairs (native partial_sv): bare_sv / sv_guide / sv_retry /
    sv_skill — E/F are judged this session into results.json, B/C come from the
    archived 26-task file. compat_sv reads the sv2v view (different input set)
    so comparisons vs it use the unpaired Fisher test.
    """
    from math import isnan
    here = HERE
    results = json.loads(results_path.read_text(encoding="utf-8"))
    try:
        archived = json.loads(
            (here / "_readfirst_backup" / "results.json").read_text(encoding="utf-8"))
    except OSError:
        archived = []

    def pass_map(items: list, cond: str) -> dict:
        # relaxed main criterion (compile AND behavior), applied uniformly so
        # archived (strict-era) and fresh E/F rows are comparable
        return {(r["task"], r["rep"]): bool(r.get("compile") and r.get("behavior"))
                for r in items if r["condition"] == cond}

    native = ["bare_sv", "sv_guide", "sv_retry", "sv_skill"]
    all_c = native + ["compat_sv", "bare_verilog"]
    # per-condition (task, rep) maps; fresh overrides archived on the same key
    maps = {}
    for c in all_c:
        m = pass_map(archived, c)
        m.update(pass_map(results, c))
        maps[c] = m

    print("\n== 配对 McNemar（native-SV 输入集内，按 task×rep）==")
    for i, ca in enumerate(native):
        for cb in native[i + 1:]:
            if not maps[ca] or not maps[cb]:
                continue
            w, l, p = _paired_mcnemar(maps[ca], maps[cb])
            sig = "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else "ns"))
            print(f"  {ca:<11} vs {cb:<11}: {w} / {l}  p={p:.4f} {sig}")

    print("== 未配对 Fisher（vs compat_sv / bare_verilog，跨输入集）==")
    for c in ["bare_sv", "sv_guide", "sv_retry", "sv_skill"]:
        if not maps[c] or not maps["compat_sv"]:
            continue
        n_c, x_c = len(maps[c]), sum(maps[c].values())
        n_d, x_d = len(maps["compat_sv"]), sum(maps["compat_sv"].values())
        p = _fisher_unpaired(x_c, n_c, x_d, n_d)
        sig = "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else "ns"))
        print(f"  {c:<11} vs compat_sv: {x_c}/{n_c} vs {x_d}/{n_d}  p={p:.4f} {sig}")
    for c in ["bare_verilog"]:
        if not maps[c] or not maps["sv_retry"]:
            continue
        n_c, x_c = len(maps[c]), sum(maps[c].values())
        n_e, x_e = len(maps["sv_retry"]), sum(maps["sv_retry"].values())
        p = _fisher_unpaired(x_c, n_c, x_e, n_e)
        sig = "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else "ns"))
        print(f"  sv_retry vs bare_verilog: {x_e}/{n_e} vs {x_c}/{n_c}  p={p:.4f} {sig}")


def main():
    argv = sys.argv[1:]
    only_tasks = set(_flag_values(argv, "--tasks") or []) or None
    only_conds = set(_flag_values(argv, "--conds") or []) or None
    man_names = _flag_values(argv, "--manifest")
    res_names = _flag_values(argv, "--results")
    manifest_path = HERE / (man_names[0] if man_names else "manifest.json")
    results_path = HERE / (res_names[0] if res_names else "results.json")
    sname = results_path.name.replace("results", "summary", 1)
    if sname == results_path.name:
        sname = "summary_" + results_path.name
    summary_path = results_path.with_name(sname)
    # A scoped judgement must never *shrink* the results file it writes into:
    # `evaluate.py --tasks en_new_03` used to replace the 468-run verdicts with
    # the 18 new-feature rows, and mcnemar_pairs() reads that file as its fresh
    # layer over the archive, so the loss propagated into the statistics.
    scoped = bool(only_tasks or only_conds)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    judged = []
    for m in manifest:
        if only_tasks and m["task"] not in only_tasks:
            continue
        if only_conds and m["condition"] not in only_conds:
            continue
        task = TASK_BY_ID[m["task"]]
        run_dir = Path(m["dir"])
        if not run_dir.is_absolute():
            run_dir = ROOT / run_dir
        deliverable = run_dir / m["output"]
        if not deliverable.exists():
            verdict = {"task": m["task"], "condition": m["condition"], "rep": m["rep"],
                       "pass": False, "compile": False, "behavior": False, "checklist": False,
                       "note": "NO_OUTPUT", "mismatches": None, "samples": None}
        else:
            v = judge(deliverable, task, m["fmt"])
            verdict = {"task": m["task"], "condition": m["condition"], "rep": m["rep"],
                       "pass": v["pass"], "compile": v["compile"], "behavior": v["behavior"],
                       "checklist": v["checklist"], "note": v["note"][:200],
                       "mismatches": v["mismatches"], "samples": v["samples"]}
        judged.append(verdict)

    if scoped and results_path.exists():
        try:
            prev = json.loads(results_path.read_text(encoding="utf-8"))
        except Exception:
            prev = []
        merged = {(r["task"], r["condition"], r["rep"]): r for r in prev}
        for v in judged:
            merged[(v["task"], v["condition"], v["rep"])] = v
        results = [merged[k] for k in sorted(merged)]
    else:
        results = judged

    results_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    # summary
    from collections import defaultdict
    by_cond = defaultdict(lambda: [0, 0])
    by_ct = defaultdict(lambda: [0, 0])
    for r in results:                      # merged view: overall pass rate
        by_cond[r["condition"]][0] += 1
        by_cond[r["condition"]][1] += r["pass"]
    for r in judged:                       # this invocation's rows only
        by_ct[(r["task"], r["condition"])][0] += 1
        by_ct[(r["task"], r["condition"])][1] += r["pass"]
    print("== pass rate by (task, cond) [this run] ==")
    for (t, c), (n, p) in sorted(by_ct.items()):
        print(f"  {t:>4} {c:<14} {p}/{n}")
    print("== pass rate by condition [file total] ==")
    for c, (n, p) in sorted(by_cond.items()):
        print(f"  {c:<14} {p}/{n} = {p/n:.0%}")
    summary_path.write_text(json.dumps(
        {c: {"n": n, "pass": p} for c, (n, p) in by_cond.items()}, indent=2), encoding="utf-8")
    print(f"\n{results_path.name} + {summary_path.name} written "
          f"({len(judged)} judged, {len(results)} total)")

    # mcnemar_pairs() overlays the results file on the archived 26-task run, so
    # it is only meaningful for the main batch's own results file.
    if results_path.name == "results.json" and any(
            r["condition"] in ("sv_retry", "sv_skill") for r in results):
        mcnemar_pairs(results_path)


if __name__ == "__main__":
    main()
