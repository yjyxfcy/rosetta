# -*- coding: utf-8 -*-
"""Build + gate + scaffold the 18 coverage-planner tasks (offline, no agents).

Gate per task (the discipline: prove the machinery works BEFORE spending an
agent on it):

  1. compat gold   layer(gold_compat_tex) compiles, passes the R oracle, and
                   still carries E in the delivered Typst
  2. bare gold     the native Typst gold (layer(full_tex) + E spliced at the
                   top, where a show rule actually fires) compiles, passes R,
                   carries E
  3. load-bearing  delete the pass-through block -> the layer's output no longer
                   carries E
  4. not pre-solved  the handout already contains the R markers but NOT E, and
                   the planner routes the requirement to E

Usage:
  uv run python experiments/texfix_5cond/cov_build.py            # gate + scaffold
  uv run python experiments/texfix_5cond/cov_build.py --gate-only
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVALUATION = HERE.parents[1]
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(EVALUATION))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from experiments.texfix_threeway.evaluate import compile_typst   # noqa: E402
from compat_layer.adapters.typst_pipeline import (               # noqa: E402
    ConversionError, TypstPipeline,
)
from cov_tasks import TASKS_COV, attach_plans                    # noqa: E402
from coverage_planner import render_plan, plan_requirement        # noqa: E402

# Frozen guide / skill / retry content, imported (not re-typed) so the mixed R/E
# supplement uses the byte-identical affordances already audited for the pure-R
# 6-condition experiment. SYSTEM_GUIDE / SYSTEM_SKILL are SYSTEM_BASE + the extra
# paragraph, so slicing off SYSTEM_BASE yields exactly that paragraph.
import run_agent as _RA                                          # noqa: E402
from setup import SYSTEM_BASE, SYSTEM_GUIDE, SYSTEM_SKILL        # noqa: E402

RUNS = HERE / "runs"
MANIFEST = "manifest_cov.json"
# bare/compat are the existing conditions; the three new target-typst conditions
# (guide/retry/skill) mirror bare_typst's information setting -- they face Typst
# directly with NO coverage plan and NO compat shadow view, and differ from bare
# only by the mechanism appended. CONDS order = scaffold/dispatch order.
CONDS = ("bare_typst", "compat_typst", "typst_guide", "typst_retry", "typst_skill")
# the two conditions whose runs are already dispatched and whose results files
# are frozen (DS: results_cov.json; GLM/qwen: results_cov_glm/_qwen.json)
ORIGINAL_CONDS = ("bare_typst", "compat_typst")
# conditions that write the target (Typst) deliverable directly (like bare_typst)
TARGET_CONDS = ("bare_typst", "typst_guide", "typst_retry", "typst_skill")
PIPE = TypstPipeline(verbose=False)


def e_ok(text: str, task: dict) -> bool:
    return all(re.search(p, text) for p in task["e_want"])


def r_ok(text: str, task: dict) -> bool:
    for it in task["r_items"]:
        if len(re.findall(it["regex"], text)) < it.get("min", 1):
            return False
    return True


def _typ_with_e(typ: str, snippet: str) -> str:
    """Splice E after the leading #set block -- a show rule only affects what
    follows it, and the translated document opens with #set lines."""
    lines = typ.splitlines()
    i = 0
    while i < len(lines) and (lines[i].startswith("#set") or not lines[i].strip()):
        i += 1
    return "\n".join(lines[:i] + ["", snippet, ""] + lines[i:])


