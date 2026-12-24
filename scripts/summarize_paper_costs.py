"""Summarize published aggregate data without accessing model conversations."""
import csv
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def syntax_shares():
    cells = {}
    with (ROOT / "replication_data/figure5_cells.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            group = cells.setdefault((row["pair"], row["model"]), {})
            condition = row["condition"]
            if condition in group or int(row["n"]) <= 0:
                raise ValueError("Duplicate or empty Figure 5 cell")
            group[condition] = float(row["share_pct"])
    if len(cells) != 12 or any(set(g) != {"guide", "skill", "compat"} for g in cells.values()):
        raise ValueError("Expected twelve complete Figure 5 groups")
    for name, conditions in [("Guide and skill", ["guide", "skill"]), ("Rosetta", ["compat"])]:
        values = [g[c] for g in cells.values() for c in conditions]
        print(f"{name}: {min(values):.1f} to {max(values):.1f}%, median {statistics.median(values):.2f}%")
    print("Rosetta strictly lowest:", sum(g["compat"] < min(g["skill"], g["guide"])
                                           for g in cells.values()), "of 12")


def token_ratios():
    # Use the rounded token means printed in the four non-TN tables.
    source = (ROOT / "paper/main.tex").read_text(encoding="utf-8")
    groups = []
    for pair in ("eda", "sql", "texfix", "nu"):
        table = source.split("label{tab:" + pair + "-main}")[1].split("end{tabular}")[0]
        for line in table.splitlines():
            if "&" not in line or r"\%" not in line:
                continue
            model, group, condition, _, _, tokens = map(str.strip, line.split("&"))
            if model:
                groups.append({})
            key = condition or group
            if key in groups[-1]:
                raise ValueError(f"Duplicate condition in {pair}")
            groups[-1][key] = int("".join(re.findall(r"\d", tokens)))
    if len(groups) != 12 or any(len(g) != 6 for g in groups):
        raise ValueError("Expected twelve complete token groups")
    ours = "Rosetta (Ours)"
    median = statistics.median(g[ours] / g["familiar"] for g in groups)
    ratios = [g["retry"] / g[ours] for g in groups]
    larger = [r for r in ratios if r > 1]
    print(f"Published token means: median Rosetta/familiar {median:.3f}x")
    print(f"Retry used more tokens in {len(larger)}/12 groups, {min(larger):.1f} to {max(larger):.1f}x")


if __name__ == "__main__":
    syntax_shares()
    token_ratios()
