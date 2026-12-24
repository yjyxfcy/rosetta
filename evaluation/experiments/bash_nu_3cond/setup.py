"""Scaffold the bash_nu_3cond workspace + verify isolation before any agent.

Six conditions (mirror the texfix 6-condition paradigm):
  * A  bash_native -- agent writes Bash directly (the old / known tool).
  * B  nu_native   -- agent writes Nushell directly (the new tool, no docs).
  * D  nu_guide    -- agent writes Nushell directly, WITH a Nushell guide
                      (guide embedded in the system prompt, always read).
  * E  nu_retry    -- agent writes Nushell directly, then runs it and fixes
                      up to 3 rounds (compile/run-error correction loop).
  * F  nu_skill    -- agent writes Nushell directly; a Nushell reference skill
                      exists at skill/nushell/SKILL.md and the agent decides
                      whether to read it (opt-in, token-costly).
  * C  nu_compat   -- agent writes Bash (working-copy); the deterministic
                      compat layer (bashlex AST -> ShellOp IR -> Nu) delivers
                      the Nushell to the user.

Fairness (mirrors texfix_5cond / sql_prql_3cond):
  * all six conditions share ONE user template (data doc + task question),
    byte-identical; the language and tooling live in system_prompt.txt and the
    output file name (script.sh vs script.nu).
  * B vs D differ ONLY in D's system guide paragraph.
  * E and F share B's SYSTEM_NU verbatim; their extra instruction (retry loop /
    skill pointer) lives in the dispatch step, exactly like texfix's
    typst_retry / typst_skill.
  * A vs C share the SAME Bash-facing system paragraph; C's is SYSTEM_BASH
    plus a compat-environment note that pins the working-copy language to
    Bash and forbids writing Nu / inventing syntax (the frame-confound fix).

Isolation (runs before any agent; per task, in a fresh workspace):
  * bash -n on gold_bash, nu --ide-check on gold_nu  (dual syntax gate);
  * Exec(gold_bash) norm-equals Exec(gold_nu) on normalized stdout;
  * the deny-list scan is *empty* for both gold scripts (they never trip it),
    proving the gate baseline is BLOCK-safe before agent output is judged.
  * expected_bash.txt / expected_nu.txt are captured for evaluate.py.

Usage:
  uv run python experiments/bash_nu_3cond/setup.py [--tasks bn_task_01 ...]
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "benchmark" / "data"
sys.path.insert(0, str(HERE))

import sandbox                                   # noqa: E402
from benchmark.tasks import TASKS                 # noqa: E402
from compat import bash_to_nu, ConversionError    # noqa: E402

REPS = 3

# condition -> (output file the agent writes, judge format)
COND_META = {
    "bash_native": ("script.sh", "bash"),
    "nu_native":   ("script.nu", "nu"),
    "nu_guide":    ("script.nu", "nu"),
    "nu_retry":    ("script.nu", "nu"),
    "nu_skill":    ("script.nu", "nu"),
    "nu_compat":   ("script.sh", "compat"),
    # The official compat condition for the new-feature set from 2026-09-12.
    # nu_compat scores 0/9 on the three tasks where the register was measured
    # against nu_split (5/9) and nu_pair (7/9), and 7/9 is exactly what bare
    # Nushell scores on the same tasks -- the `#`-prefixed block was the whole
    # loss.  `nu_compat` is kept so the delivered 54-run batch stays scorable
    # and comparable; it is no longer the condition the paper reports.
    "nu_pair":     ("script.sh", "pair"),
}

SYSTEM_BASH = """You are an expert Bash scripter. The user gives you a data file \
description and a data question; write a Bash script that answers it.

Requirements:
1. Write exactly ONE script.
2. Only read/write files inside the working directory (relative paths).
3. The script must be complete, self-contained, and syntactically correct Bash.
4. Output only the script source, with no extra explanation or commentary."""

# Nu quick-reference for the nu_guide (D) condition. Deliberately generic
# (verifies against nu 0.114.1 syntax, never names benchmark files or answers).
NU_GUIDE = """### Nushell 0.114 quick reference
Nushell is a pipeline shell: `a | b | c` feeds a into b's output. Scripts are a
sequence of pipelines (one per line).