def gate(task: dict) -> tuple[list[str], list[str]]:
    ok, fail = [], []
    # 1. compat gold
    try:
        delivered = PIPE.old_to_new(task["gold_compat_tex"],
                                    filepath="document.tex").content
    except ConversionError as e:
        return ok, fail + [f"layer refused the compat gold: {str(e)[:110]}"]
    (ok if compile_typst(delivered) else fail).append(
        "compat: delivered .typ compiles" if compile_typst(delivered)
        else "compat: delivered .typ does NOT compile")
    (ok if r_ok(delivered, task) else fail).append(
        "compat: R oracle passes on the delivered .typ" if r_ok(delivered, task)
        else "compat: R oracle FAILS on the delivered .typ")
    (ok if e_ok(delivered, task) else fail).append(
        "compat: E carried in the delivered .typ" if e_ok(delivered, task)
        else "compat: E MISSING from the delivered .typ")
    # 2. bare gold
    #
    # Preferred: the layer's translation of the R gold, with E spliced in at the
    # top.  For P30 (the "all structures" donor) that base does not compile --
    # a layer limitation on the biggest document, recorded rather than hidden --
    # so the fallback is the artifact the compat condition itself delivers,
    # which is native Typst by construction.  The fallback is REPORTED.
    base = PIPE.old_to_new(task["full_tex"], filepath="d.tex").content
    bare_gold = _typ_with_e(base, task["e_snippet"])
    note = ""
    if not compile_typst(bare_gold):
        alt = PIPE.old_to_new(task["gold_compat_tex"],
                              filepath="document.tex").content
        if compile_typst(alt):
            bare_gold = alt
            note = ("bare: native base from the R gold does not compile; "
                    "using the delivered artifact as the native gold")
            ok.append(note)
        else:
            fail.append("bare: no compiling native gold could be constructed")
    (ok if compile_typst(bare_gold) else fail).append(
        "bare: native gold compiles" if compile_typst(bare_gold)
        else "bare: native gold does NOT compile")
    (ok if r_ok(bare_gold, task) else fail).append(
        "bare: R oracle passes" if r_ok(bare_gold, task)
        else "bare: R oracle FAILS")
    (ok if e_ok(bare_gold, task) else fail).append(
        "bare: E carried" if e_ok(bare_gold, task) else "bare: E missing")
    # 3. load-bearing
    stripped = re.sub(r"(?ms)^\s*%\s*@TYPST-PASSTHROUGH.*?%\s*@END-TYPST-PASSTHROUGH\s*$",
                      "", task["gold_compat_tex"])
    try:
        no_e = PIPE.old_to_new(stripped, filepath="d.tex").content
        (fail if e_ok(no_e, task) else ok).append(
            "strip: E still present after removing the block (LEAK)"
            if e_ok(no_e, task) else "strip: E vanishes with the block")
    except ConversionError as e:
        ok.append(f"strip: layer refuses the stripped copy ({str(e)[:50]})")
    # 4. handout not pre-solved
    if e_ok(task["partial_tex"], task) or e_ok(task["partial_typ"], task):
        fail.append("handout already carries E -- pre-solved")
    else:
        ok.append("handout does not carry E")
    if not any(i["route"] == "E" for i in task["plan"]):
        fail.append("planner did NOT route this task to E")
    else:
        ok.append("planner routes the requirement to E")
    return ok, fail


SYS_BARE = """You are an expert Typst author. The user gives you an incomplete \
Typst document and a requirement; complete it so the requirement is satisfied.

Requirements:
1. Write exactly ONE document.
2. Keep everything already in the document; only ADD what the requirement asks.
3. Output only the document source, with no extra explanation or commentary."""

SYS_COMPAT = """You are an expert LaTeX author working through a compatibility \
layer. The user wants a Typst deliverable, but your working file is LaTeX: when \
you save it, the layer deterministically re-expresses it in Typst and returns \
that to the user. Write the LaTeX exactly as you normally would.

A coverage planner has already routed the requirement. Follow its plan exactly:

* R items -- write normal LaTeX. The layer translates them.
* E items -- write the MINIMAL raw Typst needed inside a protected region:

    % @TYPST-PASSTHROUGH
    % <raw Typst here>
    % @END-TYPST-PASSTHROUGH

  The layer preserves those lines verbatim and strips the `% ` prefix. Every
  line of that region must be real Typst, not a note about it. Do not put R
  content inside the protected region. Put any target-language definitions
  BEFORE the content they must affect.

Requirements:
1. Write exactly ONE document.
2. Keep everything already in the document; only ADD what the requirement asks.
3. Output only the document source, with no extra explanation or commentary."""

