"""Build the 25-task SQL-vs-PRQL benchmark from Spider 1.0.

For every pick:
  1.  copy ``spider_data/database/<db>/<db>.sqlite`` -> ``databases/<db>.db``;
  2.  normalize the gold SQL (strip trailing ';', collapse whitespace);
  3.  gold_prql := deterministic SQL->PRQL conversion (the compat layer's
      own output, audited by the semantic gate below);
  4.  gate:  Exec(gold_sql) == Exec(gold_prql)  AND
             Exec(gold_sql) == Exec(compat(gold_sql)).

Writes ``benchmark/tasks.py`` only when every task passes (25/25) and a JSON
report ``benchmark/build_report.json``.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent            # benchmark/
ROOT = HERE.parent                                # sql_prql_3cond/
SPIDER = ROOT / "spider_raw" / "spider_data" / "database"

sys.path.insert(0, str(ROOT))
import prqlc  # noqa: E402
from compat.converter import convert_sql_to_prql, convert_sql_to_sql  # noqa: E402

# (db, category, difficulty, question, gold_sql)
PICKS = [
    # --- SELECT / WHERE (4) ---
    ("dog_kennels", "SELECT/WHERE", "easy",
     "List the emails of the professionals who live in the state of Hawaii or the state of Wisconsin.",
     "SELECT email_address FROM Professionals WHERE state = 'Hawaii' OR state = 'Wisconsin'"),
    ("student_transcripts_tracking", "SELECT/WHERE", "easy",
     "What is the mobile phone number of the student named Timmothy Ward?",
     "SELECT cell_mobile_number FROM Students WHERE first_name = 'Timmothy' AND last_name = 'Ward'"),
    ("concert_singer", "SELECT/WHERE", "easy",
     "What are all distinct countries where singers above age 20 are from?",
     "SELECT DISTINCT country FROM singer WHERE age > 20"),
    ("concert_singer", "SELECT/WHERE", "easy",
     "Show the location and name for all stadiums with a capacity between 5000 and 10000.",
     "SELECT LOCATION, name FROM stadium WHERE capacity BETWEEN 5000 AND 10000"),
    # --- JOIN (5) ---
    ("battle_death", "JOIN", "easy",
     "What are the different ids and names of the battles that lost any 'Brig' type ships?",
     "SELECT DISTINCT T1.id, T1.name FROM battle AS T1 JOIN ship AS T2 ON T1.id = T2.lost_in_battle WHERE T2.ship_type = 'Brig'"),
    ("poker_player", "JOIN", "easy",
     "What are the names of the poker players?",
     "SELECT T1.Name FROM people AS T1 JOIN poker_player AS T2 ON T1.People_ID = T2.People_ID"),
    ("poker_player", "JOIN", "medium",
     "What are the names of the poker players whose earnings are higher than 300000?",
     "SELECT T1.Name FROM people AS T1 JOIN poker_player AS T2 ON T1.People_ID = T2.People_ID WHERE T2.Earnings > 300000"),
    ("dog_kennels", "JOIN", "medium",
     "Which dogs are owned by someone who lives in Virginia? List the owner's first name and the dog's name.",
     "SELECT T1.first_name, T2.name FROM Owners AS T1 JOIN Dogs AS T2 ON T1.owner_id = T2.owner_id WHERE T1.state = 'Virginia'"),
    ("dog_kennels", "JOIN", "medium",
     "List the first name of all the professionals along with the description of the treatment they have done.",
     "SELECT DISTINCT T1.first_name, T3.treatment_type_description FROM professionals AS T1 JOIN Treatments AS T2 ON T1.professional_id = T2.professional_id JOIN Treatment_types AS T3 ON T2.treatment_type_code = T3.treatment_type_code"),
    # --- Aggregation (5) ---
    ("concert_singer", "Aggregation", "easy",
     "What is the average, minimum, and maximum age of all singers from France?",
     "SELECT avg(age), min(age), max(age) FROM singer WHERE country = 'France'"),
    ("car_1", "Aggregation", "easy",
     "What is the average miles per gallon (mpg) of the cars with 4 cylinders?",
     "SELECT avg(mpg) FROM CARS_DATA WHERE Cylinders = 4"),
    ("dog_kennels", "Aggregation", "easy",
     "How many dogs went through any treatments?",
     "SELECT count(DISTINCT dog_id) FROM Treatments"),
    ("car_1", "Aggregation", "medium",
     "How many car makers are there in each continent? List the continent name and the count.",
     "SELECT T1.Continent, count(*) FROM CONTINENTS AS T1 JOIN COUNTRIES AS T2 ON T1.ContId = T2.continent JOIN car_makers AS T3 ON T2.CountryId = T3.Country GROUP BY T1.Continent"),
    ("poker_player", "Aggregation", "medium",
     "What are the different nationalities of people and the corresponding number of people from each nationality?",
     "SELECT Nationality, COUNT(*) FROM people GROUP BY Nationality"),
    # --- GROUP BY / HAVING (3) ---
    ("flight_2", "GROUP BY/HAVING", "medium",
     "Find all airlines that have at least 10 flights.",
     "SELECT T1.Airline FROM AIRLINES AS T1 JOIN FLIGHTS AS T2 ON T1.uid = T2.Airline GROUP BY T1.Airline HAVING count(*) > 10"),
    ("poker_player", "GROUP BY/HAVING", "medium",
     "What are the nationalities that are shared by at least two people?",
     "SELECT Nationality FROM people GROUP BY Nationality HAVING COUNT(*) >= 2"),
    ("car_1", "GROUP BY/HAVING", "hard",
     "How many countries have more than 2 car makers?",
     "select count(*) from countries as t1 join car_makers as t2 on t1.countryid = t2.country group by t1.countryid having count(*) > 2"),
    # --- ORDER BY / LIMIT (3) ---
    ("poker_player", "ORDER BY/LIMIT", "easy",
     "List the earnings of the poker players in descending order.",
     "SELECT Earnings FROM poker_player ORDER BY Earnings DESC"),
    ("student_transcripts_tracking", "ORDER BY/LIMIT", "easy",
     "What is the last transcript release date?",
     "SELECT transcript_date FROM Transcripts ORDER BY transcript_date DESC LIMIT 1"),
    ("battle_death", "ORDER BY/LIMIT", "easy",
     "List the name and tonnage of the ships, ordered by name in descending alphabetical order.",
     "SELECT name, tonnage FROM ship ORDER BY name DESC"),
    # --- Nested / compositional (3): multi-stage, no subqueries ---
    ("dog_kennels", "Nested/compositional", "hard",
     "What is the name of the breed with the most dogs?",
     "SELECT T1.breed_name FROM Breeds AS T1 JOIN Dogs AS T2 ON T1.breed_code = T2.breed_code GROUP BY T1.breed_name ORDER BY count(*) DESC LIMIT 1"),
    ("flight_2", "Nested/compositional", "hard",
     "Which city has the most number of arriving flights?",
     "SELECT T1.City FROM AIRPORTS AS T1 JOIN FLIGHTS AS T2 ON T1.AirportCode = T2.DestAirport GROUP BY T1.City ORDER BY count(*) DESC LIMIT 1"),
    ("concert_singer", "Nested/compositional", "medium",
     "Which year has the most number of concerts?",
     "SELECT YEAR FROM concert GROUP BY YEAR ORDER BY count(*) DESC LIMIT 1"),
    # --- Expressions / derived columns (2) ---
    ("small_bank_1", "Expressions/derived", "hard",
     "Find the name and total checking and savings balance of the accounts whose savings balance is less than the checking balance.",
     "SELECT T1.name, T3.balance + T2.balance FROM accounts AS T1 JOIN checking AS T2 ON T1.custid = T2.custid JOIN savings AS T3 ON T1.custid = T3.custid WHERE T3.balance < T2.balance"),
    ("hr_1", "Expressions/derived", "medium",
     "Display the job title and the difference between the minimum and maximum salary for jobs whose maximum salary is between 12000 and 18000.",
     "SELECT job_title, max_salary - min_salary FROM jobs WHERE max_salary BETWEEN 12000 AND 18000"),
]


def _norm(sql: str) -> str:
    sql = sql.strip()
    while sql.endswith(";"):
        sql = sql[:-1].strip()
    return " ".join(sql.split())


def _execute(conn, sql):
    try:
        return [tuple(r) for r in conn.execute(sql).fetchall()]
    except Exception as e:
        return f"EXEC_ERR: {type(e).__name__}: {e}"


def _mkey(rows):
    if isinstance(rows, str):
        return rows
    return sorted(tuple(
        float(x) if isinstance(x, float) else (int(x) if isinstance(x, bool) else x)
        for x in r) for r in rows)


def same(a, b):
    if isinstance(a, str) or isinstance(b, str):
        return (a, b)
    if isinstance(a, tuple) or isinstance(b, tuple):
        return (a, b)
    if len(a) != len(b):
        return f"COLCOUNT {len(a)} != {len(b)}"
    if _mkey(a) != _mkey(b):
        return f"VALUES differ: gold[:3]={_mkey(a)[:3]} other[:3]={_mkey(b)[:3]}"
    return None


def main() -> int:
    dbids = sorted({p[0] for p in PICKS})
    (HERE / "databases").mkdir(exist_ok=True)
    for db in dbids:
        src = SPIDER / db / f"{db}.sqlite"
        if not src.exists():
            print(f"MISSING sqlite for {db}")
            return 2
        shutil.copyfile(src, HERE / "databases" / f"{db}.db")

    conns = {db: sqlite3.connect(str(HERE / "databases" / f"{db}.db"))
             for db in dbids}
    report = []
    all_pass = True
    try:
        for idx, (db, cat, diff, q, raw_sql) in enumerate(PICKS, start=1):
            sql = _norm(raw_sql)
            conn = conns[db]
            gold = _execute(conn, sql)
            tid = f"sq_sp_{idx:02d}"
            issues = []

            # gold_prql from the deterministic converter
            try:
                prql = convert_sql_to_prql(sql)
                native_sql = prqlc.compile(prql)
                native = _execute(conn, native_sql)
            except Exception as e:
                issues.append(f"gold_prql: {type(e).__name__}: {e}")
                prql, native_sql, native = "", None, None

            compat_sql = None
            if not issues:
                try:
                    compat_sql = convert_sql_to_sql(sql)
                    compat = _execute(conn, compat_sql)
                except Exception as e:
                    issues.append(f"compat: {type(e).__name__}: {e}")
                    compat = None

            notes = []
            if isinstance(gold, str):
                notes.append("gold SQL does not run")
            if not issues and isinstance(native, str):
                notes.append(f"native PRQL failed: {native}")
            if not issues and not isinstance(native, str):
                d = same(gold, native)
                if d:
                    notes.append(f"gold != native ({d})")
            if not issues and not isinstance(compat, str):
                d = same(gold, compat)
                if d:
                    notes.append(f"gold != compat ({d})")
            if not issues and isinstance(compat, str):
                notes.append(f"compat SQL failed: {compat}")

            ok = not notes
            all_pass = all_pass and ok
            status = "PASS" if ok else "FAIL"
            print(f"  [{status}] {tid} ({cat}, {diff})")
            for n in notes:
                print(f"          {n}")
            report.append({
                "id": tid, "db": db, "category": cat, "difficulty": diff,
                "question": q, "gold_sql": sql, "gold_prql": prql,
                "ok": ok, "notes": notes,
            })
    finally:
        for c in conns.values():
            c.close()

    n_ok = sum(1 for r in report if r["ok"])
    summary = {
        "n_tasks": len(PICKS),
        "compat_coverage": n_ok,
        "semantic_preservation": n_ok,
        "note": ("For tasks with no notes, Exec(gold)==Exec(gold_prql) and "
                 "Exec(gold)==Exec(compat(gold)) both hold.  coverage counts "
                 "tasks where the converter produced a runnable, equal query."),
        "databases": {d: f"{d}.db" for d in dbids},
    }
    print("=" * 60)
    print(f"Compatibility coverage: {n_ok}/{len(PICKS)}")
    print(f"Semantic preservation:  {n_ok}/{len(PICKS)}")
    print(f"Build: {'PASS' if all_pass else 'FAIL'}")

    out = {
        "summary": {**summary, "gate_passed": all_pass},
        "tasks": report,
    }
    (HERE / "build_report.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    if not all_pass:
        return 1

    (HERE / "tasks.py").write_text(
        _render_tasks(report, dbids), encoding="utf-8")
    return 0


def _render_tasks(report: list[dict], dbids: list[str]) -> str:
    cat_lines = "\n".join(f'    "{r["category"]}",' for r in report)
    db_map = "    " + ",\n    ".join(
        f'"{d}": "{d}.db"' for d in dbids) + ","
    task_block = []
    for r in report:
        gold = json.dumps(r["gold_sql"])
        prql = json.dumps(r["gold_prql"])
        task_block.append(
            "    {\n"
            f'        "id": "{r["id"]}",\n'
            f'        "db": "{r["db"]}",\n'
            f'        "category": "{r["category"]}",\n'
            f'        "difficulty": "{r["difficulty"]}",\n'
            f'        "question": "{r["question"]}",\n'
            f'        "gold_sql": (\n'
            f"            {gold}\n"
            f"        ),\n"
            f'        "gold_prql": (\n'
            f"            {prql}\n"
            f"        ),\n"
            "    },")
    return (f'"""Benchmark tasks: SQL (old tool) vs PRQL (new tool) vs '
            f'SQL-through-compat.\n\n'
            f'25 tasks selected from Spider 1.0 (dev + small_bank_1/hr_1 '
            f'from train for\nthe Expressions/derived category).  Every task '
            f'passed the deterministic semantic\ngate before any LLM: '
            f'Exec(gold_sql) == Exec(gold_prql) and\n'
            f'Exec(gold_sql) == Exec(compat(gold_sql)).  Nested/compositional '
            f'uses\nmulti-stage queries because PRQL 0.13 (and therefore the '
            f'compat layer)\ncannot express subqueries.\n"""\n'
            f"from __future__ import annotations\n\n"
            f"CATEGORIES = [\n{cat_lines}\n]\n"
            f"DIFFICULTIES = [\"easy\", \"medium\", \"hard\"]\n\n"
            f'# db id -> file name (relative to benchmark/databases/)\n'
            f"DATABASES = {{\n{db_map}\n}}\n\n"
            f"TASKS = [\n" + "\n".join(task_block) + "\n]\n\n"
            f"TASK_BY_ID = {{t['id']: t for t in TASKS}}\n")


if __name__ == "__main__":
    sys.exit(main())