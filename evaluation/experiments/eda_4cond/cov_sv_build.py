# -*- coding: utf-8 -*-
"""Build + gate + scaffold the 17 coverage-planner tasks (offline, no agents).

Gate per task (prove the machinery BEFORE spending an agent on it):

  1. compat gold   upgrade_deliverable(gold_compat_v) lints (plus the interface
                   structural gate where the host has one), behaviour-matches
                   the host testbench through the same flat projection the main
                   judge uses, AND still carries E
  2. bare gold     the native-SV gold lints, behaves and carries E
  3. load-bearing  delete the pass-through block -> the upgrade no longer
                   carries E
  4. not pre-solved the two handouts contain no E, and the planner routes the
                   requirement to E

Usage:
  uv run python experiments/eda_4cond/cov_sv_build.py            # gate + scaffold
  uv run python experiments/eda_4cond/cov_sv_build.py --gate-only
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "src"))

import bridges                                              # noqa: E402
import toolchain as tc                                      # noqa: E402
from tasks import TASKS                                     # noqa: E402
from cov_sv_tasks import TASKS_COV_SV                       # noqa: E402
from coverage_planner_sv import render_plan, plan_requirement  # noqa: E402
# Frozen guide / skill / retry content, imported (not re-typed) so the mixed R/E
# supplement uses the byte-identical affordances already audited for the pure-R
# 468-run eda batch (run_agent.build_dispatch composes exactly this tail).
import run_agent as _RA                                     # noqa: E402
from setup import SV_GUIDE, _lint_gate                      # noqa: E402

_T = {t["id"]: t for t in TASKS}
RUNS = HERE / "runs"
GOLDEN = HERE / "golden"
MANIFEST = "manifest_cov_sv.json"
# bare/compat are the existing conditions; sv_guide/sv_retry/sv_skill mirror
# bare_sv's information setting -- they face SystemVerilog directly with NO
# coverage plan and NO compat shadow view, and differ from bare only by the
# frozen mechanism text (quick reference / compile loop / skill pointer).
CONDS = {
    "bare_sv":    {"input": "partial.sv", "output": "module.sv", "fmt": "sv"},
    "compat_sv":  {"input": "partial.v",  "output": "module.v",  "fmt": "sv_up"},
    "sv_guide":   {"input": "partial.sv", "output": "module.sv", "fmt": "sv"},
    "sv_retry":   {"input": "partial.sv", "output": "module.sv", "fmt": "sv"},
    "sv_skill":   {"input": "partial.sv", "output": "module.sv", "fmt": "sv"},
}
REPS = [1]


def _reps_from_argv() -> list[int]:
    """``--reps 2,3`` selects which reps this invocation scaffolds."""
    for i, a in enumerate(sys.argv):
        if a == "--reps":
            return [int(x) for x in sys.argv[i + 1].split(",")]
        if a.startswith("--reps="):
            return [int(x) for x in a.split("=", 1)[1].split(",")]
    return REPS


def _conds_from_argv() -> list[str]:
    """``--conds sv_guide,sv_retry,sv_skill`` restricts the scaffold / judge to
    a subset.  The DEFAULT is the two original conditions, so a bare ``--judge``
    can never silently mix supplement rows into the frozen bare/compat results
    file; a supplement pass must name its conds and ``--out`` explicitly."""
    for i, a in enumerate(sys.argv):
        if a == "--conds":
            return [x for x in sys.argv[i + 1].split(",") if x]
        if a.startswith("--conds="):
            return [x for x in a.split("=", 1)[1].split(",") if x]
    return ["bare_sv", "compat_sv"]


def _safe_reset(rd: Path) -> None:
    """Wipe a rep dir -- but NEVER one that already holds an agent deliverable.

    Rep 1 was dispatched on 2026-09-15; re-scaffolding the whole set would have
    deleted its ``module.sv`` / ``module_delivered.sv`` (and the run is not
    reproducible once the dispatch is gone).  Refuse loudly instead.

    ``lint_gate.sv`` is deliberately NOT protected: the scaffold writes it
    itself, so refusing on it would deadlock every re-scaffold of an already
    scaffolded (never-dispatched) supplement dir.
    """
    if rd.exists():
        keep = sorted(p.name for p in rd.iterdir()
                      if p.suffix in (".sv", ".v") and p.stem.startswith("module"))
        if keep:
            raise SystemExit(f"REFUSING to wipe {rd}: it holds {keep}")
    shutil.rmtree(rd, ignore_errors=True)

OUTRO = ("When you are done, reply with a single line: [DONE] <output-filename>. "
         "Do not output anything other than the module source.\n"
         "Do not execute, compile, lint, or test the module; write it once and stop.")

USER_HEAD = ("Complete the hardware module below so that it implements the "
             "described behavior. Keep `TopModule` and every port exactly as "
             "shown, and fill in the internal logic.")

BASE_PROMPT = """You are a professional hardware-design assistant. The user gives you an \
incomplete hardware module; complete it into a correct, self-consistent, synthesizable module.

