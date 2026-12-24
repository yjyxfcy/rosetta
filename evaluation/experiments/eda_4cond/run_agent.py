"""Generate dispatch prompts + manifest for the eda_4cond experiment.

Mirrors experiments/texfix_5cond/run_agent.py: each run's dispatch.txt is a
self-contained single file (system + user + output instructions) a subagent
reads, completes the module, and writes the deliverable.

Usage:
  uv run python experiments/eda_4cond/run_agent.py [--tasks R3 S4] [--conds bare_verilog compat_sv]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from setup import COND_INPUT  # noqa: E402

# Non-retry conditions (bare_verilog, bare_sv, sv_guide, sv_skill, compat_sv) are
# pure one-shot writes: the agent may READ the embedded guide / SKILL.md file, but
# must NOT lint/compile/simulate its deliverable -- writing it once and stopping is
# the point. Only sv_retry runs the sv_check loop. Reading a reference file is not
# "executing", so OUTRO_ONESHOT still permits the guide/skill affordance. (Matches
# the guard proven in sql_prql_3cond / bash_nu_3cond, and now texfix_5cond.)
OUTRO_ONESHOT = ("When you are done, reply with a single line: "
                 "[DONE] <output-filename>. Do not output anything other than the module source.\n"
                 "Do not execute, compile, lint, or test the module; write it once and stop.")
OUTRO_RETRY = ("When you are done, reply with a single line: "
               "[DONE] <output-filename>. Do not output anything other than the module source.")

SKILL_MD = HERE / "skill" / "sv" / "SKILL.md"
SV_CHECK = HERE / "sv_check.py"

SKILL_INSTRUCTION = """### SKILL (sv_skill condition)
A SystemVerilog reference skill is available at the file `{skill_path}`. Read it
only if you need the exact SV syntax for a construct you are about to write;
reading it consumes tokens, so skip it when you already know the syntax. It
contains correct recipes and known lint traps for Verilator.
"""

RETRY_INSTRUCTION = """### RETRY LOOP (sv_retry condition)
After your first draft, verify and fix it by compiling the module (up to 3 rounds):
1. After writing `module.sv`, run `uv run python {sv_check} {out_abs}`.
2. If it prints `[OK]`, you are done.
3. If it prints `[LINT ERROR]`: read the error, fix `module.sv` accordingly, and run the check again.
4. Each round, only fix the reported errors; do not remove the behavior required by the task. Repeat at most 3 rounds.
The final `module.sv` should be the last fixed version.
A file `lint_gate.sv` may be present in your working directory; the check uses it
as the structural gate. If the error mentions an interface type (e.g. `Cannot
find file containing interface: 'counter_if'`), the module must DEFINE that
interface and connect its ports through it (derive the interface signals from
the port list in the skeleton; the modport is `dut`).
Scope discipline: this loop is all you may run — at most 3 rounds of this single
check command on your deliverable file; run no other commands, do not access the
network, and do not read any golden/reference/expected answer files or any
grading/evaluation source.
"""


def build_dispatch(run_dir: Path, out_name: str, cond: str):
    system = (run_dir / "system_prompt.txt").read_text(encoding="utf-8")
    user = (run_dir / "user_prompt.txt").read_text(encoding="utf-8")
    body = (
        "### SYSTEM\n" + system + "\n\n"
        "### USER\n" + user + "\n\n"
        "### OUTPUT\n"
        f"Write your completed module source code to the file `{out_name}` in your "
        "current working directory, using UTF-8/ASCII encoding.\n\n"
        + (RETRY_INSTRUCTION.format(sv_check=SV_CHECK.as_posix(),
                                    out_abs=(run_dir / out_name).as_posix()) if cond == "sv_retry" else "")
        + (SKILL_INSTRUCTION.format(skill_path=SKILL_MD) if cond == "sv_skill" else "")
        + (OUTRO_RETRY if cond == "sv_retry" else OUTRO_ONESHOT)
    )
    (run_dir / "dispatch.txt").write_text(body, encoding="utf-8")


def main():
    argv = sys.argv[1:]
    # --manifest lets the new-feature trio (which lives in manifest_newfeat.json,
    # not in the 468-run main manifest) have its dispatch rebuilt without the
    # 468-run file being read or rewritten.
    names = _flag_values(argv, "--manifest")
    manifest_path = HERE / (names[0] if names else "manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    only_tasks = _flag_values(argv, "--tasks")
    only_conds = _flag_values(argv, "--conds")
    only_tasks = set(only_tasks) if only_tasks else None
    only_conds = set(only_conds) if only_conds else None
    hit = 0
    for m in manifest:
        if only_tasks and m["task"] not in only_tasks:
            continue
        if only_conds and m["condition"] not in only_conds:
            continue
        run_dir = HERE.parents[1] / m["dir"]
        build_dispatch(run_dir, m["output"], m["condition"])
        m["prompt_file"] = str(run_dir / "dispatch.txt")
        hit += 1
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    from collections import Counter
    print(f"{manifest_path.name}: {len(manifest)} runs ({hit} dispatch rebuilt), "
          f"conds={dict(Counter(m['condition'] for m in manifest))}")


def _flag_values(argv: list[str], flag: str) -> list[str] | None:
    """Values following ``flag``, stopping at the next ``--option``."""
    if flag not in argv:
        return None
    vals: list[str] = []
    i = argv.index(flag) + 1
    while i < len(argv) and not argv[i].startswith("--"):
        vals.append(argv[i])
        i += 1
    return vals


if __name__ == "__main__":
    main()