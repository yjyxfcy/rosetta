"""Scaffold the sql_prql_3cond workspace + verify isolation before any agent.

Four conditions (one-shot: the agent writes one query, no compile/test/retry):
  * A  sql_native   -- agent writes SQL directly (the old / known tool).
  * B  prql_native  -- agent writes PRQL directly (the new tool, no docs).
  * D  prql_guide   -- agent writes PRQL directly, WITH a PRQL reference guide.
  * C  prql_compat  -- agent writes SQL (as in A); the deterministic compat
                       layer (SQL->PRQL->SQL) delivers the PRQL to the user.

Fairness (mirrors texfix_5cond / eda_4cond):
  * the four conditions share ONE user template (schema + task question),
    byte-identical; the language and tooling live in system_prompt.txt and the
    output file extension (query.sql vs query.prql).
  * A vs C differ ONLY in C's system compat environment paragraph.
  * B vs D differ ONLY in D's system guide paragraph.

Isolation (runs before any agent):
  * every task's gold_sql executes on its database;
  * gold_prql compiles and equals gold_sql (value multiset + column count);
  * convert_sql_to_sql(gold_sql) executes and equals gold_sql (the compat
    layer's own output, audited — same gate as validation/validate_semantics.py);
  * the generated schema doc covers every table + column the gold SQL touches
    (an unsolvable task would be an invalid benchmark, so it must be caught
    here).

Usage:
  uv run python experiments/sql_prql_3cond/setup.py [--tasks sq_sp_01 sq_sp_02]
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from pathlib import Path

import sqlglot
from sqlglot import exp

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import prqlc  # noqa: E402
from benchmark.tasks import TASKS, DATABASES  # noqa: E402
import benchmark.build_tasks as bt  # noqa: E402  (reuse _execute/_mkey/same)

REPS = 3

# condition -> (output file the agent writes, judge format)
#   sql_compat judges by convert_sql_to_sql(agent SQL) -> execute.
#   prql_retry / prql_skill layer ONE intervention on prql_native (B): the
#   compile-loop (agent runs prql_check.py, fixes, up to 3 rounds) and the
#   self-select SKILL.md. Their system/user prompts are byte-identical to B;
#   the difference lives only in the dispatch condition-instruction block.
COND_META = {
    "sql_native":  ("query.sql",  "sql"),
    "prql_native": ("query.prql", "prql"),
    "prql_guide":  ("query.prql", "prql"),
    "prql_retry":  ("query.prql", "prql"),
    "prql_skill":  ("query.prql", "prql"),
    "prql_compat": ("query.sql",  "sql_compat"),
}

# Path to the self-select reference skill (F condition). Grounded in the PRQL
# 0.13 idioms the benchmark needs; deliberately generic (never names the
# benchmark tables or tasks) so it teaches the language, not the answers.
SKILL_MD = HERE / "skill" / "prql" / "SKILL.md"

SYSTEM_SQL = """You are an expert SQL query author. The user gives you a database schema and a \
data question. Write a single SQL query (SQLite dialect) that answers it.

Requirements:
1. Write exactly ONE query for the given database.
2. Use the exact table and column names from the schema.
3. The query must be complete, self-contained, and syntactically correct.
4. Output only the query source, with no extra explanation or commentary."""

SYSTEM_PRQL = """You are an expert PRQL query author. The user gives you a database schema and a \
data question. Write a single PRQL query (version 0.13) that answers it.

Requirements:
1. Write exactly ONE query for the given database.
2. Use the exact table and column names from the schema.
3. The query must be complete, self-contained, and syntactically correct PRQL.
4. Output only the query source, with no extra explanation or commentary."""

# Tool-neutral reference guide for the prql_guide (D) condition. Covers the
# PRQL 0.13 syntax the benchmark needs; deliberately generic (never names the
# benchmark tables or tasks) so it teaches the language, not the answers.
PRQL_GUIDE = """### PRQL 0.13 quick reference
PRQL is a pipeline language: every query starts from one table and refines it
step by step. The general shape is

    from <table>
    join <table2> (<left_col> == <right_col>)        # optional, inner join
    filter <condition>                               # optional, WHERE
    group {<key cols>} (aggregate {<aggs>})          # optional, GROUP BY / aggregates
    select {<output cols>}                           # required projection
    sort {<col>}                                     # optional; -col = descending
    take <n>                                         # optional, LIMIT n

The language is column-oriented: you refer to columns of the *current* table
bare (`email_address`), and to columns of a joined table as
`<table>.<column>` (e.g. `Dogs.owner_id`).

