"""Build goldens + workspaces for the 5-condition full-loop pilot (P1-P6).

For each task:
  golden/<tid>/full.tex      complete LaTeX (compiles, has target structure)
  golden/<tid>/full.typ      forward translation of full.tex
  golden/<tid>/partial.tex   compilable but INCOMPLETE LaTeX (target structure removed)
  golden/<tid>/partial.typ   forward translation of partial.tex

Isolation check (must PASS before dispatch):
  checklist(full)=1.0 and checklist(partial)=0.0, in BOTH latex and typst forms,
  and all four documents compile.

Workspace layout:
  runs/<tid>/<cond>/rep<n>/
    system_prompt.txt   user_prompt.txt   task.json
    agent_input         the exact partial source the agent was handed

Prompts: system prompt is format-agnostic and IDENTICAL for bare_latex / bare_typst /
typst_retry; typst_guide appends a Typst usage guide; compat_typst appends a
tool-neutral simulated-environment paragraph (the compat layer presents a working-copy
format and delivers the finished document back into the user's format). User prompt is
the SAME template across all conditions ("请补全下面的文档") with the partial source
embedded: the 4 Typst conditions get the hand-written native Typst partial, bare_latex
and compat_typst get the identical machine LaTeX view (byte-identical prompts, no compat
framing sentence — per the advisor, the compat agent must not be told "this is a Typst
document" while reading LaTeX).

Usage:
  uv run python experiments/texfix_5cond/setup.py
"""
from __future__ import annotations
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent / "texfix_threeway"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from tasks import TASKS, checklist_for, PARADIGM_TASKS_20
from tasks_typst import NATIVE_TYPS
from experiments.texfix_threeway.evaluate import compile_typst, compile_latex, checklist_score
from compat_layer.adapters.typst_pipeline import TypstPipeline

REPS = 3

GOLDEN = HERE / "golden"
RUNS = HERE / "runs"

CONDITIONS = [
    "bare_latex",   # reads partial.tex, writes document.tex (evaluated as LaTeX)
    "bare_typst",   # reads partial.typ, writes document.typ
    "typst_guide",  # reads partial.typ, writes document.typ + Typst guide in system prompt
    "typst_retry",  # reads partial.typ, writes document.typ, K-round compile-fix loop
    "compat_typst", # reads partial.tex (projected), writes document.tex -> translate -> document.typ
    "typst_skill",  # reads partial.typ, writes document.typ; skill description in system, full SKILL.md read on demand
]

SYSTEM_BASE = """You are a professional document-writing assistant. The user gives you an incomplete document source; complete it into a complete, self-consistent, ready-to-use document.
Requirements:
1. Keep all existing content and formatting; only add the missing parts.
2. Complete it at its original scale: usually you only need to add the missing structures; do not expand the document to a longer length, and do not extend or rewrite the existing discussion.
3. The completed document must be complete, consistent, and syntactically correct source code.
4. Output only the completed document source code, with no extra explanation or commentary."""

SYSTEM_GUIDE = SYSTEM_BASE + """

Below is a quick reference for the target document language (the user's target document is written in this language; follow this syntax exactly when completing):

- Document-level settings: #set document(title: "..."), #set page(margin: 2cm)
- Headings: #set heading(numbering: "1.1"); level-1 heading =, level-2 ==, level-3 ===
- Bold *bold*, italics _italics_, monospace `code`
- Links: #link("https://example.com"), with custom text #link("url")[text]
- Math: #set math.equation(numbering: "(1)") enables numbering
  - Inline math $x^2$; display math on its own line between $ ... $
  - A numbered equation can be followed by a <label>, e.g. $E=mc^2$ <eq-energy>, referenced in the text as @eq-energy
- References: list them under a "= References" section at the end; cite them in the text with @key
- Date: the date needs a datetime type, e.g. #set document(date: datetime(year: 2026, month: 8, day: 17))
- Tables: #table(columns: (1fr, 2fr), [a], [b]), optionally wrapped in #figure
- Images: #figure(image("path.png"), caption: [...]) — or use a placeholder rectangle when no image file is available: #figure(rect(width: 100%, height: 2cm), caption: [...])
- Lists: unordered items start with "- ", ordered (numbered) items start with "+ "; nest a list by indenting it deeper
- Footnotes: #footnote[text] attaches a footnote
- Inline code: `code` (backticks) marks monospace text
- Block quote: #quote[text] renders an indented quotation
- Centered text: #align(center)[text] centers a run of text"""

SYSTEM_SKILL = SYSTEM_BASE + """

A Typst reference skill is available for this task. The skill's description is:

"Typst document-writing reference — recipes and pitfalls for every common
document structure (title blocks, headings, links, math, citations, tables,
figures, lists, footnotes, quotes, text styles)."

The full skill instructions live in a SKILL.md file. Read that file only when
you need the exact Typst syntax for a structure you are about to write; reading
it consumes tokens, so do not read it if you already know the syntax."""

