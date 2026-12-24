from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PAIR = ROOT / "evaluation" / "experiments" / "sql_prql_3cond"
TASK_ID = "sq_sp_01"


def main() -> int:
    subprocess.run(
        [sys.executable, str(PAIR / "setup.py"), "--tasks", TASK_ID],
        cwd=ROOT,
        check=True,
    )

    sys.path.insert(0, str(PAIR))
    from benchmark.tasks import TASKS

    task = next(task for task in TASKS if task["id"] == TASK_ID)
    manifest_path = PAIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = [entry for entry in manifest if entry["task"] == TASK_ID]
    for entry in entries:
        run_dir = ROOT / "evaluation" / entry["dir"]
        if not (run_dir / "system_prompt.txt").is_file():
            raise FileNotFoundError(run_dir / "system_prompt.txt")
        if not (run_dir / "user_prompt.txt").is_file():
            raise FileNotFoundError(run_dir / "user_prompt.txt")
        output = "query.sql" if entry["fmt"] == "sql_compat" or entry["fmt"] == "sql" else "query.prql"
        answer = task["gold_sql"] if output.endswith(".sql") else task["gold_prql"]
        (run_dir / output).write_text(answer, encoding="utf-8")

    subprocess.run(
        [
            sys.executable,
            str(PAIR / "evaluate.py"),
            "--manifest",
            manifest_path.name,
            "--no-costs",
            "--out",
            "smoke-results.json",
        ],
        cwd=ROOT,
        check=True,
    )
    results = json.loads((PAIR / "smoke-results.json").read_text(encoding="utf-8"))
    checked = [row for row in results if row["task"] == TASK_ID]
    if len(entries) != 18 or len(checked) != 18:
        raise RuntimeError(f"Expected 18 smoke runs, found {len(entries)} manifest and {len(checked)} result rows.")
    if not all(row.get("output_found") and row.get("ea") for row in checked):
        raise RuntimeError("At least one oracle-backed smoke output failed evaluation.")
    print(f"SQL/PRQL evaluator smoke check passed: {len(checked)}/{len(checked)} outputs matched the oracle.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
