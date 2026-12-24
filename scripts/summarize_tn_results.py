from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "replication_data" / "tn_requiring"
METRICS = ("primary", "compile", "translated_ok", "tn_written", "runnable")


def pct(values: list[bool]) -> float:
    return 100.0 * sum(values) / len(values)


rows = []
for path in sorted(DATA.glob("tn_runs_*.json")):
    rows.extend(json.loads(path.read_text(encoding="utf-8"))["rows"])

groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
for row in rows:
    groups[(row["model_tag"], row["pair"], row["condition"])].append(row)

print("model  pair          condition       n   metric          mean +/- sample SD")
for key in sorted(groups):
    group = groups[key]
    for metric in METRICS:
        by_rep = []
        for rep in (1, 2, 3):
            values = [
                bool(row[metric])
                for row in group
                if row["rep"] == rep and row.get(metric) is not None
            ]
            if values:
                by_rep.append(pct(values))
        if len(by_rep) != 3:
            continue
        mean = statistics.mean(by_rep)
        sd = statistics.stdev(by_rep)
        print(
            f"{key[0]:5s}  {key[1]:12s}  {key[2]:14s}  {len(group):3d}  "
            f"{metric:13s}  {mean:5.1f} +/- {sd:4.1f}"
        )