# Compat simulated-environment paragraph (fully tool-neutral: never names a
# format, never names a translation/mechanism). It is the ONLY thing between
# bare_latex and compat_typst on the system side; the user prompt
# (USER_TEMPLATE + view) is byte-identical in both conditions. The agent is
# told the environment just presents the document and handles delivering the
# finished version to the user, so it works in the shown format and writes a
# complete document — exactly the contract bare_latex's agent gets. Crucially
# this does NOT name a second format or a conversion step, which would invite
# the agent to go investigate "how does the conversion work" (measured leakage:
# old wording caused 8/60 compat runs to peek at evaluate.py/translate.py and
# spiral to 20-124k tokens). No mechanism hint => no motive to look.
SYSTEM_COMPAT = SYSTEM_BASE + """

This environment presents the document to you and handles delivering your
completed version to the user. Edit the document in the format shown and save
the finished result; the environment takes care of delivery, so just focus on
producing a correct, complete document."""

USER_TEMPLATE = """Complete the document below. {hint}

Below is the document to complete:

{content}

Output only the completed document source code."""


def write_goldens(pipe: TypstPipeline, task: dict, hand: str):
    """Write goldens; returns (full_typ, part_typ, view). ``hand`` is the
    hand-written native-Typst partial; ``view`` its machine LaTeX translation."""
    tid = task["id"]
    d = GOLDEN / tid
    d.mkdir(parents=True, exist_ok=True)
    (d / "full.tex").write_text(task["full"], encoding="utf-8")
    (d / "partial.tex").write_text(task["partial"], encoding="utf-8")
    full_typ = pipe.old_to_new(task["full"], filepath=str(d / "full.tex"))
    part_typ = pipe.old_to_new(task["partial"], filepath=str(d / "partial.tex"))
    (d / "full.typ").write_text(full_typ.content, encoding="utf-8")
    (d / "partial.typ").write_text(part_typ.content, encoding="utf-8")
    # hand-written native Typst world document, and the machine LaTeX view that
    # bare_latex/compat_typst read (byte-identical inputs)
    (d / "partial_hand.typ").write_text(hand, encoding="utf-8")
    view = pipe.new_to_old(hand, filepath=str(d / "partial_hand.typ"))
    assert view.success, f"{tid}: new_to_old(hand) failed: {view.error}"
    (d / "view.tex").write_text(view.content, encoding="utf-8")
    return full_typ.content, part_typ.content, view.content


def verify_isolation(task: dict, full_typ, part_typ, hand, view, pipe: TypstPipeline):
    """Return (ok, rows). Positive control: full.tex/full.typ score 1.0 in their
    grammar. Negative controls: all four partials/view (both grammars) score 0.0.
    All must compile, plus an old_to_new(view) round-trip canary."""
    tid = task["id"]
    d = GOLDEN / tid
    checks = [
        ("full.tex",         "latex", task["full"]),
        ("partial.tex",      "latex", task["partial"]),
        ("full.typ",         "typst", full_typ),
        ("partial.typ",      "typst", part_typ),
        ("partial_hand.typ", "typst", hand),
        ("view.tex",         "latex", view),
    ]
    rows = []
    for fname, fmt, src in checks:
        score, detail = checklist_score(src, fmt, task)
        comp = compile_latex(src) if fmt == "latex" else compile_typst(src)
        rows.append({"file": fname, "fmt": fmt, "score": score,
                     "compile": comp, "detail": detail})
    rt = pipe.old_to_new(view, filepath=str(d / "view.tex"))
    rt_ok = bool(rt.success) and compile_typst(rt.content)
    rows.append({"file": "canary(old->new)", "fmt": "typst", "score": rt_ok,
                 "compile": rt_ok, "detail": {}, "special": True})

    def expect(r):
        if r.get("special"):
            return r["compile"]
        return r["score"] == (1.0 if "full" in r["file"] else 0.0) and r["compile"]

    ok = all(expect(r) for r in rows)
    return ok, rows


