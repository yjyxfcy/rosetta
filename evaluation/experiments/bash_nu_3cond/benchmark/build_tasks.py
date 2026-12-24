"""Build the 25-task Bash-vs-Nushell benchmark and run the isolation gate.

Every task is defined as a *question* + a *gold Bash script* whose output is
deterministic on the benchmark data.  The compat layer then translates the gold
Bash to Nu; the gate checks ``Exec(gold_bash) == Exec(compat(gold_bash))``
after normalization (decimal-to-4dp, whitespace collapse, line sort).  Tasks
are written to ``tasks.py`` only when all 25 pass — the same objective gate the
setup.py/per-task workspace model re-verifies before any LLM runs.

The controlled subset is the *enabled* intersection of the audit's verified
shapes (see DESIGN.md §13) plus the newly probed statement forms (file ops,
variables, if/for).  Anything else in an agent script is a ``ConversionError``
— an honest refusal, never a silent mistranslation.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent                 # benchmark/
DATA = HERE / "data"
ROOT = HERE.parent                                     # bash_nu_3cond/
sys.path.insert(0, str(ROOT))

from compat import bash_to_nu, ConversionError          # noqa: E402


NU = shutil.which("nu") or "nu"

# (category, difficulty, question, gold_bash)
# golds reference workspace-relative data files (copied from data/ by the gate
# and later by setup.py into per-task workspaces).
GOLDS = [
    # ---------------- file_ops (4) ----------------
    ("file_ops", "easy",
     "Create a directory 'out', copy orders.tsv into it as out/orders.txt, "
     "then print how many lines the copy has.",
     "mkdir out\ncp orders.tsv out/orders.txt\ncat out/orders.txt | wc -l"),
    ("file_ops", "medium",
     "List the two smallest files under the project directory, printing each "
     "file's size in bytes followed by its path, smallest first.",
     "find project -type f -printf \"%s %p\\n\" | sort -k1,1n | head -2"),
    ("file_ops", "medium",
     "Create a directory 'logs', copy project/logs/error.log into it as "
     "logs/copy.log, rename that copy to logs/renamed.log, then print all file "
     "paths under logs.",
     "mkdir logs\ncp project/logs/error.log logs/copy.log\n"
     "mv logs/copy.log logs/renamed.log\nfind logs -type f"),
    ("file_ops", "medium",
     "Copy project/src/__version__.py to a backup file v.bak, create a temp "
     "file tmp.txt, delete tmp.txt, then print the backup's contents.",
     "cp project/src/__version__.py v.bak\ntouch tmp.txt\nrm tmp.txt\ncat v.bak"),
    # ---------------- text_filter (3) ----------------
    ("text_filter", "easy",
     "Count how many log lines in access.log contain the word GET.",
     "grep \"GET\" access.log | wc -l"),
    ("text_filter", "easy",
     "Print the first 10 lines of access.log with every letter uppercased.",
     "cat access.log | head -10 | tr 'a-z' 'A-Z'"),
    ("text_filter", "easy",
     "Print the first 5 distinct client IP addresses from access.log, "
     "in alphabetical order.",
     "cat access.log | cut -d' ' -f1 | sort -u | head -5"),
    # ---------------- sort_uniq (3) ----------------
    ("sort_uniq", "easy",
     "Print the first 3 lines of access.log after sorting it "
     "alphabetically.",
     "sort access.log | head -3"),
    ("sort_uniq", "medium",
     "Show the number of requests per HTTP status code from access.log, "
     "one 'code count' per line, ordered by status code ascending.",
     "awk '{print $9}' access.log | sort -n | uniq -c | sort -k2,2n "
     "| awk '{print $2, $1}'"),
    ("sort_uniq", "easy",
     "List all file paths under project sorted in reverse alphabetical order, "
     "but keep only the first 2.",
     "find project -type f | sort -r | head -2"),
    # ---------------- field_select (3) ----------------
    ("field_select", "medium",
     "Print the 5 first unique 'method url' pairs from access.log "
     "in alphabetical order.",
     "awk '{print $6, $7}' access.log | sort -u | head -5"),
    ("field_select", "medium",
     "List every client IP that had at least one 5xx response, printing "
     "'ip status' for each such request, deduplicated.",
     "awk '$9 >= 500 {print $1, $9}' access.log | sort -u"),
    ("field_select", "medium",
     "Show the URLs requested at least 3 times from access.log, printing "
     "'url count' per line, most-frequent first.",
     "awk '{print $7}' access.log | sort | uniq -c | sort -rn "
     "| awk '$1 >= 3 {print $2, $1}'"),
    # ---------------- aggregate (4) ----------------
    ("aggregate", "easy",
     "Compute the total dollar amount of all orders in orders.tsv "
     "(ignore the header row).",
     "tail -n +2 orders.tsv | awk '{s+=$6} END {print s}'"),
    ("aggregate", "medium",
     "Compute the average order amount for the Electronics category in "
     "orders.tsv, as an integer (ignore the header row).",
     "tail -n +2 orders.tsv | awk '$7==\"Electronics\" {s+=$6; n++} "
     "END {printf \"%.0f\\n\", s/n}'"),
    ("aggregate", "easy",
     "Count the orders in orders.tsv per status, printing 'count status' "
     "per status, most frequent first (ignore the header row).",
     "tail -n +2 orders.tsv | awk '{c[$5]++} END {for (s in c) "
     "print c[s], s}' | sort -k1,1nr"),
    ("aggregate", "medium",
     "Compute total revenue per category in orders.tsv, printing "
     "'amount category' per category, highest amount first (ignore the "
     "header row).",
     "tail -n +2 orders.tsv | awk '{r[$7]+=$6} END {for (c in r) "
     "print r[c], c}' | sort -k1,1nr"),
    # ---------------- structured (4) ----------------
    ("structured", "easy",
     "From servers.json, list the host and cpu load of every server whose "
     "status is ok, as 'host cpu' pairs, first 5 only.",
     "jq -r '.[] | select(.status == \"ok\") | \"\\(.host) \\(.cpu)\"' "
     "servers.json | head -5"),
    ("structured", "easy",
     "From servers.json, list every host whose memory usage is above 85%.",
     "jq -r '.[] | select(.mem > 85) | \"\\(.host)\"' servers.json"),
    ("structured", "medium",
     "From configs.json, list the service name and instance count of every "
     "service running at least 2 instances, as 'service count' pairs.",
     "jq -r '.[] | select(.instances >= 2) | \"\\(.service) \\(.instances)\"' "
     "configs.json"),
    ("structured", "medium",
     "From configs.json, list the service name and port of every service "
     "exposed on a port above 3000, as 'service port' pairs.",
     "jq -r '.[] | select(.port > 3000) | \"\\(.service) \\(.port)\"' "
     "configs.json"),
    # ---------------- variables (2) ----------------
    ("variables", "easy",
     "Set a variable holding the customer name Bob, then print the line "
     "'Top customer: Bob' using that variable.",
     "name=\"Bob\"\necho \"Top customer: $name\""),
    ("variables", "medium",
     "Count the pending orders in orders.tsv with a command substitution, "
     "store it in a variable, then print 'Pending: N' where N is the count.",
     "n=$(grep \"pending\" orders.tsv | wc -l)\necho \"Pending: $n\""),
    # ---------------- control (2) ----------------
    ("control", "easy",
     "Process a list of three files alpha.txt, beta.txt, gamma.txt by "
     "printing 'process <file>' for each.",
     "for f in alpha.txt beta.txt gamma.txt; do echo \"process $f\"; done"),
    ("control", "easy",
     "Set a variable status to warning, then print FAIL if it is not 'ok', "
     "otherwise print PASS.",
     "status=\"warning\"\nif [ \"$status\" != \"ok\" ]; then "
     "echo \"FAIL\"; else echo \"PASS\"; fi"),
]


_NUM = re.compile(r"^-?\d+\.\d+$")


def _fnorm(tok: str) -> str:
    if _NUM.match(tok):
        try:
            f = float(tok)
        except ValueError:
            return tok
        s = f"{f:.4f}".rstrip("0").rstrip(".")
        return s if s else "0"
    return tok


def _norm(text: str) -> str:
    out = []
    for ln in text.replace("\\", "/").splitlines():
        ln = " ".join(_fnorm(t) for t in ln.split()).strip()
        if ln:
            out.append(ln)
    return "\n".join(sorted(out))


def _run(cmd: list, cwd: str):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def _run_bash(script: str, cwd: str) -> tuple:
    r = _run(["bash", "-c", script], cwd)
    return r.stdout, r.stderr, r.returncode


def _run_nu(script: str, cwd: str) -> tuple:
    fd, path = tempfile.mkstemp(suffix=".nu")
    with open(path, "w") as f:
        f.write(script)
    r = _run([NU, "--no-config-file", path], cwd)
    return r.stdout, r.stderr, r.returncode


def _workspace() -> str:
    ws = tempfile.mkdtemp(prefix="bn_gate_")
    for entry in DATA.iterdir():
        dst = Path(ws) / entry.name
        if entry.is_dir():
            shutil.copytree(entry, dst)
        else:
            shutil.copy2(entry, dst)
    return ws


def main() -> int:
    report = []
    all_pass = True
    for i, (cat, diff, q, gold) in enumerate(GOLDS, start=1):
        tid = f"bn_task_{i:02d}"
        ws = _workspace()
        issues = []
        try:
            nu = bash_to_nu(gold)
        except ConversionError as e:
            issues.append(f"compat refused: {e}")
            nu = ""
        except Exception as e:
            issues.append(f"generator bug: {type(e).__name__}: {e}")
            nu = ""
        if not issues:
            bo, be, brc = _run_bash(gold, ws)
            no, ne, nrc = _run_nu(nu, ws)
            if nrc != 0:
                issues.append(f"nu failed (rc={nrc}): {ne.strip()[:100]}")
            else:
                share = _norm(bo) == _norm(no)
                if not share:
                    issues.append(f"stdout mismatch\n  bash: {_norm(bo)[:200]}\n"
                                  f"  nu:   {_norm(no)[:200]}")
        ok = not issues
        all_pass = all_pass and ok
        status = "PASS" if ok else "FAIL"
        print(f"  [{status}] {tid} ({cat}, {diff})")
        for n in issues:
            print(f"          {n}")
        report.append({"id": tid, "category": cat, "difficulty": diff,
                       "question": q, "gold_bash": gold, "gold_nu": nu,
                       "ok": ok, "notes": issues})
        shutil.rmtree(ws, ignore_errors=True)

    n_ok = sum(1 for r in report if r["ok"])
    print("=" * 60)
    print(f"Isolation gate: {n_ok}/{len(GOLDS)}")
    (HERE / "build_report.json").write_text(
        json.dumps({"summary": {"n_tasks": len(GOLDS), "gate_passed": all_pass,
                                "ok": n_ok},
                    "tasks": report}, indent=2, ensure_ascii=False),
        encoding="utf-8")
    if not all_pass:
        print("Gate FAIL: fix task/compat before writing tasks.py")
        return 1
    (HERE / "tasks.py").write_text(_render_tasks(report), encoding="utf-8")
    print("Wrote benchmark/tasks.py (25 tasks, all gated)")
    return 0


def _render_tasks(report: list[dict]) -> str:
    cats = ",\n".join(f'    "{r["category"]}"' for r in report)
    diffs = ",\n".join(f'    "{r["difficulty"]}"' for r in report)
    blocks = []
    for r in report:
        blocks.append(
            "    {\n"
            f'        "id": "{r["id"]}",\n'
            f'        "category": "{r["category"]}",\n'
            f'        "difficulty": "{r["difficulty"]}",\n'
            f'        "question": {json.dumps(r["question"])},\n'
            f'        "gold_bash": ({json.dumps(r["gold_bash"])}),\n'
            f'        "gold_nu": ({json.dumps(r["gold_nu"])}),\n'
            "    },")
    return (f'"""{len(report)}-task Bash (old tool) vs Nushell (new tool) '
            f'benchmark.\n\n'
            f'Every task passed the deterministic isolation gate before any '
            f'LLM run:\nExec(gold_bash) == Exec(compat(gold_bash)) on '
            f'normalized stdout.\nCongruent with the SQL/PRQL benchmark: the '
            f'compat layer owns the\ngold Nu (its own output), and the gate '
            f'proves, per task, that Bash and\nNu agree on the same data.\n"""\n'
            f"from __future__ import annotations\n\n"
            f"CATEGORIES = [\n{cats}\n]\n"
            f"DIFFICULTIES = [\n{diffs}\n]\n"
            f"TASKS = [\n" + "\n".join(blocks) + "\n]\n"
            f"TASK_BY_ID = {{t['id']: t for t in TASKS}}\n")


if __name__ == "__main__":
    sys.exit(main())