Requirements:
1. Keep the module name `TopModule` and the whole port list exactly as given; only add the internal logic.
2. Do not add, remove, or rename any top-level ports.
3. The completed module must be complete, consistent, and syntactically correct.
4. Output only the completed module source code, with no extra explanation or commentary."""

COMPACT_PT = BASE_PROMPT + """

A coverage planner has already routed the requirement. Follow its plan exactly:

* R items -- write ordinary Verilog. The layer translates them.
* E items -- write the MINIMAL raw SystemVerilog needed inside a protected
  region:

    // @SV-PASSTHROUGH
    // <raw SystemVerilog here>
    // @END-SV-PASSTHROUGH

  The layer preserves those lines verbatim and strips the `// ` prefix. Every
  line of that region must be real SystemVerilog, not a note about it. Do not
  put R content inside the protected region.

When you save your module the layer deterministically re-expresses it in the
user's SystemVerilog before returning it to them. Write the Verilog exactly as
you normally would: same ports, logic and assignments as if the Verilog were the
final deliverable. Do not write any other hardware language."""

# Guide = bare system + the frozen quick reference (setup composes it the same
# way for the pure-R sv_guide condition: SYSTEM_BASE + "\n\n" + SV_GUIDE).
# Skill = bare system; the skill pointer lives in the dispatch tail, as in the
# main batch. Retry = bare system + the frozen compile loop in the tail.
SYS_GUIDE = BASE_PROMPT + "\n\n" + SV_GUIDE
_SYS_FOR = {"bare_sv": BASE_PROMPT, "compat_sv": COMPACT_PT,
            "sv_guide": SYS_GUIDE, "sv_retry": BASE_PROMPT,
            "sv_skill": BASE_PROMPT}


def _dispatch_tail(cond: str, out_name: str, rd: Path) -> str:
    """Mirror run_agent.build_dispatch exactly: OUTPUT section, then the frozen
    RETRY loop (sv_retry) or SKILL pointer (sv_skill), then the matching OUTRO.
    OUTRO_ONESHOT bans compiling -- correct for guide/skill; only retry gets
    OUTRO_RETRY, which permits the single sanctioned sv_check loop."""
    body = ("### OUTPUT\nWrite your completed module source code to the file "
            f"`{out_name}` in your current working directory, using UTF-8/ASCII "
            "encoding.\n\n")
    if cond == "sv_retry":
        body += _RA.RETRY_INSTRUCTION.format(
            sv_check=_RA.SV_CHECK.as_posix(),
            out_abs=(rd / out_name).as_posix())
    if cond == "sv_skill":
        body += _RA.SKILL_INSTRUCTION.format(skill_path=_RA.SKILL_MD)
    return body + (_RA.OUTRO_RETRY if cond == "sv_retry" else _RA.OUTRO_ONESHOT)


# ---------------------------------------------------------------------------
# gate
# ---------------------------------------------------------------------------
def _strip_block(v_src: str) -> str:
    out, i = [], 0
    lines = v_src.splitlines()
    while i < len(lines):
        if lines[i].strip().startswith("//") and "@SV-PASSTHROUGH" in lines[i]:
            i += 1
            while i < len(lines) and "@END-SV-PASSTHROUGH" not in lines[i]:
                i += 1
            i += 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def _behaviour(text: str, host: dict) -> tuple[bool, str]:
    """The main judge's chain.  Interface deliverables cannot be flat-projected;
    for those the structural gate is the oracle (evaluate.py's vacuous floor)."""
    if host.get("interface") and re.search(r"\binterface\b", text):
        return True, "interface deliverable: structural gate is the oracle"
    proj = bridges.project_deliverable(text)
    with tempfile.TemporaryDirectory() as tmp:
        pf = Path(tmp) / "proj.v"
        pf.write_text(proj, encoding="utf-8")
        tb = GOLDEN / host["id"] / "tb_flat.v"
        ok, log = tc.behavior_verilog([pf], tb)
        return ok, (log or "")[:110]


def _lint(text: str, host: dict, name: str) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / name
        p.write_text(text, encoding="utf-8")
        files = [p]
        if host.get("gate_sv"):
            gp = Path(tmp) / "gate.sv"
            gp.write_text(host["gate_sv"], encoding="utf-8")
            files.append(gp)
            return tc.verilator_lint(files, top="tb")
        return tc.verilator_lint(files)


def _wants(text: str, task: dict) -> list[str]:
    return [p for p in task["e_want"] if not re.search(p, text)]


def gate(task: dict) -> tuple[list[str], list[str]]:
    ok, fail = [], []
    host = _T[task["host_id"]]
    want = task["e_want"]

    def carries(text):
        return all(re.search(p, text) for p in want)

    # 1. compat gold
    try:
        delivered = bridges.upgrade_deliverable(task["gold_compat_v"], host)
    except Exception as e:                                  # noqa: BLE001
        return ok, fail + [f"layer refused the compat gold: "
                           f"{type(e).__name__}: {str(e)[:100]}"]
    lok, llog = _lint(delivered, host, f"{task['id']}.sv")
    (ok if lok else fail).append(
        "compat: delivered .sv lints" if lok else
        f"compat: LINTFAIL {llog.strip().splitlines()[0][:100] if llog else ''}")
    bok, blog = _behaviour(delivered, host)
    (ok if bok else fail).append(
        f"compat: behaviour {blog[:60]}" if bok else f"compat: BEHAVFAIL {blog}")
    (ok if carries(delivered) else fail).append(
        "compat: E carried in the delivered .sv" if carries(delivered) else
        "compat: E MISSING from the delivered .sv")

    # 2. bare gold
    blok, blog = _lint(task["full_sv"], host, f"{task['id']}_bare.sv")
    (ok if blok else fail).append(
        "bare: native gold lints" if blok else f"bare: LINTFAIL {blog[:90]}")
    bok2, blog2 = _behaviour(task["full_sv"], host)
    (ok if bok2 else fail).append(
        f"bare: behaviour {blog2[:60]}" if bok2 else f"bare: BEHAVFAIL {blog2}")
    (ok if carries(task["full_sv"]) else fail).append(
        "bare: E carried natively" if carries(task["full_sv"]) else
        "bare: E missing from the native gold")

    # 3. load-bearing
    try:
        no_e = bridges.upgrade_deliverable(_strip_block(task["gold_compat_v"]), host)
        (fail if carries(no_e) else ok).append(
            "strip: E still present after removing the block (LEAK)"
            if carries(no_e) else "strip: E vanishes with the block")
    except Exception as e:                                  # noqa: BLE001
        ok.append(f"strip: the layer refuses the stripped copy "
                  f"({type(e).__name__}) -- E unreachable")

    # 4. handouts open
    for nm in ("partial_sv", "partial_v"):
        text = task.get(nm) or ""
        if text and carries(text):
            fail.append(f"{nm}: already carries E (pre-solved)")
        elif text:
            ok.append(f"{nm}: leaves E open")

    # 5. planner
    if not any(i.route == "E" for i in plan_requirement(task["hint"])):
        fail.append("planner did NOT route this task to E")
    else:
        ok.append("planner routes the requirement to E")
    return ok, fail


# ---------------------------------------------------------------------------
# scaffold
# ---------------------------------------------------------------------------
def scaffold(task: dict) -> list[dict]:
    tid = task["id"]
    if not re.fullmatch(r"cov_[a-z0-9]+_[a-z_]+", tid):
        raise SystemExit(f"REFUSING: {tid!r} is not cov_<donor>_<e>")
    tdir = (RUNS / tid).resolve()
    if tdir.parent != RUNS.resolve():
        raise SystemExit(f"REFUSING: {tdir} escapes {RUNS}")
    # golden staging: the judge reads golden/<id>/tb_flat.v (+ gate.sv)
    gdir = GOLDEN / tid
    if not gdir.exists():
        gdir.mkdir(parents=True)
        shutil.copy2(GOLDEN / task["host_id"] / "tb_flat.v", gdir / "tb_flat.v")
        if task.get("gate_sv"):
            shutil.copy2(GOLDEN / task["host_id"] / "gate.sv", gdir / "gate.sv")
    plan_txt = render_plan(plan_requirement(task["hint"]))
    rows = []
    for cond in _conds_from_argv():
        if cond not in CONDS:
            raise SystemExit(f"unknown condition {cond!r}")
        spec = CONDS[cond]
        native = cond != "compat_sv"   # faces SystemVerilog directly
        run_dir = RUNS / tid / cond
        if run_dir.resolve().parent != tdir:
            raise SystemExit(f"REFUSING: {run_dir} escapes {tdir}")
        partial = (task["partial_sv"] if native else task["partial_v"]) or ""
        system = _SYS_FOR[cond]
        user = (f"{USER_HEAD}\n\nDescription: {task['hint']}\n\n{partial}\n")
        # The plan is the compat condition's instrument; handing the
        # target-SV-side agent (bare/guide/retry/skill) a plan that says "write
        # ordinary Verilog" would be noise and would leak the routing.
        if not native:
            user += f"\n### Coverage plan\n\n{plan_txt}\n"
        for rep in _reps_from_argv():
            rd = run_dir / f"rep{rep}"
            _safe_reset(rd)
            rd.mkdir(parents=True)
            (rd / spec["input"]).write_text(partial, encoding="utf-8")
            (rd / "coverage_plan.json").write_text(
                json.dumps(task.get("plan", []), indent=2, ensure_ascii=False),
                encoding="utf-8")
            (rd / "system_prompt.txt").write_text(system, encoding="utf-8")
            (rd / "user_prompt.txt").write_text(user, encoding="utf-8")
            (rd / "dispatch.txt").write_text(
                "### SYSTEM\n" + system + "\n\n### USER\n" + user + "\n\n"
                + _dispatch_tail(cond, spec["output"], rd),
                encoding="utf-8")
            # retry's structural gate: the frozen lint_gate (behavioural tail
            # stripped, exactly as the main batch ships it for sv_retry) so the
            # sv_check loop reproduces the judge's compile verdict without
            # leaking the testbench oracle.
            if cond == "sv_retry" and task.get("gate_sv"):
                (rd / "lint_gate.sv").write_text(_lint_gate(task["gate_sv"]),
                                                 encoding="utf-8")
            rows.append({"task": tid, "condition": cond, "rep": rep,
                         "dir": str(rd), "prompt_file": str(rd / "dispatch.txt"),
                         "input": spec["input"], "output": spec["output"],
                         "fmt": spec["fmt"], "key": f"{tid}|{cond}|{rep}"})
    return rows


# ---------------------------------------------------------------------------
# judge
# ---------------------------------------------------------------------------
def judge() -> None:
    from evaluate import TASK_BY_ID, judge as ev_judge  # noqa: E402
    rows = []
    conds = _conds_from_argv()
    out_name = "results_cov_sv.json"
    for i, a in enumerate(sys.argv):
        if a == "--out":
            out_name = sys.argv[i + 1]
    for t in TASKS_COV_SV:
        for cond in conds:
            spec = CONDS[cond]
            for rep in _reps_from_argv():
                d = RUNS / t["id"] / cond / f"rep{rep}"
                f = d / spec["output"]
                rec = {"task": t["id"], "condition": cond, "rep": rep,
                       "r_id": t["r_id"], "e_key": t["e_key"],
                       "compile": False, "behavior": False, "checklist": False,
                       "E": False, "e2e": False, "note": ""}
                if not f.exists():
                    rec["note"] = "NO_OUTPUT"
                    rows.append(rec)
                    continue
                v = ev_judge(f, TASK_BY_ID[t["id"]], spec["fmt"])
                delivered = v.get("delivered") or f
                text = Path(delivered).read_text(encoding="utf-8",
                                                 errors="replace") \
                    if Path(delivered).exists() else ""
                rec.update({
                    "compile": bool(v.get("compile")),
                    "behavior": bool(v.get("behavior")),
                    "checklist": bool(v.get("checklist")),
                    "E": all(re.search(p, text) for p in t["e_want"]),
                    "note": str(v.get("note") or "")[:120],
                })
                rec["e2e"] = rec["compile"] and rec["behavior"]
                rows.append(rec)
    out = HERE / out_name
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    print(f"{'task':20s} {'E':12s} {'cond':11s} {'compile':>7s} {'behav':>6s} "
          f"{'checklist':>9s} {'E':>5s} note")
    for r in rows:
        print(f"{r['task']:20s} {r['e_key']:12s} {r['condition']:11s} "
              f"{str(r['compile']):>7s} {str(r['behavior']):>6s} "
              f"{str(r['checklist']):>9s} {str(r['E']):>5s} {r['note'][:40]}")
    print(f"\nwrote {out.name}")


def main() -> None:
    global REPS
    REPS = _reps_from_argv()
    if "--judge" in sys.argv:
        judge()
        return
    only = "--gate-only" in sys.argv
    # A wave that is not the original one gets its own manifest: a non-default
    # rep set or a restricted --conds set (the guide/retry/skill supplement)
    # must never overwrite the manifest of already-dispatched runs.
    reps = _reps_from_argv()
    conds = _conds_from_argv()
    suffix = ""
    if reps != [1]:
        suffix += "_r" + "".join(str(r) for r in reps)
    if conds != ["bare_sv", "compat_sv"]:
        suffix += "_supp"
    manifest = MANIFEST.replace(".json", suffix + ".json")
    all_ok, man = True, []
    for t in TASKS_COV_SV:
        ok, fail = gate(t)
        if fail:
            all_ok = False
        es = [i["label"] for i in t["plan"] if i["route"] == "E"]
        print(f"== {t['id']:20s} R={t['r_id']:3s} E={t['e_key']:12s} "
              f"can={str(t['e_can']):5s} plan={es}")
        for f_ in fail:
            print("   FAIL  " + f_)
        for o in ok:
            if "native base" in o or "REPORTED" in o:
                print("   NOTE  " + o)
        if not only and not fail:
            man.extend(scaffold(t))
    print(f"\nGATE: {'PASS' if all_ok else 'FAIL'}   ({len(TASKS_COV_SV)} tasks)")
    if not all_ok:
        raise SystemExit(1)
    if only:
        return
    (HERE / manifest).write_text(json.dumps(man, indent=2, ensure_ascii=False),
                                 encoding="utf-8")
    print(f"{manifest}: {len(man)} runs -> runs/cov_*")


if __name__ == "__main__":
    main()