def build_workspace(task: dict, hand: str, view: str):
    """Materialize runs/<tid>/<cond>/rep<n>/. The 4 Typst conditions read the
    hand-written native Typst partial; bare_latex and compat_typst read the SAME
    machine LaTeX view (byte-identical content; compat adds one framing sentence
    via USER_COMPAT). No read-time hook / interception anymore."""
    tid = task["id"]
    for cond in CONDITIONS:
        for rep in range(1, REPS + 1):
            w = RUNS / tid / cond / f"rep{rep}"
            shutil.rmtree(w, ignore_errors=True)
            w.mkdir(parents=True, exist_ok=True)
            # system prompt: bare/retry share SYSTEM_BASE; compat adds the
            # tool-neutral simulated-environment paragraph (the only difference
            # between bare_latex and compat_typst on the system side).
            sys_prompt = SYSTEM_BASE
            if cond == "typst_guide":
                sys_prompt = SYSTEM_GUIDE
            elif cond == "typst_skill":
                sys_prompt = SYSTEM_SKILL
            elif cond == "compat_typst":
                sys_prompt = SYSTEM_COMPAT
            (w / "system_prompt.txt").write_text(sys_prompt, encoding="utf-8")
            # user prompt: bare_latex & compat_typst embed the SAME machine
            # LaTeX view with the SAME generic template (byte-identical prompts,
            # no compat framing sentence per the advisor). typ conds embed the
            # hand-written native Typst partial.
            if cond in ("bare_latex", "compat_typst"):
                user = USER_TEMPLATE.format(hint=task["hint"], content=view.strip())
                ext = "tex"
                src = view
            else:
                user = USER_TEMPLATE.format(hint=task["hint"], content=hand.strip())
                ext = "typ"
                src = hand
            (w / "user_prompt.txt").write_text(user, encoding="utf-8")
            # agent input reference file
            (w / f"partial.{ext}").write_text(src, encoding="utf-8")
            (w / "task.json").write_text(
                json.dumps({"id": tid, "name": task["name"], "hint": task["hint"],
                            "condition": cond, "rep": rep},
                           ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    pipe = TypstPipeline(verbose=False)
    tasks = [t for t in TASKS if t["id"] in PARADIGM_TASKS_20]
    if "--tasks" in sys.argv:
        ids = set(sys.argv[sys.argv.index("--tasks") + 1:])
        tasks = [t for t in TASKS if t["id"] in ids]
    all_ok = True
    for task in tasks:
        tid = task["id"]
        hand = NATIVE_TYPS.get(tid)
        if hand is None:
            print(f"\n=== {tid}  NO NATIVE_TYPS ENTRY — SKIPPED (not in 20-task paradigm) ===")
            all_ok = False
            continue
        full_typ, part_typ, view = write_goldens(pipe, task, hand)
        ok, rows = verify_isolation(task, full_typ, part_typ, hand, view, pipe)
        all_ok &= ok
        print(f"\n=== {tid}  {task['name']}  {'OK' if ok else 'FAIL'} ===")
        for r in rows:
            if r.get("special"):
                print(f"  {r['file']:14s} {r['fmt']:6s} compile={'Y' if r['compile'] else 'N'}   "
                      f"{'rt-ok' if r['compile'] else 'rt-FAIL'}")
                continue
            miss = [k for k, v in r["detail"].items() if not v["hit"]]
            hit = [k for k, v in r["detail"].items() if v["hit"]]
            tag = "all-hit" if r["score"] == 1.0 else (f"missing:{','.join(miss)}" if miss else "0-hit")
            print(f"  {r['file']:14s} {r['fmt']:6s} score={r['score']:.2f} "
                  f"compile={'Y' if r['compile'] else 'N'}   {tag}")
        build_workspace(task, hand, view)

    print(f"\n{'ALL ISOLATION CHECKS PASSED' if all_ok else 'SOME CHECKS FAILED — FIX TASKS/REGEXES FIRST'}")

    # sanity: bare_latex/bare_typst/typst_retry share SYSTEM_BASE; compat_typst
    # adds only the tool-neutral env paragraph; bare_latex & compat_typst user
    # prompts (template + view content) are byte-identical.
    first = tasks[0] if tasks else TASKS[0]
    w = lambda c: RUNS / first["id"] / c / "rep1"
    base_sys = w("bare_latex").joinpath("system_prompt.txt").read_text(encoding="utf-8")
    same_ok = all(
        w(c).joinpath("system_prompt.txt").read_text(encoding="utf-8") == base_sys
        for c in ("bare_typst", "typst_retry"))
    compat_sys_ok = w("compat_typst").joinpath("system_prompt.txt").read_text(encoding="utf-8") == SYSTEM_COMPAT
    user_ok = w("bare_latex").joinpath("user_prompt.txt").read_text(encoding="utf-8") \
        == w("compat_typst").joinpath("user_prompt.txt").read_text(encoding="utf-8")
    if same_ok and compat_sys_ok and user_ok:
        print("Prompt sanity OK: bare conds share SYSTEM_BASE; compat adds the env paragraph;")
        print("  bare_latex/compat_typst user prompt bytes identical (same view content)")
    else:
        print(f"PROMPT SANITY FAIL same={same_ok} compat_sys={compat_sys_ok} user_bare==compat={user_ok}")

    manifest = [
        {
            "task": task["id"],
            "condition": condition,
            "rep": rep,
            "dir": (RUNS / task["id"] / condition / f"rep{rep}")
                .relative_to(ROOT).as_posix(),
        }
        for task in tasks
        for condition in CONDITIONS
        for rep in range(1, REPS + 1)
    ]
    (HERE / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