Common operators:
- comparison  `==`, `!=`, `>`, `<`, `>=`, `<=`
- logic       `&&` (AND), `||` (OR),              # note: NOT `and`/`or`
- arithmetic  `+`, `-`, `*`, `/`
- string literal: single quotes, e.g. 'Hawaii'
- IS NULL => `col == null`

Aggregates (used inside `aggregate {...}`; a whole query may also be
`aggregate {...}` for global aggregation):
- `count this`        — COUNT(*)
- `count <col>`        — COUNT(col)
- `count_distinct <col>` — COUNT(DISTINCT col)
- `sum <col>`, `average <col>`, `min <col>`, `max <col>`

Grouping + HAVING:
    group {col1, col2} (aggregate {count = count this, total = sum(price)})
then `filter` AFTER the group acts as HAVING (reference the aggregate's alias).

Projection / derived columns:
- bare columns:      `select {name, age}`
- aliased output:    `select {full = , ...}`        # actually: alias = expression
- computed column:   `select {name, total = (price * qty)}`

DISTINCT can be expressed as `group {cols} (aggregate {})`.

Sort & limit:
    sort {-salary}      # descending by salary
    take 1              # keep one row (LIMIT 1)
    take 1..5           # rows 1..5 (LIMIT 4 OFFSET 0)

Write the whole query as a single pipeline (one line per transform)."""

# Compat simulated-environment paragraph (tool-neutral, never names the
# user's target query language). It is the ONLY system-side difference between
# sql_native (A) and prql_compat (C); their user prompts are byte-identical.
# The working-copy language must be pinned to "standard SQL" and writing any
# other language must be forbidden: a prior wording ("a working-copy query
# language you can write fluently", no anchor) leaked through and 7/15 smoke
# agents wrote PRQL into query.sql — the frame confound the texfix migration
# removed. The paragraph must not change how the agent writes the SQL, only
# reassure it that delivery is handled.
SYSTEM_COMPAT = SYSTEM_SQL + """

This environment has a compatibility layer for database queries: it presents
the user's data question to you in a working-copy query language you write
fluently — here, standard SQL (SQLite dialect) — and when you save your query
it re-expresses that result in the user's preferred query language before
returning it to them. The translation is automatic. Write the query in
standard SQL exactly as you normally would: same tables, columns, joins,
grouping and filters as if the SQL were the final deliverable. Do not write in
any other query language, do not invent syntax, and do not alter the query to
suit a different language. The layer handles delivery to the user."""

USER_TEMPLATE = """### Database schema
{schema}

### Task
{question}

Write the single query that answers the task above."""

OUTRO = ("When you are done, reply with a single line: "
         "[DONE] <output-filename>. Do not output anything other than the query source.\n"
         "Do not execute, compile, or test the query; write it once and stop.")


def gen_schema_doc(db: str) -> str:
    """Neutral schema markdown for a database (exact table/column names)."""
    conn = sqlite3.connect(str(HERE / "benchmark" / "databases" / DATABASES[db]))
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        lines = []
        for t in tables:
            lines.append(f"Table: {t}")
            for _, cname, ctype, *_ in conn.execute(f"PRAGMA table_info({t})"):
                lines.append(f"  - {cname}: {ctype}")
        return "\n".join(lines)
    finally:
        conn.close()


def _schema_coverage(schema: str, gold_sql: str) -> list[str]:
    """Return missing table/column names needed by gold_sql but absent from the
    schema doc (an agent must be *able* to write a correct query).  sqlite
    matches identifiers case-insensitively, so coverage is case-insensitive.
    """
    tables = set()
    cols = set()
    for line in schema.splitlines():
        if line.startswith("Table: "):
            tables.add(line[7:].strip().casefold())
        elif line.startswith("  - "):
            name = line[4:].split(":", 1)[0].strip().casefold()
            cols.add(name)
    missing = []
    try:
        sel = sqlglot.parse_one(gold_sql, read="sqlite")
    except Exception as e:
        return [f"parse gold_sql failed: {e}"]
    for node in sel.walk():
        if isinstance(node, exp.Table):
            if node.name.casefold() not in tables:
                missing.append(f"table {node.name}")
        elif isinstance(node, exp.Column):
            col = node.name
            if col.casefold() not in cols:
                missing.append(f"column {node.table or ''}.{col}")
    return sorted(set(missing))


def isolation(task: dict, gold_dir: Path) -> tuple[list[str], list[str]]:
    ok, fail = [], []
    tid = task["id"]
    conn = sqlite3.connect(str(HERE / "benchmark" / "databases" / DATABASES[task["db"]]))
    try:
        gold = bt._execute(conn, task["gold_sql"])
        if isinstance(gold, str):
            fail.append(f"[{tid}] (a) gold_sql does not run: {gold[:120]}")
        else:
            ok.append(f"[{tid}] (a) gold_sql runs ({len(gold)} rows)")

        native_sql = prqlc.compile(task["gold_prql"])
        native = bt._execute(conn, native_sql)
        if isinstance(native, str) or bt.same(gold, native):
            fail.append(f"[{tid}] (b) gold_prql != gold_sql: {native if isinstance(native, str) else bt.same(gold, native)}")
        else:
            ok.append(f"[{tid}] (b) gold_prql == gold_sql (value multiset + colcount)")

        from compat.converter import convert_sql_to_sql
        compat_sql = convert_sql_to_sql(task["gold_sql"])
        compat = bt._execute(conn, compat_sql)
        if isinstance(compat, str) or bt.same(gold, compat):
            fail.append(f"[{tid}] (c) compat(gold_sql) != gold_sql: {compat if isinstance(compat, str) else bt.same(gold, compat)}")
        else:
            ok.append(f"[{tid}] (c) compat(gold_sql) == gold_sql")
    finally:
        conn.close()

    schema = gen_schema_doc(task["db"])
    miss = _schema_coverage(schema, task["gold_sql"])
    if miss:
        fail.append(f"[{tid}] (d) schema doc missing {miss}")
    else:
        ok.append(f"[{tid}] (d) schema doc covers all touched tables/columns")

    gold_dir.joinpath("schema.md").write_text(schema, encoding="utf-8")
    return ok, fail


def main():
    tasks = TASKS
    if "--tasks" in sys.argv:
        ids = set(sys.argv[sys.argv.index("--tasks") + 1:])
        tasks = [t for t in TASKS if t["id"] in ids]

    only_conds = None
    if "--conds" in sys.argv:
        only_conds = set(sys.argv[sys.argv.index("--conds") + 1:])
        conds = [c for c in COND_META if c in only_conds]
    else:
        conds = list(COND_META)

    # Preserve runs from previous setup() calls for conditions not being
    # regenerated (e.g. re-run with --conds prql_retry prql_skill must not
    # wipe the finished 300 runs of sql_native/prql_native/prql_guide/prql_compat).
    manifest_path = HERE / "manifest.json"
    manifest = []
    if manifest_path.exists():
        prev = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = [m for m in prev if m["condition"] not in conds]

    all_ok = True
    for task in tasks:
        tid = task["id"]
        gold_dir = HERE / "golden" / tid
        shutil.rmtree(gold_dir, ignore_errors=True)
        gold_dir.mkdir(parents=True)
        ok_lines, fail_lines = isolation(task, gold_dir)
        if fail_lines:
            all_ok = False
        print(f"== {tid} [{DATABASES[task['db']]}] ==")
        for o in ok_lines:
            print("  PASS  " + o)
        for f in fail_lines:
            print("  FAIL  " + f)

        schema = gen_schema_doc(task["db"])
        user = USER_TEMPLATE.format(schema=schema, question=task["question"])
        for cond, (out, fmt) in COND_META.items():
            if cond not in conds:
                continue
            if cond == "prql_guide":
                sys_msg = SYSTEM_PRQL + "\n\n" + PRQL_GUIDE
            elif cond == "prql_compat":
                sys_msg = SYSTEM_COMPAT
            elif cond in ("prql_native", "prql_retry", "prql_skill"):
                sys_msg = SYSTEM_PRQL
            else:
                sys_msg = SYSTEM_SQL
            for rep in range(1, REPS + 1):
                run_dir = HERE / "runs" / tid / cond / f"rep{rep}"
                shutil.rmtree(run_dir, ignore_errors=True)
                run_dir.mkdir(parents=True)
                run_dir.joinpath("system_prompt.txt").write_text(sys_msg, encoding="utf-8")
                run_dir.joinpath("user_prompt.txt").write_text(user, encoding="utf-8")
                manifest.append({
                    "task": tid, "condition": cond, "rep": rep,
                    "dir": run_dir.relative_to(ROOT).as_posix(),
                    "prompt_file": (run_dir / "user_prompt.txt").relative_to(ROOT).as_posix(),
                    "output": out, "fmt": fmt,
                })

    (HERE / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    from collections import Counter
    print(f"\nmanifest.json: {len(manifest)} runs, "
          f"conds={dict(Counter(m['condition'] for m in manifest))}")
    print(f"ISOLATION: {'PASS' if all_ok else 'FAIL'}")


if __name__ == "__main__":
    main()
