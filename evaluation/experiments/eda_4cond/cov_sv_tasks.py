# -*- coding: utf-8 -*-
"""The paired R x E task set (21 tasks) for the EDA coverage-planner path.

Same construction as experiments/texfix_5cond/cov_tasks.py, ported to SV.

R donors are chosen by MEASURED gap, not by structural completeness: each one is
a main-batch task where the bare-SystemVerilog agent genuinely underperforms and
the compat layer carries it (results_rebuilt.json, 3 reps per cell):

  donor  bare_sv  compat_sv   why bare fails, and what the layer does instead
  I1       0/3      3/3       no interface port -> lint fail; the layer wraps
  I2       0/3      3/3       the flattened bus ports into a real interface
  C1       0/3      3/3       from the task schema
  C2       0/3      3/3
  H4       0/3      3/3
  I3       2/3      3/3       SV idiom (always_ff / always_comb / logic)
  S6       2/3      3/3

Every donor also has an AUTHORED Verilog gold (`full_v`).  That is a hard
constraint, not a preference: `full_v` is what the compat gold is built from,
and a mechanically derived Verilog gold was tried and rejected -- inverting the
upgrade rules is not faithful (it turns S7's assign-driven `output out` into
`output reg out`, which Verilog rejects, and it walks straight into `$bits`).
The 12 main-batch tasks without `full_v` are therefore NOT usable as donors
until someone authors their Verilog gold.

E families are SV-only constructs the mechanical upgrade (`_UPGRADE_RULES`) can
never produce, so the compat agent has to hand-write them inside
`// @SV-PASSTHROUGH ... // @END-SV-PASSTHROUGH`.  All three are APPEND-style
(anchored at `endmodule`) and reference only the clock and one output, which is
what makes them host-agnostic:

  assert_prop  a named `property` body + `assert property` on the clock
               -> measured WRITABLE: en_new_08 is the same construct, 3/3 in
                  both conditions
  covergroup   a `covergroup` with a named `coverpoint` and `bins`
               -> unknown; a frontier candidate
  let          a named `let` expression declaration
               -> unknown; a frontier candidate

`checker` was probed and rejected: verilator reports it UNSUPPORTED, so it can
never pass the compile gate.

CONSTRUCTION CONSTRAINT (ported from the texfix set): for the interface hosts
the pass-through block sits inside the module body BEFORE the layer wraps the
ports, so signal names inside it get the interface handle prefixed by
`bridges._wrap_interface` -- which is exactly the Sv the handle-qualified body
needs.  The gate checks this rather than assuming it.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from tasks import TASKS                                     # noqa: E402
from coverage_planner_sv import plan_requirement, plan_json  # noqa: E402

_T = {t["id"]: t for t in TASKS}

PT_S = "// @SV-PASSTHROUGH"
PT_E = "// @END-SV-PASSTHROUGH"

DONORS = ["I1", "I2", "C1", "C2", "H4", "I3", "S6"]
E_FAMILIES = ["assert_prop", "covergroup", "let"]


# ---------------------------------------------------------------------------
# small source helpers
# ---------------------------------------------------------------------------
def _clock(sv: str) -> str:
    """The (possibly handle-qualified) clock, e.g. `clk` or `b.clk`."""
    m = re.search(r"posedge\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)", sv)
    return m.group(1) if m else "clk"


def _handle(sv: str) -> str:
    """The interface instance name, or '' for a flat module."""
    m = re.search(r"module\s+TopModule\s*\(\s*\w+\.\w+\s+(\w+)\s*\)", sv)
    return m.group(1) + "." if m else ""


def _an_output(full_v: str) -> str:
    m = re.search(r"\boutput\b[^,;)]*?\b([A-Za-z_]\w*)\s*(?=[,;)\n])", full_v)
    return m.group(1) if m else "out"


def _is_reset(sv: str) -> bool:
    return bool(re.search(r"\b(areset|rst)\b", sv))


def _before_endmodule(src: str, block: str) -> str:
    idx = src.rstrip().rfind("endmodule")
    return src[:idx] + block + "\n" + src[idx:]


def _pt_block(sv_lines: list[str]) -> str:
    return "\n".join([PT_S] + ["// " + ln for ln in sv_lines] + [PT_E])


# ---------------------------------------------------------------------------
# E materials -- each returns the native SV and the pass-through form for a host
# ---------------------------------------------------------------------------
# The `native` form goes into `full_sv`, which is NOT passed through the layer,
# so interface signals there are written handle-qualified (`b.data`).  The
# `plain` form goes into the pass-through block of `gold_compat_v`, which the
# layer's `_wrap_interface` runs over BEFORE extracting the block -- so it must
# use FLAT names and let the layer add the handle (writing `b.data` there yields
# the double-prefixed `b.b.data`).
def _e_assert(host: dict) -> dict:
    sv, fv = host["full_sv"], host["full_v"]
    h, clk, out = _handle(sv), _clock(sv), _an_output(fv)
    return {
        "hint": (
            "Our verification flow also requires a concurrent check attached to "
            "the module: the temporal statement must be declared as a separate "
            f"named assertion body and then checked by a concurrent assertion, "
            f"stating that `{out}` must not be unknown on any rising clock edge. "
            "The delivered module must contain that named assertion body and the "
            "concurrent check that uses it."),
        "want": [r"\bproperty\b", r"assert\s+property"],
        "native": [
            f"property p_{out}_known;",
            f"  @(posedge {clk}) !$isunknown({h}{out});",
            "endproperty",
            f"a_{out}_known: assert property (p_{out}_known);",
        ],
        "plain": [
            f"property p_{out}_known;",
            f"  @(posedge {clk.split('.')[-1]}) !$isunknown({out});",
            "endproperty",
            f"a_{out}_known: assert property (p_{out}_known);",
        ],
    }


def _e_covergroup(host: dict) -> dict:
    sv, fv = host["full_sv"], host["full_v"]
    h, clk, out = _handle(sv), _clock(sv), _an_output(fv)
    return {
        "hint": (
            "Our verification flow also requires a functional coverage model "
            f"attached to the module: a covergroup sampled on the rising clock "
            f"edge that declares a named coverpoint on `{out}` with at least two "
            "named bins, and instantiates that covergroup. The delivered module "
            "must contain the covergroup and its instantiation."),
        "want": [r"\bcovergroup\b", r"\bcoverpoint\b", r"\bbins\b"],
        "native": [
            f"covergroup cg_{out} @(posedge {clk});",
            f"  cp_{out}: coverpoint {h}{out} {{",
            "    bins zero = {0};",
            "    bins one  = {1};",
            "  }",
            "endgroup",
            f"cg_{out} cg_{out}_inst = new;",
        ],
        "plain": [
            f"covergroup cg_{out} @(posedge {clk.split('.')[-1]});",
            f"  cp_{out}: coverpoint {out} {{",
            "    bins zero = {0};",
            "    bins one  = {1};",
            "  }",
            "endgroup",
            f"cg_{out} cg_{out}_inst = new;",
        ],
    }


def _e_let(host: dict) -> dict:
    """`let` beat `clocking`: a clocking block may not reference an interface
    member (`input b.data;` is a verilator syntax error), and 5 of the 7 donors
    are interface hosts, so the clocking family could not be gated at all."""
    sv, fv = host["full_sv"], host["full_v"]
    h, out = _handle(sv), _an_output(fv)
    return {
        "hint": (
            "Our coding standard also requires the zero test to be written as a "
            "reusable expression rather than inline: a named `let` declaration "
            f"whose single argument is the data value `{out}` and whose body "
            "compares it against zero, together with the module-level signal "
            "that declaration drives. The delivered module must contain that "
            "let declaration and a use of it."),
        # NO name requirement: the hint does not fix the declaration's name, so
        # demanding the gold's own spelling (`is_all_zero`) is an over-fitted
        # predicate that scores a correct `let is_zero(x) = ...` as a miss --
        # measured: all 10 pilot runs wrote a `let`, none used the gold's name.
        "want": [r"\blet\s+\w+\s*\("],
        "native": [
            "let is_all_zero(x) = (x == '0);",
            "logic all_zero;",
            f"always_comb all_zero = is_all_zero({h}{out});",
        ],
        "plain": [
            "let is_all_zero(x) = (x == '0);",
            "logic all_zero;",
            f"always_comb all_zero = is_all_zero({out});",
        ],
    }


E_MATERIALS = {
    "assert_prop": {"can": True, "build": _e_assert,
                    "label": "SystemVerilog concurrent assertion"},
    "covergroup": {"can": None, "build": _e_covergroup,
                   "label": "SystemVerilog covergroup"},
    "let": {"can": None, "build": _e_let,
            "label": "SystemVerilog let declaration"},
}

# The behaviour oracle projects the delivered artifact back to Verilog with sv2v
# and runs it under iverilog.  sv2v lowers assertions but NOT covergroups or
# `let`, so on a FLAT host those two would leave an unprojectable artifact and
# the behavioural gate would fail for a reason that has nothing to do with the
# agent.  Interface hosts are exempt: their behaviour oracle is the structural
# gate (evaluate.py's vacuous floor), exactly as in the main batch.  The pairing
# is decided by the gate, not by assumption -- this table just says which pairs
# are worth attempting.
E_FITS = {
    "assert_prop": lambda h: True,
    "covergroup": lambda h: bool(h.get("interface")),
    "let":        lambda h: bool(h.get("interface")),
}

PAIRS = [(d, e) for d in DONORS for e in E_FAMILIES if E_FITS[e](_T[d])]


def build() -> list[dict]:
    out = []
    for r_id, e_key in PAIRS:
        host = _T[r_id]
        e = E_MATERIALS[e_key]
        spec = e["build"](host)
        tid = f"cov_{r_id.lower()}_{e_key}"
        block_v = _pt_block(spec["plain"])
        block_sv = "\n".join("    " + ln for ln in spec["native"])
        task = dict(host)                      # keeps interface/tb/gate/schema
        task.update({
            "id": tid,
            "host_id": r_id,                   # golden/ staging copies from here
            "r_id": r_id,
            "e_key": e_key,
            "e_can": e["can"],
            "name": f"{host.get('name', r_id)} + {e['label']}",
            "hint": (host.get("hint") or "").rstrip() + "\n\n" + spec["hint"],
            "partial_sv": host.get("partial_sv") or "",
            "partial_v": host.get("partial_v") or "",
            "full_sv": _before_endmodule(host["full_sv"], block_sv),
            "gold_compat_v": _before_endmodule(host["full_v"], block_v),
            "e_want": spec["want"],
            "e_snippet": spec["plain"],
            "new_feature_only": True,
            "native_feature": e["label"],
            # The E construct joins the checklist as its own item; `v_re` is
            # `(?!)` because Verilog has no form that could ever satisfy it --
            # that is the whole point of routing this requirement to E.
            "checklist": list(host.get("checklist") or []) + [
                {"key": f"cov_e_{i}", "label": f"E construct: {p}",
                 "sv_re": p, "v_re": r"(?!)"}
                for i, p in enumerate(spec["want"])],
        })
        out.append(task)
    return out


TASKS_COV_SV = build()
TASKS_COV_SV_BY_ID = {t["id"]: t for t in TASKS_COV_SV}


def attach_plans() -> None:
    for t in TASKS_COV_SV:
        t["plan"] = plan_json(plan_requirement(t["hint"]))


attach_plans()

if __name__ == "__main__":
    attach_plans()
    print(f"{len(TASKS_COV_SV)} tasks")
    for t in TASKS_COV_SV:
        es = [i["label"] for i in t["plan"] if i["route"] == "E"]
        flag = "" if es else "   <<< planner did NOT route to E"
        print(f"  {t['id']:20s} R={t['r_id']:3s} E={t['e_key']:12s} "
              f"can={str(t['e_can']):5s} plan_E={es or '-'}{flag}")
