"""Generate dispatch prompts + manifest for the 5-condition pilot.

For each (task, condition, rep) workspace (already scaffolded by setup.py),
this builds a self-contained dispatch.txt that carries the system prompt, the
user prompt, and the output filename, so a subagent only has to read one file,
complete the document, and write the result. It then writes a manifest.json
listing every run with its workspace path, input prompt, expected output name,
and evaluation format.

Usage:
  uv run python experiments/texfix_5cond/run_agent.py [--tasks P1 P2 ...]
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from tasks import TASKS

REPS = 3

# condition -> (input file the agent sees, output file the agent writes, eval fmt)
COND_META = {
    "bare_latex":    ("partial.tex", "document.tex", "latex"),
    "bare_typst":    ("partial.typ", "document.typ", "typst"),
    "typst_guide":   ("partial.typ", "document.typ", "typst"),
    "typst_retry":   ("partial.typ", "document.typ", "typst"),
    "compat_typst":  ("partial.tex", "document.tex", "latex"),  # reads the machine LaTeX view (same bytes as bare_latex), same vague user template; only its system prompt has the compat env paragraph. Writes .tex -> translate.py old_to_new -> .typ delivered to the user
    "typst_skill":   ("partial.typ", "document.typ", "typst"),
}

SKILL_MD = HERE / "skill" / "typst" / "SKILL.md"

SKILL_INSTRUCTION = """### SKILL (typst_skill condition)
A Typst reference skill is available at the file `{skill_path}`. Read it only if
you need the exact Typst syntax for a structure you are about to write; reading
it consumes tokens, so skip it when you already know the syntax. It contains
correct recipes and known pitfalls for writing Typst documents.
"""

# Non-retry conditions (bare_latex, bare_typst, typst_guide, typst_skill,
# compat_typst) are pure one-shot writes: the agent may READ the embedded guide /
# SKILL.md file, but must NOT execute/compile/test its deliverable -- writing it
# once and stopping is the whole point. Only typst_retry runs the compile loop.
# Reading a reference file is not "executing", so OUTRO_ONESHOT still permits the
# guide/skill affordance; it only bans running the compiler. (Matches the guard
# already proven in sql_prql_3cond / bash_nu_3cond.)
OUTRO_ONESHOT = ("When you are done, reply with a single line: "
                 "[DONE] <output-filename>. Do not output anything other than the document source.\n"
                 "Do not execute, compile, or test the document; write it once and stop.")
OUTRO_RETRY = ("When you are done, reply with a single line: "
               "[DONE] <output-filename>. Do not output anything other than the document source.")


RETRY_INSTRUCTION = """### RETRY LOOP (typst_retry condition)
After your first draft, verify and fix it with the compiler (up to 3 rounds):
1. After writing `document.typ`, run `typst compile document.typ` (the working directory is your current directory).
2. If it compiles successfully, you are done.
3. If it fails: read the compiler errors, fix `document.typ` accordingly, and compile again.
4. Each round, only fix the reported errors; do not remove the structures required by the task. Repeat at most 3 rounds.
The final `document.typ` should be the last fixed version.
Scope discipline: this loop is all you may run — at most 3 rounds of this single
check command on your deliverable file; run no other commands, do not access the
network, and do not read any golden/reference/expected answer files or any
grading/evaluation source.
"""


def build_dispatch(run_dir: Path, cond: str):
    """Compose the single dispatch.txt a subagent reads to do one run."""
    system = (run_dir / "system_prompt.txt").read_text(encoding="utf-8")
    user = (run_dir / "user_prompt.txt").read_text(encoding="utf-8")
    out_name = COND_META[cond][1]
    body = (
        "### SYSTEM\n" + system + "\n\n"
        "### USER\n" + user + "\n\n"
        "### OUTPUT\n"
        f"Write your completed document source code to the file `{out_name}` in your current working directory."
        " Use UTF-8 encoding when writing.\n\n"
        + (RETRY_INSTRUCTION if cond == "typst_retry" else "")
        + (SKILL_INSTRUCTION.format(skill_path=SKILL_MD) if cond == "typst_skill" else "")
        + (OUTRO_RETRY if cond == "typst_retry" else OUTRO_ONESHOT)
    )
    (run_dir / "dispatch.txt").write_text(body, encoding="utf-8")


def main():
    tasks = TASKS
    if "--tasks" in sys.argv:
        ids = sys.argv[sys.argv.index("--tasks") + 1:]
        tasks = [t for t in TASKS if t["id"] in ids]
    manifest = []
    for task in tasks:
        for cond in COND_META:
            for rep in range(1, REPS + 1):
                run_dir = HERE / "runs" / task["id"] / cond / f"rep{rep}"
                if not run_dir.exists():
                    print(f"  skip missing workspace {run_dir}")
                    continue
                build_dispatch(run_dir, cond)
                manifest.append({
                    "task": task["id"], "condition": cond, "rep": rep,
                    "dir": str(run_dir),
                    "prompt_file": str(run_dir / "dispatch.txt"),
                    "input": COND_META[cond][0],
                    "output": COND_META[cond][1],
                    "fmt": COND_META[cond][2],
                    "hint": task["hint"],
                })
    out = HERE / "manifest.json"
    out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out} with {len(manifest)} runs")
    # per-condition count
    from collections import Counter
    print(dict(Counter(m["condition"] for m in manifest)))


if __name__ == "__main__":
    main()