# Guide/skill: same bare system prompt plus the frozen reference paragraph.
SYS_GUIDE = (SYS_BARE + "\n" + SYSTEM_GUIDE[len(SYSTEM_BASE):]).rstrip()
SYS_SKILL = (SYS_BARE + "\n" + SYSTEM_SKILL[len(SYSTEM_BASE):]).rstrip()

USER_TMPL = """### Current document

{partial}

### Requirement

{hint}

### Coverage plan

{plan}

### Output

Write your completed document to `{fname}` in this directory."""

OUTRO = ("When you are done, reply with a single line: [DONE] document.{ext}. "
         "Do not output anything other than the document source.\n"
         "Do not compile, render, or test the document; write it once and stop.")


def _reps_from_argv() -> list[int]:
    """``--reps 2,3`` selects which reps this invocation scaffolds."""
    for i, a in enumerate(sys.argv):
        if a == "--reps":
            return [int(x) for x in sys.argv[i + 1].split(",")]
        if a.startswith("--reps="):
            return [int(x) for x in a.split("=", 1)[1].split(",")]
    return [1]


def _conds_from_argv() -> list[str]:
    """``--conds typst_guide,typst_retry,typst_skill`` restricts the scaffold /
    judge to a subset -- so the existing bare/compat dirs and their results file
    are never opened by a supplement run.  The DEFAULT is the two original
    conditions: a bare ``--judge`` therefore can never silently mix supplement
    rows into the frozen ``results_cov.json``; a supplement pass must name its
    conds and its ``--out`` file explicitly."""
    for i, a in enumerate(sys.argv):
        if a == "--conds":
            return [x for x in sys.argv[i + 1].split(",") if x]
        if a.startswith("--conds="):
            return [x for x in a.split("=", 1)[1].split(",") if x]
    return ["bare_typst", "compat_typst"]


def _safe_reset(rd: Path) -> None:
    """Wipe a rep dir -- but NEVER one that already holds an agent deliverable.

    Rep 1 was dispatched on 2026-09-15; re-scaffolding the whole set would have
    deleted its ``document.typ`` / ``document.tex`` (and a run is not
    reproducible once the dispatch is gone).  Refuse loudly instead.
    """
    if rd.exists():
        keep = sorted(p.name for p in rd.iterdir()
                      if p.name.startswith("document.")
                      and p.suffix in (".typ", ".tex"))
        if keep:
            raise SystemExit(f"REFUSING to wipe {rd}: it holds {keep}")
    shutil.rmtree(rd, ignore_errors=True)


def _dispatch_tail(cond: str, ext: str) -> str:
    """Per-condition sign-off. bare/guide/skill/compat are one-shot writes (the
    OUTRO bans compiling); only retry runs the frozen 3-round compile loop, and
    skill adds the frozen SKILL.md pointer before the sign-off. All three strings
    are imported verbatim from the pure-R run_agent so the affordance is byte-
    identical to the audited 6-condition experiment."""
    if cond == "typst_retry":
        return _RA.RETRY_INSTRUCTION + _RA.OUTRO_RETRY
    if cond == "typst_skill":
        return (_RA.SKILL_INSTRUCTION.format(skill_path=_RA.SKILL_MD)
                + "\n" + OUTRO.format(ext=ext))
    return OUTRO.format(ext=ext)


_SYS_FOR = {"bare_typst": SYS_BARE, "compat_typst": SYS_COMPAT,
            "typst_guide": SYS_GUIDE, "typst_retry": SYS_BARE,
            "typst_skill": SYS_SKILL}