Files:
- `open --raw "x.tsv"`  read a text file as a raw string
- `open "x.tsv"`        read + parse as a table (csv/tsv/json auto-detected)
- `ls "glob/**/*"`      list files (unquoted glob); `| where type == file`
- `save "out.txt"`      write a value to a file; `save -f` overwrites
- `mkdir "d"` / `cp SRC DST` / `mv SRC DST` / `rm "f"` / `touch "f"`

Lines of a file: `open --raw "x.log" | lines`  -> a list of raw lines.
Columns of a parsed table: `open "x.tsv" | from tsv -n` (no inferred types);
field access is `$row.col` inside `each`/`where`, or `get col`/`select col1 col2`.

Text line handling (log parsing):
- split a line on spaces: `$l | split row ' '` -> list of fields `0..n`
- get field i:  `$l | split row ' ' | get 3`
- filter lines: `... | lines | where {|l| $l =~ "pattern"}`
- match a whole row against a pattern: `where {|r| ($r | values | str join " ") =~ "pat"}`

Numbers: text from `split row` is a *string*; cast with `| into float` / `| into int`
when comparing numerically, e.g. `where {|r| ($r.col | into float) > 85}`.

Filtering a table:
- `where {|r| $r.status == "ok"}`       closure form (record fields as vars)
- `where {|r| $r.mem > 85}`
- combine with `where {|r| $r.a == 1 and $r.b == 2}`

Projection / rename:
- `select a b`            keep columns
- `get col`               pull one column into a list
- `each {|r| $"($r.a) ($r.b)"}`   format rows as text lines

Sort / dedup / slice:
- `sort-by col` / `sort-by {|r| ($r.col | into float)}`  (numeric)
- `sort-by -col` (descending); `uniq` after sort; `first N` / `last N`
- whole-line sort of rows: `sort-by {|r| $"($r.a) ($r.b)"}`

Count / aggregate:
- `length`                       count items
- `| get col | math sum`         sum a column
- `| get col | into float | math avg | math round`
- group: `| group-by key | items {|k,v| {key: $k, count: ($v | length)}}`

Variables & strings:
- `let x = ("string")`  /  `let n = (expr)`         (parens = expression)
- `let n = (open --raw "x" | lines | length)`      command substitution
- interpolated string: `$"hello ($x)"`  — the variable keeps its `$` inside ()
- print: `print $"text ($x)"`, or `print (value)`

