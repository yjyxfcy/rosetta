"""Generate dispatch prompts + runlist for the bash_nu_3cond experiment.

Mirrors experiments/sql_prql_3cond/run_agent.py: each run's dispatch.txt is a
self-contained single file (system + user + output instructions) a subagent
reads, writes one script (script.sh or script.nu), and signs off.  Also emits
runlist.json [[key, promptFile, out, false], ...] for the workflow.

Usage:
  uv run python experiments/bash_nu_3cond/run_agent.py [--tasks bn_task_01 bn_task_02] [--conds bash_native nu_native]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

OUTRO_ONESHOT = ("When you are done, reply with a single line: "
                 "[DONE] <output-filename>. Do not output anything other than the script source.\n"
                 "Do not execute, compile, or test the script; write it once and stop.")
OUTRO_RETRY = ("When you are done, reply with a single line: "
               "[DONE] <output-filename>. Do not output anything other than the script source.")

SKILL_MD = HERE / "skill" / "nushell" / "SKILL.md"

SKILL_INSTRUCTION = """### SKILL (nu_skill condition)
A Nushell 0.114 reference skill is available at the file `{skill_path}`. Read it
only if you need the exact Nushell syntax for a construct you are about to write;
reading it consumes tokens, so skip it when you already know the syntax. It
contains correct recipes and known pitfalls for writing Nushell scripts.
"""

RETRY_INSTRUCTION = """### RETRY LOOP (nu_retry condition)
After your first draft, verify and fix it by running the script (up to 3 rounds):
1. After writing `script.nu`, run `nu --no-config-file script.nu` from the directory that contains the script (the data files are in that directory too).
2. If it runs with no errors, you are done.
3. If it fails: read the errors (syntax or runtime), fix `script.nu` accordingly, and run it again.
4. Each round, only fix the reported errors; do not remove the data-processing steps required by the task. Repeat at most 3 rounds.
The final `script.nu` should be the last fixed version.
Scope discipline: this loop is all you may run — at most 3 rounds of this single
check command on your deliverable file; run no other commands, do not access the
network, and do not read any golden/reference/expected answer files or any
grading/evaluation source.
"""


OUTPUT_PAIR = """### OUTPUT
Write TWO files in your current working directory, both UTF-8/ASCII:
  - `script.sh` — the Bash script, with the `# @NU-PASSTHROUGH` block left empty
  - `final.nu`  — the Nushell-only step, as a standalone Nushell script

When you are done, reply with a single line: [DONE] script.sh. Do not output
anything other than the script sources.
Do not execute, compile, or test the scripts; write them once and stop."""


def build_dispatch(run_dir: Path, out_name: str, cond: str):
    system = (run_dir / "system_prompt.txt").read_text(encoding="utf-8")
    user = (run_dir / "user_prompt.txt").read_text(encoding="utf-8")
    is_retry = cond == "nu_retry"
    if cond == "nu_pair":
        tail = OUTPUT_PAIR
    else:
        tail = (
            "### OUTPUT\n"
            f"Write your single script source to the file `{out_name}` in your "
            "current working directory, using UTF-8/ASCII encoding.\n\n"
            + (RETRY_INSTRUCTION if is_retry else "")
            + (SKILL_INSTRUCTION.format(skill_path=SKILL_MD) if cond == "nu_skill" else "")
            + (OUTRO_RETRY if is_retry else OUTRO_ONESHOT)
        )
    body = "### SYSTEM\n" + system + "\n\n### USER\n" + user + "\n\n" + tail
    (run_dir / "dispatch.txt").write_text(body, encoding="utf-8")


def main():
    manifest_name = "manifest.json"
    if "--manifest" in sys.argv:
        manifest_name = sys.argv[sys.argv.index("--manifest") + 1]
    runlist_name = "runlist.json"
    if "--runlist" in sys.argv:
        runlist_name = sys.argv[sys.argv.index("--runlist") + 1]
    manifest = json.loads((HERE / manifest_name).read_text(encoding="utf-8"))
    only_tasks = None
    if "--tasks" in sys.argv:
        only_tasks = set(sys.argv[sys.argv.index("--tasks") + 1:])
    only_conds = None
    if "--conds" in sys.argv:
        only_conds = set(sys.argv[sys.argv.index("--conds") + 1:])

    runlist = []
    for m in manifest:
        if only_tasks and m["task"] not in only_tasks:
            continue
        if only_conds and m["condition"] not in only_conds:
            continue
        run_dir = HERE.parents[1] / m["dir"]
        is_retry = m["condition"] == "nu_retry"
        build_dispatch(run_dir, m["output"], m["condition"])
        m["prompt_file"] = (run_dir / "dispatch.txt").as_posix()
        runlist.append([f"{m['task']}|{m['condition']}|{m['rep']}",
                        m["prompt_file"],
                        (run_dir / m["output"]).as_posix(), is_retry])

    (HERE / manifest_name).write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    (HERE / runlist_name).write_text(
        json.dumps(runlist, indent=2), encoding="utf-8")

    from collections import Counter
    print(f"{runlist_name}: {len(runlist)} runs, "
          f"conds={dict(Counter(r[0].split('|')[1] for r in runlist))}")
    print(f"{manifest_name}: {len(manifest)} runs total")


if __name__ == "__main__":
    main()