def scaffold(task: dict) -> list[dict]:
    tid = task["id"]
    if not re.fullmatch(r"cov_[a-z0-9]+_[a-z]+", tid):
        raise SystemExit(f"REFUSING: {tid!r} is not cov_<donor>_<e>")
    tdir = (RUNS / tid).resolve()
    if tdir.parent != RUNS.resolve():
        raise SystemExit(f"REFUSING: {tdir} escapes {RUNS}")
    plan_txt = render_plan(plan_requirement(task["hint"]))
    rows = []
    for cond in _conds_from_argv():
        if cond not in CONDS:
            raise SystemExit(f"unknown condition {cond!r}")
        bare = cond in TARGET_CONDS     # target-typst side (bare/guide/retry/skill)
        ext = "typ" if bare else "tex"
        fname = f"document.{ext}"
        partial = task["partial_typ"] if bare else task["partial_tex"]
        sys_msg = _SYS_FOR[cond]
        # The plan is the compat condition's instrument: for the target-typst
        # side (bare/guide/retry/skill) there is no R/E split to route -- the
        # agent writes Typst throughout -- so handing it a plan that says "write
        # normal LaTeX" would be noise and would leak the routing.
        user = USER_TMPL.format(
            partial=partial, hint=task["hint"],
            plan=plan_txt if cond == "compat_typst" else
                 "(not applicable -- you are writing the target language directly)",
            fname=fname)
        for rep in _reps_from_argv():
            run_dir = RUNS / tid / cond / f"rep{rep}"
            if run_dir.resolve().parent.parent != tdir:
                raise SystemExit(f"REFUSING: {run_dir} escapes {tdir}")
            _safe_reset(run_dir)
            run_dir.mkdir(parents=True)
            run_dir.joinpath(f"partial.{ext}").write_text(partial, encoding="utf-8")
            run_dir.joinpath("coverage_plan.json").write_text(
                json.dumps(task["plan"], indent=2, ensure_ascii=False),
                encoding="utf-8")
            run_dir.joinpath("system_prompt.txt").write_text(sys_msg, encoding="utf-8")
            run_dir.joinpath("user_prompt.txt").write_text(user, encoding="utf-8")
            run_dir.joinpath("dispatch.txt").write_text(
                "### SYSTEM\n" + sys_msg + "\n\n### USER\n" + user
                + "\n\n" + _dispatch_tail(cond, ext), encoding="utf-8")
            rows.append({"task": tid, "condition": cond, "rep": rep,
                         "dir": str(run_dir), "output": fname,
                         "fmt": ext,
                         "key": f"{tid}|{cond}|{rep}"})
    return rows


def _reps_on_disk(tid: str, cond: str) -> list[int]:
    """Every ``rep<N>`` directory that exists for this (task, condition)."""
    base = RUNS / tid / cond
    return sorted(int(m.group(1)) for m in
                  (re.fullmatch(r"rep(\d+)", p.name) for p in base.glob("rep*"))
                  if m) if base.exists() else []


def _judge_one(t: dict, cond: str, rep: int, rows: list) -> None:
    """Score ONE run, on the artifact the user received.

    Only ``compat_typst`` passes through the layer; the target-typst side
    (bare/guide/retry/skill) delivers ``document.typ`` directly, so it is graded
    verbatim -- no conversion step."""
    d = RUNS / t["id"] / cond / f"rep{rep}"
    ext = "tex" if cond == "compat_typst" else "typ"
    f = d / f"document.{ext}"
    rec = {"task": t["id"], "condition": cond, "rep": rep, "r_id": t["r_id"],
           "e_key": t["e_key"], "e_can": t["e_can"],
           "compile": False, "R": False, "E": False, "e2e": False,
           "conv": None, "err": ""}
    if not f.exists():
        rec["err"] = f"missing document.{ext}"
        rows.append(rec)
        return
    src = f.read_text(encoding="utf-8", errors="replace")
    if cond != "compat_typst":
        delivered = src
    else:
        try:
            delivered = PIPE.old_to_new(src, filepath=str(f)).content
            rec["conv"] = True
        except ConversionError as e:
            rec["conv"] = False
            rec["err"] = f"layer refused: {str(e)[:100]}"
            rows.append(rec)
            return
    rec["compile"] = compile_typst(delivered)
    rec["R"] = bool(rec["compile"] and r_ok(delivered, t))
    rec["E"] = bool(rec["compile"] and e_ok(delivered, t))
    rec["e2e"] = rec["R"] and rec["E"]
    (d / "document_delivered.typ").write_text(delivered, encoding="utf-8")
    rows.append(rec)