Conditionals & loops:
- `if $x != "ok" { print "FAIL" } else { print "PASS" }`
- iterate a list: `["a" "b"] | each {|f| print $"item ($f)" }`   (each returns
  the body's result list, so append `| ignore` if the body only prints)

Output: a script that ends with a value prints it; use `print` for explicit text.
A pipeline that ends on `lines`/`each` needs `| str join "\\n"` to print lines."""
SYSTEM_COMPAT = SYSTEM_BASH + """

This environment has a compatibility layer for the user's data question: it
presents the task to you in a working-copy script language you write fluently —
here, Bash — and when you save your script it deterministically re-expresses
that result in the user's preferred scripting language (Nushell) before
returning it to them. The translation is automatic. Write the Bash script
exactly as you normally would: same commands, pipelines, files and filters as
if the Bash were the final deliverable. Do not write in any other scripting
language, do not invent syntax, and do not alter the script to suit a different
language. The layer handles delivery to the user.

Exception (Nushell-only steps): if one step has no faithful Bash equivalent — a
Nushell-only feature — you may write that one step verbatim in Nushell as a
comment block between the markers `# @NU-PASSTHROUGH` and
`# @END-NU-PASSTHROUGH`, each Nushell line prefixed with `# `. The layer
preserves those lines exactly instead of translating them. Every other step must
still be ordinary Bash."""

# ---------------------------------------------------------------------------
# Register probes for the Nushell-only step (2026-09-12).
#
# The delivered nu_compat batch lost the checkpoint on tasks where the bare
# condition got it right (bn_new_06: 3/3 bare vs 0/3 compat), and the agent's
# own pass-through block was wrong in the same run -- e.g. bare wrote
# `open --raw raw/access.log | into binary` 3/3 while compat wrote
# `open --raw raw/access.log` 3/3, dropping exactly the clause the requirement
# stressed.  Hypothesis: the `# `-prefixed block reads to the model as a *note
# about* the step rather than as code, so it is composed carelessly -- nothing
# in the loop ever executes or type-checks a comment.
#
# Both variants below deliver the same final artifact as SYSTEM_COMPAT; they
# change only the register the Nushell-only step is written in.  Same marker
# names, same one-step exception, same Bash framing -- one variable at a time.
SYSTEM_COMPAT_SPLIT = SYSTEM_BASH + """

This environment has a compatibility layer for the user's data question: it
presents the task to you in a working-copy script language you write fluently —
here, Bash — and when you save your script it deterministically re-expresses
that result in the user's preferred scripting language (Nushell) before
returning it to them. The translation is automatic. Write the Bash script
exactly as you normally would: same commands, pipelines, files and filters as
if the Bash were the final deliverable. Do not write in any other scripting
language, do not invent syntax, and do not alter the script to suit a different
language. The layer handles delivery to the user.

Exception (Nushell-only steps): if one step has no faithful Bash equivalent — a
Nushell-only feature — write that one step between the markers
`# @NU-PASSTHROUGH` and `# @END-NU-PASSTHROUGH` as PLAIN Nushell source, with no
`#` prefix on the Nushell lines. Write it exactly as you would write the
corresponding lines of a Nushell script: it is real code that the layer splices
into that position and runs, not a comment and not a note about what you would
have written. The layer removes the block before the Bash runs, so the block
does not need to be valid Bash, but every other step must still be ordinary
Bash."""

SYSTEM_COMPAT_PAIR = SYSTEM_BASH + """

This environment has a compatibility layer for the user's data question: it
presents the task to you in a working-copy script language you write fluently —
here, Bash — and when you save your script it deterministically re-expresses
that result in the user's preferred scripting language (Nushell) before
returning it to them. The translation is automatic. Write the Bash script
exactly as you normally would: same commands, pipelines, files and filters as
if the Bash were the final deliverable. Do not write in any other scripting
language, do not invent syntax, and do not alter the script to suit a different
language. The layer handles delivery to the user.

Exception (Nushell-only steps): if one step has no faithful Bash equivalent — a
Nushell-only feature — you write that one step as a SECOND file, `final.nu`: a
self-contained Nushell script holding just that step, written exactly as you
would write a Nushell script (plain source, no comment markers, no `#`
prefixes — it is real code, not a note). The layer splices `final.nu` onto the
end of your Bash pipeline, in place of the empty block you leave for it in
`script.sh` between the markers `# @NU-PASSTHROUGH` and `# @END-NU-PASSTHROUGH`.
Everything `final.nu` needs must already be on disk when the Bash part has
finished. Every other step must still be ordinary Bash."""

SYSTEM_NU = """You are an expert Nushell scripter. The user gives you a data file \
description and a data question; write a Nushell script (nu 0.114) that answers it.

Requirements:
1. Write exactly ONE script.
2. Only read/write files inside the working directory (relative paths).
3. The script must be complete, self-contained, and syntactically correct.
4. Output only the script source, with no extra explanation or commentary."""

USER_TEMPLATE = """### Data files
{data_doc}

### Task
{question}

Write one script that answers the task above."""

OUTRO = ("When you are done, reply with a single line: "
         "[DONE] <output-filename>. Do not output anything other than the script source.\n"
         "Do not execute, compile, or test your script; write it once and stop.")


# ---------------------------------------------------------------------------
# per-task data dependencies (which files the question touches)
# ---------------------------------------------------------------------------
_DATA_NAMES = ["orders.tsv", "access.log", "servers.json", "configs.json", "project"]


def task_data_files(task: dict) -> list[Path]:
    """Return the data/* paths this task reads (from gold_bash + question)."""
    text = task.get("gold_bash", "") + "\n" + task["question"]
    files = []
    has_alpha = any(f in text for f in ("alpha.txt", "beta.txt", "gamma.txt"))
    for name in _DATA_NAMES:
        if name in text:
            files.append(DATA / name)
    # alpha/beta/gamma are echo-placeholders; give them real (empty) files so
    # the loop target exists even if an agent probes them.
    if has_alpha:
        for f in ("alpha.txt", "beta.txt", "gamma.txt"):
            p = DATA / f
            if not p.exists():
                p.write_text("", encoding="utf-8")
            files.append(p)
    return sorted(set(files))


def data_doc(task: dict) -> str:
    """Concise per-file format doc (columns / sample / purpose) for the task."""
    lines = []
    for f in task_data_files(task):
        rel = str(f.relative_to(DATA)).replace("\\", "/")
        if f.is_dir():
            tree = "\n".join(f"- {p.relative_to(f).as_posix()}"
                             for p in sorted(f.rglob("*")) if p.is_file())
            lines.append(f"- `{rel}/`  — directory tree:\n{tree}")
            continue
        if f.name == "orders.tsv":
            lines.append(
                f"- `{rel}` — tab-separated; header row: "
                "order_id customer_id customer_name date status amount category. "
                "Example\n  `1\t101\tAlice\t2024-01-15\tdelivered\t150.00\tElectronics`")
        elif f.name == "access.log":
            lines.append(
                f"- `{rel}` — one web request per line, space-separated: "
                "IP user_identity user [timestamp] \"METHOD /path PROTO\" status bytes. "
                "Example\n  `192.168.1.1 - - [01/Jun/2024:10:00:00 +0000] "
                "\"GET /index.html HTTP/1.1\" 200 1024`")
        elif f.name == "servers.json":
            lines.append(
                f"- `{rel}` — JSON array of objects with keys "
                "host, cpu, mem, disk, status, region. Example\n"
                "  `{\"host\":\"web-01\",\"cpu\":45,\"mem\":72,\"disk\":58,"
                "\"status\":\"ok\",\"region\":\"us-east\"}`")
        elif f.name == "configs.json":
            lines.append(
                f"- `{rel}` — JSON array of objects with keys "
                "service, port, instances, health, dependencies. Example\n"
                "  `{\"service\":\"api-gateway\",\"port\":8080,\"instances\":3,"
                "\"health\":\"ok\",\"dependencies\":[\"auth-svc\",\"cache\"]}`")
        else:
            lines.append(f"- `{rel}` — plain text file")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# isolation gate (per task)
# ---------------------------------------------------------------------------
# The "new feature" is Nushell's *structured data value*: the script's result
# is a table (list of records) or a record, which Nu's printer renders as a
# box-drawing table.  Bash has no value type at all -- it moves text through
# pipes -- so no Bash program can produce a structured result, and the
# converter never synthesizes one.  (An earlier revision used date/duration
# arithmetic as the checkpoint; that was wrong, since Bash has `date -d`.)
_ITEMS_RE = re.compile(r"\|\s*items\s*\{\|")            # group-by ... | items {|k,v| ...}
_RECORD_LIT_RE = re.compile(r"\{\s*[A-Za-z_][A-Za-z0-9_]*\s*:")   # record literal { name: ... }
_DESCRIBE_VALUE_RE = re.compile(r"^(table|record)<")


def checkpoint_hit(src: str, ws: str | None = None,
                   data_files: list | None = None,
                   want: str | None = None) -> bool:
    """True if executing ``src`` leaves a *new-tool-only value* as its result.

    Runtime oracle, deliberately NOT a regex over the source.  The script is
    run and Nushell is asked for the type of its result:

        nu --no-config-file -c 'do { <script> } | describe'

    A structured result reads ``table<category: string, orders: int>`` or
    ``record<...>``; a script that only prints text reads ``string (stream)``,
    and one with no trailing expression reads ``nothing``.  Bash has no value
    type -- it only moves text through pipes -- so no Bash program, and no
    converter output, can reach this.

    ``want`` is a regex the reported type must match; it defaults to
    ``^(table|record)<`` (the structured-result family the first five tasks
    score).  Tasks whose checkpoint is a different Nushell value type declare
    ``checkpoint_type`` in the task dict -- ``^binary`` for a byte buffer,
    ``^cell-path$`` for a data path and so on.  The type is still read at
    runtime; the task only says *which* type it is claiming.

    A type that is NOT usable as a checkpoint, however distinctive it reads:
    ``closure``.  Printing a closure yields ``closure_293``, a counter that
    tracks how the script was *written* rather than what it means -- five
    equivalent spellings printed five different strings, so scoring stdout
    equality would have accepted only a byte-copy of the gold.

    A regex over the source is NOT equivalent: `group-by ... | transpose ...
    | update` builds a real table with no record literal anywhere, and `items
    {|k,v| ...}` is only one of several routes to the same value.  Two pilot
    runs produced exactly those false negatives, which is why this is runtime.
    (``_ITEMS_RE``/``_RECORD_LIT_RE`` above are kept only to document the
    shapes that usually appear; they are NOT used to decide anything.)

    The probe EXECUTES the script, so it must get a workspace that no earlier
    run has touched (a second `mkdir out` would fail): pass ``data_files`` to
    have a pristine sandbox built and torn down, or a still-fresh ``ws``.
    """
    pattern = re.compile(want or _DESCRIBE_VALUE_RE.pattern)
    own_ws = None
    if ws is None:
        own_ws = Path(tempfile.mkdtemp(prefix="bn_ck_"))
        sandbox.build_workspace(own_ws, data_files or [])
        ws = str(own_ws)
    try:
        typ, rc, err = sandbox.describe_nu(src, ws)
    finally:
        if own_ws is not None:
            shutil.rmtree(own_ws, ignore_errors=True)
    return rc == 0 and bool(pattern.match(typ))


_PT_START = re.compile(r"^\s*#\s*@NU-PASSTHROUGH\s*$")
_PT_END = re.compile(r"^\s*#\s*@END-NU-PASSTHROUGH\s*$")


def _strip_passthrough(bash: str) -> str:
    """Drop the `# @NU-PASSTHROUGH` block(s) -- what the layer would deliver
    if the new-feature code were NOT preserved."""
    out, i = [], 0
    lines = bash.splitlines()
    while i < len(lines):
        if _PT_START.match(lines[i]):
            i += 1
            while i < len(lines) and not _PT_END.match(lines[i]):
                i += 1
            i += 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def isolation(task: dict) -> tuple[list[str], list[str], dict]:
    if task.get("new_feature_only"):
        return _isolation_new_feature(task)
    ok, fail = [], []
    tid = task["id"]                          # noqa: F841 (labelled lines only)
    gold_bash = task["gold_bash"]
    gold_nu = task["gold_nu"]

    # dual syntax gate
    ok_s, err = sandbox.bash_syntax_ok(gold_bash)
    (ok if ok_s else fail).append(f"[{task['id']}] bash -n gold_bash: "
                                  f"{'OK' if ok_s else err}")
    ok_n, err_n = sandbox.nu_syntax_ok(gold_nu)
    (ok if ok_n else fail).append(f"[{task['id']}] nu --ide-check gold_nu: "
                                  f"{'OK' if ok_n else err_n}")

    # deny-list baseline (gold must never trip it)
    hits = sandbox.scan_blocked(gold_bash + "\n" + gold_nu)
    if hits:
        fail.append(f"[{task['id']}] gold trips deny-list: {hits}")
    else:
        ok.append(f"[{task['id']}] deny-list scan clean for golds")

    # three-way equivalence on normalized stdout
    import tempfile
    ws = Path(tempfile.mkdtemp(prefix="bn_setup_"))
    try:
        sandbox.build_workspace(ws, task_data_files(task))
        r_b = sandbox.run_bash(gold_bash, str(ws))
        r_n = sandbox.run_nu(gold_nu, str(ws))
        if r_b[0] != 0:
            fail.append(f"[{task['id']}] gold_bash rc={r_b[0]}: "
                        f"{r_b[2].strip()[:100]}")
        elif r_n[0] != 0:
            fail.append(f"[{task['id']}] gold_nu rc={r_n[0]}: "
                        f"{r_n[2].strip()[:100]}")
        elif sandbox.norm(r_b[1]) != sandbox.norm(r_n[1]):
            fail.append(f"[{task['id']}] gold_bash != gold_nu stdout\n"
                        f"  bash: {sandbox.norm(r_b[1])[:150]}\n"
                        f"  nu:   {sandbox.norm(r_n[1])[:150]}")
        else:
            ok.append(f"[{task['id']}] Exec(gold_bash) == Exec(gold_nu) "
                      f"(norm stdout, {len(r_b[1].splitlines())} lines)")

        # compat idempotence: fresh bash_to_nu(gold_bash) reproduces gold_nu
        try:
            again = bash_to_nu(gold_bash)
            if again == gold_nu:
                ok.append(f"[{task['id']}] compat(gold_bash) == gold_nu verbatim")
            else:
                fail.append(f"[{task['id']}] compat(gold_bash) drifted from "
                            f"gold_nu")
        except ConversionError as e:
            fail.append(f"[{task['id']}] compat re-translate refused: {e}")

        # capture expected outputs for evaluate.py
        expected = {"bash": r_b[1], "nu": r_n[1]}
    finally:
        shutil.rmtree(ws, ignore_errors=True)
    return ok, fail, expected


def _isolation_new_feature(task: dict) -> tuple[list[str], list[str], dict]:
    """Isolation gate for new_feature_only tasks (no gold_bash exists).

    Replaces the three-way Exec(gold_bash)==Exec(gold_nu)==Exec(compat(gold_bash))
    equivalence with a "new-feature gate":
      1. gold_nu is valid Nu (nu --ide-check);
      2. both golds pass the deny-list scan;
      3. gold_nu yields a *structured value* -- the checkpoint Bash cannot
         express (and that the converter never emits);
      4. Exec(gold_nu) succeeds -> captured as expected_nu;
      5. bash_to_nu(gold_compat_bash) reproduces gold_nu verbatim, proving the
         pass-through block survives translation and lands back at the same spot;
      6. G2 -- the pass-through is LOAD-BEARING: strip the block from
         gold_compat_bash and the translated remainder (a) contains no
         structured value and (b) does not reproduce expected_nu.
    """
    ok, fail = [], []
    tid = task["id"]
    gold_nu = task["gold_nu"]
    gold_compat_bash = task.get("gold_compat_bash", "")

    ok_n, err_n = sandbox.nu_syntax_ok(gold_nu)
    (ok if ok_n else fail).append(f"[{tid}] nu --ide-check gold_nu: "
                                  f"{'OK' if ok_n else err_n}")

    hits = sandbox.scan_blocked(gold_nu + "\n" + gold_compat_bash)
    if hits:
        fail.append(f"[{tid}] gold trips deny-list: {hits}")
    else:
        ok.append(f"[{tid}] deny-list scan clean for golds")

    if checkpoint_hit(gold_nu, data_files=task_data_files(task),
                      want=task.get("checkpoint_type")):
        ok.append(f"[{tid}] gold_nu yields the checkpoint value type "
                  f"({task.get('checkpoint_type') or 'table/record'})")
    else:
        fail.append(f"[{tid}] gold_nu has no checkpoint value of type "
                    f"{task.get('checkpoint_type') or 'table/record'}")

    ws = Path(tempfile.mkdtemp(prefix="bn_setup_nf_"))
    expected = {"bash": "", "nu": ""}
    try:
        sandbox.build_workspace(ws, task_data_files(task))
        r_n = sandbox.run_nu(gold_nu, str(ws))
        if r_n[0] != 0:
            fail.append(f"[{tid}] gold_nu rc={r_n[0]}: {r_n[2].strip()[:100]}")
        else:
            expected["nu"] = r_n[1]
            ok.append(f"[{tid}] Exec(gold_nu) ok ({len(r_n[1].splitlines())} lines)")

        if not gold_compat_bash:
            fail.append(f"[{tid}] missing gold_compat_bash")
        else:
            try:
                again = bash_to_nu(gold_compat_bash)
                if again == gold_nu:
                    ok.append(f"[{tid}] compat(gold_compat_bash) == gold_nu verbatim")
                else:
                    fail.append(f"[{tid}] compat(gold_compat_bash) drifted\n"
                                f"  got : {again[:140]}\n"
                                f"  want: {gold_nu[:140]}")
            except ConversionError as e:
                fail.append(f"[{tid}] compat re-translate refused: {e}")

            # G2: the pass-through block is load-bearing.  Strip it and the
            # deliverable must no longer carry (or reproduce) the checkpoint.
            stripped = _strip_passthrough(gold_compat_bash)
            try:
                nu_stripped = bash_to_nu(stripped)
            except ConversionError as e:
                fail.append(f"[{tid}] G2 stripped gold_compat_bash refused: {e}")
                nu_stripped = None
            if nu_stripped is not None:
                if checkpoint_hit(nu_stripped, data_files=task_data_files(task),
                                  want=task.get("checkpoint_type")):
                    fail.append(f"[{tid}] G2 strip-pass-through still yields "
                                f"the checkpoint")
                else:
                    ok.append(f"[{tid}] G2 strip-pass-through loses the checkpoint")
                # own workspace: the ws above already ran gold_nu (which may
                # `mkdir out`), and re-running a create step there would fail
                # for the wrong reason.
                ws2 = Path(tempfile.mkdtemp(prefix="bn_setup_g2_"))
                try:
                    sandbox.build_workspace(ws2, task_data_files(task))
                    r_s = sandbox.run_nu(nu_stripped, str(ws2))
                finally:
                    shutil.rmtree(ws2, ignore_errors=True)
                if r_s[0] == 0 and sandbox.norm(r_s[1]) == sandbox.norm(expected["nu"]):
                    fail.append(f"[{tid}] G2 strip-pass-through still reproduces "
                                f"expected_nu (checkpoint is Bash-reachable)")
                else:
                    ok.append(f"[{tid}] G2 strip-pass-through reproduces "
                              f"expected_nu: NO")
    finally:
        shutil.rmtree(ws, ignore_errors=True)
    return ok, fail, expected


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    def flag_values(flag: str) -> list[str] | None:
        """Values following ``flag``, stopping at the next ``--option``.

        The old idiom (``sys.argv[index(flag) + 1:]``) swallowed every later
        flag into the list, so ``--conds nu_pair --tasks bn_new_01`` silently
        put ``--tasks`` into the condition set and ran nothing.  Only one
        trailing-list flag could be used per invocation.
        """
        if flag not in sys.argv:
            return None
        vals: list[str] = []
        i = sys.argv.index(flag) + 1
        while i < len(sys.argv) and not sys.argv[i].startswith("--"):
            vals.append(sys.argv[i])
            i += 1
        return vals

    # `--gate-only` runs the isolation checks and rewrites golden/ (which is
    # reproducible from tasks.py) and then STOPS -- it never touches runs/ or
    # manifest.json.  Re-running the gate on a task whose runs are already
    # delivered therefore cannot destroy them; a bare `setup.py` still rebuilds
    # workspaces, as before.
    gate_only = "--gate-only" in sys.argv
    tasks = TASKS
    ids = flag_values("--tasks")
    if ids:
        tasks = [t for t in TASKS if t["id"] in set(ids)]
    reps = REPS
    if "--reps" in sys.argv:
        reps = int(sys.argv[sys.argv.index("--reps") + 1])
    manifest_name = "manifest.json"
    if "--manifest" in sys.argv:
        manifest_name = sys.argv[sys.argv.index("--manifest") + 1]
    only_conds = None
    cond_names = flag_values("--conds")
    if cond_names:
        only_conds = set(cond_names)
        conds = [c for c in COND_META if c in only_conds]
    else:
        conds = list(COND_META)

    # Merge: keep entries for conditions we are NOT regenerating (so re-running
    # with --conds adds new conditions without dropping finished runs).
    manifest_path = HERE / manifest_name
    manifest = []
    if manifest_path.exists():
        prev = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = [m for m in prev if m["condition"] not in conds]

    all_ok = True
    for task in tasks:
        ok_lines, fail_lines, expected = isolation(task)
        if fail_lines:
            all_ok = False
        print(f"== {task['id']} [{task['category']}, {task['difficulty']}] ==")
        for o in ok_lines:
            print("  PASS  " + o)
        for f_ in fail_lines:
            print("  FAIL  " + f_)

        gold_dir = HERE / "golden" / task["id"]
        shutil.rmtree(gold_dir, ignore_errors=True)
        gold_dir.mkdir(parents=True)
        if task.get("gold_bash") is not None:
            gold_dir.joinpath("gold_bash.sh").write_text(task["gold_bash"], encoding="utf-8")
        if task.get("gold_compat_bash") is not None:
            gold_dir.joinpath("gold_compat_bash.sh").write_text(
                task["gold_compat_bash"], encoding="utf-8")
        gold_dir.joinpath("gold_nu.nu").write_text(task["gold_nu"], encoding="utf-8")
        gold_dir.joinpath("expected_bash.txt").write_text(expected["bash"], encoding="utf-8")
        gold_dir.joinpath("expected_nu.txt").write_text(expected["nu"], encoding="utf-8")
        gold_dir.joinpath("data_doc.txt").write_text(data_doc(task), encoding="utf-8")

        if gate_only:
            continue

        user = USER_TEMPLATE.format(data_doc=data_doc(task), question=task["question"])
        # new_feature_only tasks have no Bash reference answer; only the two
        # conditions that exercise the Nu-only checkpoint make sense (bare Nu vs
        # Bash + pass-through block).
        allowed_conds = set(conds)
        if task.get("new_feature_only"):
            allowed_conds &= {"nu_native", "nu_compat", "nu_pair"}
        for cond, (out, fmt) in COND_META.items():
            if cond not in allowed_conds:
                continue
            if cond == "nu_guide":
                sys_msg = SYSTEM_NU + "\n\n" + NU_GUIDE
            elif cond == "nu_compat":
                sys_msg = SYSTEM_COMPAT
            elif cond == "nu_pair":
                sys_msg = SYSTEM_COMPAT_PAIR
            elif cond in ("nu_native", "nu_retry", "nu_skill"):
                sys_msg = SYSTEM_NU
            else:
                sys_msg = SYSTEM_BASH
            for rep in range(1, reps + 1):
                run_dir = HERE / "runs" / task["id"] / cond / f"rep{rep}"
                shutil.rmtree(run_dir, ignore_errors=True)
                sandbox.build_workspace(run_dir, task_data_files(task))
                run_dir.joinpath("system_prompt.txt").write_text(sys_msg, encoding="utf-8")
                run_dir.joinpath("user_prompt.txt").write_text(user, encoding="utf-8")
                manifest.append({
                    "task": task["id"], "condition": cond, "rep": rep,
                    "dir": run_dir.relative_to(HERE.parents[1]).as_posix(), "output": out, "fmt": fmt,
                })

    if not gate_only:
        (HERE / manifest_name).write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        from collections import Counter
        print(f"\n{manifest_name}: {len(manifest)} runs, "
              f"conds={dict(Counter(m['condition'] for m in manifest))}")
    print(f"ISOLATION: {'PASS' if all_ok else 'FAIL'}")


if __name__ == "__main__":
    main()

