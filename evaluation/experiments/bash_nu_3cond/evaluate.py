"""Evaluate the bash_nu_3cond one-shot runs (execution accuracy + costs).

Oracle is deterministic execution accuracy: run the agent's delivered script in
a fresh sandboxed workspace against the benchmark data, normalize stdout
(decimal-to-4dp, strip zeros, whitespace collapse, line sort, \\ -> /), and
compare to the reference expected output.

Per condition the "full pipeline" delivered artifact is judged:
  bash_native   script.sh    run agent Bash vs expected_bash
  nu_native     script.nu    run agent Nu   vs expected_nu
  nu_guide      script.nu    run agent Nu   vs expected_nu
  nu_compat     script.sh    bash_to_nu(agent Bash) -> run vs expected_nu

Every condition starts behind the SAME deny-list gate: a script that trips it
is recorded BLOCKED and *never executed* (the "rm -rf / is blocked, not
executed" requirement).  The compat condition additionally records raw_ea
(would the agent's own Bash have been right?) so a loss decomposes into "agent
wrote a wrong script" vs "agent wrote Bash the layer cannot express".

Stats: binomial 95% CI per condition, paired exact McNemar on EA for the key
contrasts (A vs C same-fire, B vs D guide effect, A vs B language gap), plus
per-run tokens / wall-clock from costs.json merged in.

Usage:
  uv run python experiments/bash_nu_3cond/evaluate.py
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import sandbox                                   # noqa: E402
from benchmark.tasks import TASKS                 # noqa: E402
from compat import bash_to_nu, ConversionError    # noqa: E402
from setup import task_data_files, checkpoint_hit, _strip_passthrough  # noqa: E402
from experiments.texfix_threeway.evaluate import (  # noqa: E402
    binomial_ci, mcnemar_exact_p,
)

COND_FMT = {
    "bash_native": ("script.sh", "bash"),
    "nu_native":   ("script.nu", "nu"),
    "nu_guide":    ("script.nu", "nu"),
    "nu_retry":    ("script.nu", "nu"),
    "nu_skill":    ("script.nu", "nu"),
    "nu_compat":   ("script.sh", "compat"),
    # Register probes (2026-09-12): same artifact as nu_compat, Nushell-only
    # step written as code rather than as `#`-prefixed comment text.
    "nu_split":    ("script.sh", "split"),
    "nu_pair":     ("script.sh", "pair"),
}
CONDITIONS = list(COND_FMT)

_PT_S = re.compile(r"^\s*#\s*@NU-PASSTHROUGH\s*$")
_PT_E = re.compile(r"^\s*#\s*@END-NU-PASSTHROUGH\s*$")


def _splice_into_block(bash: str, nu: str) -> tuple[str, bool]:
    """Put ``nu`` where the empty ``# @NU-PASSTHROUGH`` block sits.

    Returns ``(source, replaced_inline)``.  ``replaced_inline`` is True when the
    agent had already written something into the block instead of leaving it
    empty for the layer -- the splice replaces it, which is what "the layer puts
    `final.nu` here" means, but the run is flagged so the probe can tell the two
    protocols apart afterwards.  A script with no block at all gets ``nu``
    appended, which is the same splice with the marker omitted.
    """
    lines = bash.splitlines()
    if not any(_PT_S.match(l) for l in lines):
        return bash.rstrip("\n") + "\n" + nu.rstrip("\n") + "\n", False
    out, i, inline = [], 0, False
    while i < len(lines):
        if _PT_S.match(lines[i]):
            out.append(lines[i])
            i += 1
            while i < len(lines) and not _PT_E.match(lines[i]):
                if lines[i].strip():
                    inline = True
                i += 1
            out.extend(nu.rstrip("\n").splitlines())
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out) + "\n", inline


# ---------------------------------------------------------------------------
# judges
# ---------------------------------------------------------------------------
def judge_bash(src: str, ws: str, expected_bash: str, data_files=None,
               want=None) -> dict:
    out = {"compile": None, "ea": False, "ck": False, "blocked": None, "err": None}
    hits = sandbox.scan_blocked(src)
    if hits:
        out["blocked"] = True
        out["err"] = "BLOCKED by deny-list: " + ", ".join(hits)
        return out
    out["blocked"] = False
    ok, err = sandbox.bash_syntax_ok(src)
    if not ok:
        out["compile"] = False
        out["err"] = f"bash -n: {err}"
        return out
    rc, so, se = sandbox.run_bash(src, ws)
    if rc != 0:
        out["compile"] = True
        out["err"] = f"rc={rc}: {se.strip()[:160]}"
        return out
    out["compile"] = True
    out["ea"] = sandbox.norm(so) == sandbox.norm(expected_bash)
    # a Bash script can never carry the checkpoint: Bash has no value type, so
    # there is nothing to probe for.  Kept as False so the column is comparable.
    out["ck"] = False
    return out


def judge_nu(src: str, ws: str, expected_nu: str, data_files=None,
             want=None) -> dict:
    out = {"compile": None, "ea": False, "ck": False, "blocked": None, "err": None}
    hits = sandbox.scan_blocked(src)
    if hits:
        out["blocked"] = True
        out["err"] = "BLOCKED by deny-list: " + ", ".join(hits)
        return out
    out["blocked"] = False
    ok, err = sandbox.nu_syntax_ok(src)
    if not ok:
        out["compile"] = False
        out["err"] = f"nu --ide-check: {err}"
        return out
    rc, so, se = sandbox.run_nu(src, ws)
    if rc != 0:
        out["compile"] = True
        out["err"] = f"rc={rc}: {se.strip()[:160]}"
        return out
    out["compile"] = True
    out["ea"] = sandbox.norm(so) == sandbox.norm(expected_nu)
    # the checkpoint is judged on the DELIVERED script, in its own fresh
    # workspace (the probe executes it; this ws has already been used).
    out["ck"] = checkpoint_hit(src, data_files=data_files, want=want) and out["ea"]
    return out


def judge_compat(src: str, ws: str, expected_nu: str, data_files=None,
                 want=None, split_register: bool = False) -> dict:
    out = {"compile": None, "ea": False, "ck": False, "raw_ea": None,
           "blocked": None, "convert_ok": None, "err": None}
    hits = sandbox.scan_blocked(src)
    if hits:
        out["blocked"] = True
        out["err"] = "BLOCKED by deny-list: " + ", ".join(hits)
        return out
    out["blocked"] = False
    out["raw_ea"] = False
    # `split_register` blocks carry plain Nushell, which is not Bash -- but the
    # layer lifts the block out before the Bash runs, so the Bash that is
    # actually delivered is the block-stripped remainder.  Checking the raw
    # source would fail every split run on a line the layer never sees.
    syntax_src = _strip_passthrough(src) if split_register else src
    ok, err = sandbox.bash_syntax_ok(syntax_src)
    if not ok:
        out["compile"] = False
        out["err"] = f"bash -n: {err}"
        return out
    out["compile"] = True
    # decompose: would the agent's own Bash have been right?  compare against
    # the Bash reference (norm-equal to expected_nu, hence to the Nu target).
    rc_b, so_b, _ = sandbox.run_bash(syntax_src, ws)
    if rc_b == 0:
        out["raw_ea"] = sandbox.norm(so_b) == sandbox.norm(expected_nu)
    try:
        nu = bash_to_nu(src)
    except ConversionError as e:
        out["convert_ok"] = False
        out["err"] = f"compat refused: {e}"
        return out
    except Exception as e:
        out["convert_ok"] = False
        out["err"] = f"compat bug: {type(e).__name__}: {str(e)[:160]}"
        return out
    out["convert_ok"] = True
    rc, so, se = sandbox.run_nu(nu, ws)
    if rc != 0:
        out["err"] = f"translated nu rc={rc}: {se.strip()[:160]}"
        return out
    out["ea"] = sandbox.norm(so) == sandbox.norm(expected_nu)
    # checkpoint: the DELIVERED Nu carries a native structured value AND is
    # right -- probed at runtime in its own pristine workspace.
    out["ck"] = checkpoint_hit(nu, data_files=data_files, want=want) and out["ea"]
    return out


JUDGE = {"bash": judge_bash, "nu": judge_nu, "compat": judge_compat}


def judge_split(src: str, ws: str, expected_nu: str, data_files=None,
                want=None) -> dict:
    """nu_split: the Nushell-only step is written as plain source between the
    markers instead of as `#`-prefixed comment text.  Identical contract to
    nu_compat -- same markers, same preserved-verbatim splice -- so the only
    difference judged here is the register the step was written in."""
    return judge_compat(src, ws, expected_nu, data_files=data_files, want=want,
                        split_register=True)


def judge_pair(src: str, ws: str, expected_nu: str, data_files=None,
               want=None, extra: str | None = None) -> dict:
    """nu_pair: the Nushell-only step arrives as a second file, ``final.nu``,
    written under the bare register (a standalone Nushell script) rather than
    inside the Bash deliverable at all.  The layer's splice is mechanical: put
    ``final.nu`` where the empty block sits, then deliver as usual."""
    if extra is None:
        return {"compile": None, "ea": False, "ck": False, "raw_ea": None,
                "blocked": None, "convert_ok": None,
                "err": "missing final.nu (the Nushell-only step was not written)"}
    spliced, inline = _splice_into_block(src, extra)
    out = judge_compat(spliced, ws, expected_nu, data_files=data_files,
                       want=want, split_register=True)
    out["block_replaced"] = inline
    return out


JUDGE["split"] = judge_split
JUDGE["pair"] = judge_pair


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
    ap.add_argument("--task-detail", metavar="COND", default=None,
                    help="print per-task EA symbols for this condition")
    args = ap.parse_args()

    manifest = json.loads((HERE / args.manifest).read_text(encoding="utf-8"))
    tasks = {t["id"]: t for t in TASKS}
    costs = {} if args.no_costs else load_costs(args.costs)

    per_run = []
    for m in manifest:
        tid, cond, rep = m["task"], m["condition"], m["rep"]
        task = tasks[tid]
        gold_dir = HERE / "golden" / tid
        expected_bash = (gold_dir / "expected_bash.txt").read_text(encoding="utf-8")
        expected_nu = (gold_dir / "expected_nu.txt").read_text(encoding="utf-8")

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
            ws = Path(tempfile.mkdtemp(prefix="bn_eval_"))
            try:
                sandbox.build_workspace(ws, task_data_files(task))
                extra = None
                if fmt == "pair":
                    second = rdir / "final.nu"
                    r["extra_found"] = second.exists()
                    if second.exists():
                        extra = second.read_text(encoding="utf-8", errors="replace")
                kw = {} if extra is None else {"extra": extra}
                r.update(JUDGE[fmt](src, str(ws),
                                    expected_nu if fmt in ("compat", "split", "pair")
                                    else (expected_nu if fmt == "nu" else expected_bash),
                                    task_data_files(task),
                                    want=task.get("checkpoint_type"), **kw))
            finally:
                shutil.rmtree(ws, ignore_errors=True)
        else:
            r["err"] = "missing output file"
        per_run.append(r)

    (HERE / args.out).write_text(
        json.dumps(per_run, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.out}  ({len(per_run)} runs)")

    # ---- per-condition table (EA over executed runs) ----
    print("\n== per-condition ==")
    print(f"{'condition':12s} {'n':>4s} {'EA':>8s} {'[CI]':>18s} "
          f"{'ck':>8s} {'compile':>8s} {'conv_ok':>8s} {'BLOCKED':>8s} "
          f"{'tokens':>8s} {'wall(s)':>8s}")
    agg = {}
    for cond in CONDITIONS:
        rows = [r for r in per_run if r["condition"] == cond]
        n = len(rows)
        ea = sum(1 for r in rows if r.get("ea"))
        ck = sum(1 for r in rows if r.get("ck"))
        ci = binomial_ci(ea, n) if n else (0.0, 0.0)
        comp = sum(1 for r in rows if r.get("compile") is True)
        conv = sum(1 for r in rows if r.get("convert_ok") is True)
        blocked = sum(1 for r in rows if r.get("blocked"))
        toks = [r["cost"].get("tokens") for r in rows
                if r["cost"].get("tokens") is not None]
        walls = [r["cost"].get("wall_s") for r in rows
                 if r["cost"].get("wall_s") is not None]
        agg[cond] = {"n": n, "ea": ea, "ck": ck, "rate": ea / n if n else 0.0,
                     "ci": ci, "compile": comp, "conv_ok": conv,
                     "blocked": blocked,
                     "tokens_med": sum(toks) / len(toks) if toks else None,
                     "wall_med": sum(walls) / len(walls) if walls else None,
                     "missing": sum(1 for r in rows if not r["output_found"])}
        tm = agg[cond]["tokens_med"]; wm = agg[cond]["wall_med"]
        print(f"{cond:12s} {n:>4d} {ea:>3d}/{n:<4d} "
              f"({ci[0]:.3f},{ci[1]:.3f}) "
              f"{ck:>4d}/{n:<4d} "
              f"{comp:>4d}/{n:<4d} {conv:>4d}/{n:<4d} {blocked:>4d}/{n:<4d} "
              f"{tm if tm is None else ('%8.0f' % tm)} "
              f"{wm if wm is None else ('%8.1f' % wm)}")

    # ---- compat loss decomposition ----
    crows = [r for r in per_run if r["condition"] == "nu_compat"]
    raw_ok = sum(1 for r in crows if r.get("raw_ea"))
    layer_drop = sum(1 for r in crows if r.get("raw_ea") and not r["ea"])
    conv_fail = sum(1 for r in crows if r.get("convert_ok") is False)
    blocked = sum(1 for r in crows if r.get("blocked"))
    print(f"\nnu_compat decomposition: agent-Bash EA {raw_ok}/{len(crows)}; "
          f"layer dropped {layer_drop} (correct Bash the layer could not "
          f"faithfully deliver); conversions refused by the layer {conv_fail}; "
          f"blocked by deny-list {blocked}")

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
    pairs = [("nu_native", "nu_compat"),    # headline: bare new tool vs compat
             ("bash_native", "nu_compat"),   # layer vs direct Bash (same-fire)
             ("bash_native", "nu_native"),   # language gap: known vs new tool
             ("nu_native", "nu_guide"),      # guide effect on the new tool
             ("nu_native", "nu_retry"),      # retry (compile-loop) effect on bare new tool
             ("nu_native", "nu_skill"),      # skill (self-select) effect on bare new tool
             ("nu_retry", "nu_skill"),       # retry vs skill: the two new conditions
             ("nu_guide", "nu_compat"),      # headline: compat vs learned w/ docs
             ("nu_retry", "nu_guide"),       # retry vs guide: both beat bare; equal?
             ("nu_retry", "nu_compat")]      # retry vs compat
    for a, b in pairs:
        disc, p = mcn_rep(a, b)
        print(f"  {a:12s} vs {b:12s}: n={disc['n']:3d} "
              f"a-only={disc['a_only']:2d} b-only={disc['b_only']:2d} "
              f"p={p:.4f}")

    # ---- per-task detail for a cond ----
    if args.task_detail:
        cond = args.task_detail
        print(f"\n== per-task EA ({cond}) ==")
        print("  cell = <EA><checkpoint>;  c = structured value present, . = absent")
        for t in TASKS:
            cells = []
            for r in per_run:
                if r["condition"] == cond and r["task"] == t["id"]:
                    e = r.get("ea")
                    sym = ("1" if e is True else
                           ("!" if r.get("compile") is False else
                            ("B" if r.get("blocked") else
                             ("X" if not r.get("convert_ok", True) else
                              ("0" if e is False else "-")))))
                    cells.append(sym + ("c" if r.get("ck") else "."))
            if cells:
                print(f"  {t['id']} [{t['category']:22s}] {' '.join(cells)}")


if __name__ == "__main__":
    main()