def judge() -> None:
    """R / E / end-to-end per run, on the DELIVERED artifact.

    Reps are discovered on disk, so one invocation scores every repetition
    (1, 2, 3, ...) that has been dispatched -- rep 1 is never silently dropped
    when a later wave is added.  ``--conds`` restricts to a subset and ``--out``
    redirects the write, so a supplement pass (guide/retry/skill) never touches
    the frozen ``results_cov.json`` the bare/compat numbers live in.
    """
    rows: list[dict] = []
    conds = _conds_from_argv()
    reps = _reps_from_argv() if "--reps" in " ".join(sys.argv) else None
    out_name = "results_cov.json"
    for i, a in enumerate(sys.argv):
        if a == "--out":
            out_name = sys.argv[i + 1]
    for t in TASKS_COV:
        for cond in conds:
            disk = _reps_on_disk(t["id"], cond)
            for rep in (disk if reps is None else [r for r in disk if r in reps]):
                _judge_one(t, cond, rep, rows)

    out = HERE / out_name
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{'task':18s} {'E族':8s} {'can':5s} {'cond':13s} {'编译':4s} {'R':4s} {'E':4s} "
          f"{'端到端':5s} note")
    for r in rows:
        print(f"{r['task']:18s} {r['e_key']:8s} {str(r['e_can']):5s} "
              f"{r['condition']:13s} {str(r['compile']):5s} {str(r['R']):5s} "
              f"{str(r['E']):5s} {str(r['e2e']):5s} {r['err'][:44]}")
    print()
    for cond in CONDS:
        rs = [r for r in rows if r["condition"] == cond]
        if not rs:
            continue
        n = len(rs)
        print(f"{cond:13s} n={n}  R {sum(r['R'] for r in rs)}/{n}  "
              f"E {sum(r['E'] for r in rs)}/{n}  "
              f"e2e {sum(r['e2e'] for r in rs)}/{n}")
    print("\n按 E 族（只有 E 会被构造难度影响）:")
    for k in ("show", "state", "count", "restyle", "dates", "toc"):
        for cond in CONDS:
            rs = [r for r in rows if r["e_key"] == k and r["condition"] == cond]
            if rs:
                print(f"  {k:8s} {cond:13s} n={len(rs)} R {sum(r['R'] for r in rs)} "
                      f"E {sum(r['E'] for r in rs)}")
    print(f"\nwrote {out.name}")


def main() -> None:
    attach_plans()
    if "--judge" in sys.argv:
        judge()
        return
    only = "--gate-only" in sys.argv
    # A wave that is not the original one gets its own manifest, so the rep-1
    # manifest that already describes dispatched runs is never overwritten.
    # "Not the original" now covers TWO axes: a non-default rep set AND a
    # restricted --conds set (the guide/retry/skill supplement), either of which
    # must land in a separate manifest.
    reps = _reps_from_argv()
    conds = _conds_from_argv()
    suffix = ""
    if reps != [1]:
        suffix += "_r" + "".join(str(r) for r in reps)
    if list(conds) != list(ORIGINAL_CONDS):
        suffix += "_supp"
    manifest = MANIFEST.replace(".json", suffix + ".json")
    all_ok, man = True, []
    for t in TASKS_COV:
        ok, fail = gate(t)
        if fail:
            all_ok = False
        es = [i["label"] for i in t["plan"] if i["route"] == "E"]
        print(f"== {t['id']:18s} R={t['r_id']:4s} E={t['e_key']:8s} "
              f"can={str(t['e_can']):5s} plan={es}")
        for f_ in fail:
            print("   FAIL  " + f_)
        # Notes (non-failure messages that matter) are printed too: the native-
        # gold fallback must be visible, not silently applied.
        for o in ok:
            if "native base" in o:
                print("   NOTE  " + o)
        if not only:
            man.extend(scaffold(t))
    print(f"\nGATE: {'PASS' if all_ok else 'FAIL'}   ({len(TASKS_COV)} tasks)")
    if not all_ok:
        raise SystemExit(1)
    if only:
        return
    (HERE / manifest).write_text(json.dumps(man, indent=2, ensure_ascii=False),
                                 encoding="utf-8")
    print(f"{manifest}: {len(man)} runs -> runs/cov_*")


if __name__ == "__main__":
    main()
