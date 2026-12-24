from __future__ import annotations

import subprocess
import sys
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run(relative: str, *args: str) -> str:
    completed = subprocess.run(
        [sys.executable, str(ROOT / relative), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.returncode:
        raise SystemExit(
            f"{relative} failed with exit code {completed.returncode}:\n"
            f"{completed.stderr or completed.stdout}"
        )
    return completed.stdout


def main() -> int:
    typst = run("evaluation/experiments/texfix_5cond/cov_tasks.py")
    sv = run("evaluation/experiments/eda_4cond/cov_sv_tasks.py")
    nu = run("evaluation/experiments/bash_nu_3cond/_completion_suite.py", "plan")
    checks = {
        "LaTeX/Typst TN tasks": "18 tasks" in typst and typst.count("cov_p") == 18,
        "Verilog/SystemVerilog TN tasks": "17 tasks" in sv and sv.count("cov_") == 17,
        "Bash/Nushell source pairs": nu.count("=====") == 9,
        "Bash/Nushell edit variants": (
            nu.count("r-change applies") == 9 and nu.count("e-change applies") == 9
        ),
    }
    for tag in ("ds", "qwen", "glm"):
        data = json.loads(
            (ROOT / "replication_data" / "tn_requiring" / f"tn_runs_{tag}.json")
            .read_text(encoding="utf-8")
        )
        pair_counts = {
            pair: sum(1 for row in data["rows"] if row["pair"] == pair)
            for pair in ("latex_typst", "verilog_sv", "bash_nu")
        }
        checks[f"{tag} TN observations"] = pair_counts == {
            "latex_typst": 270,
            "verilog_sv": 255,
            "bash_nu": 270,
        }
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(checks.values()):
        return 1
    print("Paper task-set integrity check passed (18 Typst, 17 SV, 18 Nushell).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
