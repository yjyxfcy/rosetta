"""Evaluate the sql_prql_3cond one-shot runs (execution accuracy + costs).

Primary oracle is Spider-style Execution Accuracy: the value-multiset of the
query result, normalised (int/float/bool), plus the same column *count*
(column names ignored) — identical to validation/validate_semantics.py.

Per condition the "full pipeline" delivered artifact is judged:
  sql_native   query.sql   exec(agent SQL)                       vs gold
  prql_native  query.prql  prqlc.compile -> exec(compiled SQL)   vs gold
  prql_guide   query.prql  prqlc.compile -> exec(compiled SQL)   vs gold
  prql_compat  query.sql   convert_sql_to_sql(agent SQL) -> exec vs gold

For the compat condition, the raw agent SQL is ALSO executed against the DB
(raw_ea) so a loss can be decomposed into "agent wrote a wrong query" vs
"agent wrote SQL the layer cannot express" (layer coverage drop).

Stats: binomial 95% CI per condition, paired exact McNemar on EA for the key
contrasts (A vs C same-fire, B vs D guide effect, A vs B language gap), plus
per-run tokens / wall-clock from costs.json merged in.

Usage:
  uv run python experiments/sql_prql_3cond/evaluate.py
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import prqlc  # noqa: E402
from benchmark.tasks import TASKS, DATABASES  # noqa: E402
from compat.converter import convert_sql_to_sql  # noqa: E402
from experiments.texfix_threeway.evaluate import (  # noqa: E402
    binomial_ci, mcnemar_exact_p,
)

COND_FMT = {
    "sql_native":  ("query.sql",  "sql"),
    "prql_native": ("query.prql", "prql"),
    "prql_guide":  ("query.prql", "prql"),
    "prql_retry":  ("query.prql", "prql"),
    "prql_skill":  ("query.prql", "prql"),
    "prql_compat": ("query.sql",  "sql_compat"),
}
CONDITIONS = list(COND_FMT)


def _exec(conn, sql) -> tuple[list, bool | None]:
    try:
        return [tuple(r) for r in conn.execute(sql).fetchall()], None
    except Exception as e:
        return None, f"{type(e).__name__}: {str(e)[:200]}"


def _key(rows):
    out = []
    for r in rows:
        out.append(tuple(
            float(x) if isinstance(x, float) else (int(x) if isinstance(x, bool) else x)
            for x in r))
    return sorted(out)


def rows_equal(ra, rb):
    if len(ra) != len(rb):
        return False
    return _key(ra) == _key(rb)


def evaluate_query(src: str, fmt: str, gold_rows, conn) -> dict:
    """Judge one agent output against gold_rows. Returns the run fields."""
    out = {"compile": None, "convert_ok": None, "ea": False, "raw_ea": None,
           "err": None}
    if fmt == "prql":
        try:
            compiled = prqlc.compile(src.strip())
        except Exception as e:
            out["err"] = f"PRQL compile: {type(e).__name__}: {str(e)[:200]}"
            return out
        out["compile"] = True
        rows, err = _exec(conn, compiled)
        if err:
            out["err"] = f"exec compiled: {err}"
        else:
            out["ea"] = rows_equal(gold_rows, rows)
    elif fmt == "sql_compat":
        rows, err = _exec(conn, src.strip())
        if err:
            out["err"] = f"agent SQL exec: {err}"
            out["compile"] = False
            return out
        out["compile"] = True
        out["raw_ea"] = rows_equal(gold_rows, rows)
        try:
            compiled = convert_sql_to_sql(src.strip())
        except Exception as e:
            out["convert_ok"] = False
            out["err"] = f"compat conversion: {type(e).__name__}: {str(e)[:200]}"
            return out
        out["convert_ok"] = True
        rows, err = _exec(conn, compiled)
        if err:
            out["err"] = f"exec compat: {err}"
        else:
            out["ea"] = rows_equal(gold_rows, rows)
    else:  # sql_native
        rows, err = _exec(conn, src.strip())
        if err:
            out["err"] = f"agent SQL exec: {err}"
            out["compile"] = False
            return out
        out["compile"] = True
        out["ea"] = rows_equal(gold_rows, rows)
    return out


def load_costs(fname="costs.json"):
    fp = HERE / fname
    if not fp.exists():
        return {}
    return json.loads(fp.read_text(encoding="utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="manifest.json")
    ap.add_argument("--costs", default="costs.json")
    ap.add_argument("--out", default="results.json")
    ap.add_argument("--no-costs", action="store_true")
    args = ap.parse_args()

    manifest = json.loads((HERE / args.manifest).read_text(encoding="utf-8"))
    tasks = {t["id"]: t for t in TASKS}
    costs = {} if args.no_costs else load_costs(args.costs)

    dbs = {}
    per_run = []
    for m in manifest:
        tid, cond, rep = m["task"], m["condition"], m["rep"]
        task = tasks[tid]
        db = task["db"]
        if db not in dbs:
            dbs[db] = sqlite3.connect(str(HERE / "benchmark" / "databases" / DATABASES[db]))
        conn = dbs[db]
        gold_rows, _ = _exec(conn, task["gold_sql"])

        rdir = Path(m["dir"])
        if not rdir.is_absolute():
            rdir = ROOT / rdir
        fname, fmt = COND_FMT[cond]
        f = rdir / fname
        r = {"task": tid, "condition": cond, "rep": str(rep),
             "output": fname, "fmt": fmt,
             "output_found": f.exists(), "cost": costs.get(f"{tid}|{cond}|{rep}", {})}
        if f.exists():
            src = f.read_text(encoding="utf-8", errors="replace")
            r.update(evaluate_query(src, fmt, gold_rows, conn))
        else:
            r["err"] = "missing output file"
        per_run.append(r)

    for c in dbs.values():
        c.close()

    (HERE / args.out).write_text(
        json.dumps(per_run, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.out}  ({len(per_run)} runs)")

    # ---- per-condition table ----
    print("\n== per-condition ==")
    print(f"{'condition':12s} {'n':>4s} {'EA':>8s} {'[CI]':>18s} "
          f"{'compile':>8s} {'conv_ok':>8s} {'tokens':>8s} {'wall(s)':>8s}")
    agg = {}
    for cond in CONDITIONS:
        rows = [r for r in per_run if r["condition"] == cond]
        n = len(rows)
        ea = sum(1 for r in rows if r.get("ea"))
        ci = binomial_ci(ea, n) if n else (0.0, 0.0)
        comp = sum(1 for r in rows if r.get("compile") is True)
        conv = sum(1 for r in rows if r.get("convert_ok") is True)
        toks = [r["cost"].get("tokens") for r in rows
                if r["cost"].get("tokens") is not None]
        walls = [r["cost"].get("wall_s") for r in rows
                 if r["cost"].get("wall_s") is not None]
        agg[cond] = {"n": n, "ea": ea, "rate": ea / n if n else 0.0,
                     "ci": ci, "compile": comp, "conv_ok": conv,
                     "tokens_med": sum(toks) / len(toks) if toks else None,
                     "wall_med": sum(walls) / len(walls) if walls else None,
                     "missing": sum(1 for r in rows if not r["output_found"])}
        tm = agg[cond]["tokens_med"]; wm = agg[cond]["wall_med"]
        print(f"{cond:12s} {n:>4d} {ea:>3d}/{n:<4d} "
              f"({ci[0]:.3f},{ci[1]:.3f}) "
              f"{comp:>4d}/{n:<4d} {conv:>4d}/{n:<4d} "
              f"{tm if tm is None else ('%8.0f' % tm)} "
              f"{wm if wm is None else ('%8.1f' % wm)}")

    # ---- compat loss decomposition ----
    crows = [r for r in per_run if r["condition"] == "prql_compat"]
    raw_ok = sum(1 for r in crows if r.get("raw_ea"))
    layer_drop = sum(1 for r in crows if r.get("raw_ea") and not r["ea"])
    conv_fail = sum(1 for r in crows if r.get("convert_ok") is False)
    print(f"\nprql_compat decomposition: agent-SQL EA {raw_ok}/{len(crows)}; "
          f"layer dropped {layer_drop} (correct SQL the layer could not "
          f"faithfully deliver); conversions refused by the layer {conv_fail}")

    # ---- paired exact McNemar on EA ----
    def mcn_rep(a, b):
        disc = {"a_only": 0, "b_only": 0, "both": 0, "neither": 0, "n": 0}
        ra = {r["task"] + "|" + r["rep"]: r for r in per_run if r["condition"] == a}
        rb = {r["task"] + "|" + r["rep"]: r for r in per_run if r["condition"] == b}
        for k in sorted(set(ra) & set(rb)):
            ea_a, ea_b = ra[k].get("ea", False), rb[k].get("ea", False)
            disc["n"] += 1
            if ea_a and not ea_b:
                disc["a_only"] += 1
            elif ea_b and not ea_a:
                disc["b_only"] += 1
            elif ea_a and ea_b:
                disc["both"] += 1
            else:
                disc["neither"] += 1
        p = mcnemar_exact_p(disc["a_only"], disc["b_only"])
        return disc, p

    print("\n== paired exact McNemar (EA) ==")
    pairs = [("sql_native", "prql_compat"),   # layer vs direct SQL (same-fire)
             ("sql_native", "prql_native"),   # language gap: known vs new tool
             ("prql_native", "prql_guide"),   # guide effect on the new tool
             ("prql_native", "prql_retry"),   # retry (compile-loop) effect on bare new tool
             ("prql_native", "prql_skill"),   # skill (self-select) effect on bare new tool
             ("prql_retry", "prql_skill"),    # retry vs skill: the two new conditions
             ("prql_guide", "prql_compat"),   # headline: compat vs learned w/ docs
             ("prql_retry", "prql_guide"),    # retry vs guide: both beat bare; equal?
             ("prql_retry", "prql_compat")]   # retry vs compat
    for a, b in pairs:
        disc, p = mcn_rep(a, b)
        print(f"  {a:12s} vs {b:12s}: n={disc['n']:3d} "
              f"a-only={disc['a_only']:2d} b-only={disc['b_only']:2d} "
              f"p={p:.4f}")

    # ---- per-task detail for a cond ----
    if "--task-detail" in sys.argv:
        cond = sys.argv[sys.argv.index("--task-detail") + 1]
        print(f"\n== per-task EA ({cond}) ==")
        for t in TASKS:
            cells = []
            for r in per_run:
                if r["condition"] == cond and r["task"] == t["id"]:
                    cells.append("1" if r["ea"] else
                                 ("!" if r.get("compile") is False else "0"))
            if cells:
                print(f"  {t['id']} [{t['category']:22s}] {' '.join(cells)}")


if __name__ == "__main__":
    main()
