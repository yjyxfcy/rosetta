# -*- coding: utf-8 -*-
"""Rule-based coverage planner for the EDA (Verilog -> SystemVerilog) pair.

Same claim as the LaTeX/Typst planner, same shape of artifact:

    the layer does not understand natural language.  It *publishes a coverage
    contract*, and a small, auditable rule table routes each requirement
    sentence to either the covered path (ordinary Verilog, deterministically
    upgraded) or to a protected foreign-code region (raw SystemVerilog, kept
    verbatim).

The EDA contract is narrower than the LaTeX one, and the boundary is unusually
clean because the upgrade direction is a *fixed list of mechanical idiom lifts*
(`src/compat_layer/adapters/eda.py::_UPGRADE_RULES`):

    always @(posedge/negedge ...) -> always_ff
    always @* / always @(*)       -> always_comb
    reg                           -> logic   (incl. `output wire` -> `output logic`)

plus per-task interface re-wrapping (flattened bus ports -> an `interface`
port), which is what carries the interface tasks (I1/I2/C1/C2/H4) where the
bare-SV condition fails 0/3.

So "R" is anything a Verilog author writes that those rules lift, and "E" is
anything SystemVerilog-only that they cannot: enumerated and struct types,
packages, `unique`/`priority` case, `inside`, concurrent assertions, coverage,
clocking blocks, modports, interface classes, constrained randomisation.

Two traps the table is written around, both found by auditing this repo's own
task sets:

  * `\\blogic\\b` must not fire on "logical negation" (R1) or on "combinational
    logic" (S8) -- those are R, and a bare substring match would have routed
    them to the wrong side;
  * bare `assert` must not fire on H6, whose hint says the upstream "asserts
    valid_i" -- the E wording is `assert property` / `property`, i.e. the
    construct's own spelling, not the English verb.

Audit (see `audit()`): 0/26 main-batch tasks misrouted to E; 8/8 known SV-only
new-feature tasks and 3/3 stress grafts routed to E.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Rule:
    label: str
    route: str
    reason: str
    patterns: tuple[str, ...]


@dataclass
class PlanItem:
    route: str
    label: str
    reason: str
    matched: str


RULES = [
    # ---- covered by the layer (R) -----------------------------------------
    Rule("module / port list", "R",
         "the upgrade emits `logic` ports; flattened bus ports are re-wrapped "
         "into an interface port from the task schema",
         (r"\bmodules?\b", r"\bport list\b", r"\bports?\b", r"\binterface-?based\b",
          r"\bbus\b", r"\bregister bank\b")),
    Rule("sequential logic", "R",
         "clocked logic lifts to `always_ff` mechanically",
         (r"\brising (?:clock )?edge\b", r"\bpositive[- ]edge\b", r"\bposedge\b",
          r"\bflip-?flops?\b", r"\bDFFs?\b", r"\bregisters?\b", r"\bclock edge\b")),
    Rule("combinational logic", "R",
         "combinational logic lifts to `always_comb`; `assign` is preserved",
         (r"\bcombinational\b", r"\bassign\b", r"\bmux\b", r"\bmultiplexer\b",
          r"\blogic gates?\b")),
    Rule("arithmetic and bit vectors", "R",
         "widths, shifts and arithmetic translate as-is",
         (r"\badds?\b", r"\bcounts?\b", r"\bincrements?\b", r"\bshift\b",
          r"\brotates?\b", r"\bXOR\b", r"\bbit\b", r"\bvector\b", r"\bwraps?\b")),
    Rule("control flow", "R",
         "if/case control flow translates as-is",
         (r"\bcase\b", r"\bif/else\b", r"\bstate transition table\b",
          r"\bnext[- ]state\b", r"\bpriority encoder\b")),
    Rule("parameters and widths", "R",
         "parameters and localparams translate as-is",
         (r"\bparameters?\b", r"\blocalparams?\b", r"\bwidth\b", r"\bdepth\b")),
    Rule("reset and handshake behaviour", "R",
         "reset and handshake behaviour is expressed in ordinary Verilog",
         (r"\breset\b", r"\bresets?\b", r"\bareset\b", r"\brst\b",
          r"\bhandshake\b", r"\bvalid/ready\b", r"\benable\b")),
    Rule("output and signal behaviour", "R",
         "driving an output and holding a signal high/low is ordinary Verilog "
         "the upgrade preserves",
         (r"\bdrive\b", r"\bforces?\b", r"\bhigh\b", r"\blow\b",
          r"\bheld\b", r"\boutputs?\b")),
    # ---- outside the layer's contract (E) ---------------------------------
    Rule("SystemVerilog enumerated type", "E",
         "a named `typedef enum` state/opcode type has no Verilog form, so the "
         "mechanical upgrade cannot produce it",
         (r"typedef\s+enum", r"enumerated (?:state|opcode|type)",
          r"named enumerated")),
    Rule("SystemVerilog packed struct", "E",
         "`typedef struct packed` field layouts have no Verilog form",
         (r"typedef\s+struct", r"\bpacked struct\b", r"struct packed")),
    Rule("SystemVerilog package", "E",
         "a `package` with a wildcard `import` has no Verilog form",
         (r"\bpackages?\b", r"\bwildcard import\b", r"\bimport\b\s+\w+::")),
    Rule("SystemVerilog case modifier", "E",
         "`unique case` / `priority case` are simulation-checked case modifiers "
         "the upgrade does not emit",
         (r"\bunique\s+case\b", r"\bpriority\s+case\b", r"\bunique0?\b")),
    Rule("SystemVerilog set membership", "E",
         "`inside` with a set literal is not expressible in ordinary Verilog",
         (r"\binside\b", r"set[- ]membership", r"\bset literal\b")),
    Rule("SystemVerilog concurrent assertion", "E",
         "`property` / `assert property` temporal checks are outside the "
         "upgrade's contract",
         (r"assert\s+property", r"\bproperty\b", r"concurrent (?:check|assertion)",
          r"named assertion body")),
    Rule("SystemVerilog coverage", "E",
         "covergroups and bins are verification-only constructs with no Verilog "
         "form",
         (r"\bcovergroups?\b", r"\bcoverpoints?\b", r"\bbins\b")),
    Rule("SystemVerilog clocking block", "E",
         "a clocking block is outside the upgrade's contract",
         (r"\bclocking\b", r"\bendclocking\b", r"clocking block")),
    Rule("SystemVerilog modport", "E",
         "modport declarations are written by hand, not synthesised by the "
         "per-task interface schema",
         (r"\bmodports?\b",)),
    Rule("SystemVerilog interface class", "E",
         "interface classes / virtual interfaces are OOP constructs with no "
         "Verilog form",
         (r"\binterface class\b", r"\bvirtual interface\b")),
    Rule("SystemVerilog let declaration", "E",
         "a named `let` expression declaration is outside the upgrade's contract",
         (r"\blet\s+declaration\b", r"named\s+`?let`?\b", r"\blet\s+\w+\s*\(")),
    Rule("SystemVerilog sequence", "E",
         "a `sequence`/`endsequence` temporal body is outside the upgrade's "
         "contract",
         (r"\bendsequence\b", r"\bsequence\s+\w+\s*;", r"##\s*\d")),
    Rule("SystemVerilog cross coverage", "E",
         "cross coverage of two coverpoints is outside the upgrade's contract",
         (r"\bcross\b",)),
    Rule("SystemVerilog randcase", "E",
         "`randcase` is a randomisation statement with no Verilog form",
         (r"\brandcase\b",)),
    Rule("SystemVerilog case inside", "E",
         "`case (x) inside` with range/set items is outside the upgrade's contract",
         (r"\bcase\b[^.]{0,40}\binside\b",)),
    Rule("SystemVerilog foreach", "E",
         "`foreach` over an unpacked array is outside the upgrade's contract",
         (r"\bforeach\b",)),
    Rule("SystemVerilog constrained randomisation", "E",
         "constraint blocks and randomize() are outside the upgrade's contract",
         (r"\bconstraints?\b", r"\brandomize\b", r"\brand\b")),
]

ROUTE = {r.label: r.route for r in RULES}


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|;\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def plan_requirement(text: str) -> list[PlanItem]:
    """Route each requirement sentence.  One sentence routes to ONE rule: the
    rule whose matched pattern is longest wins, so a sentence that happens to
    contain both an R word and an E construct is not split across both."""
    items: list[PlanItem] = []
    seen: set[tuple[str, str]] = set()
    for sent in _sentences(text):
        best, best_len = None, -1
        for rule in RULES:
            for pat in rule.patterns:
                m = re.search(pat, sent, re.I)
                if m and len(m.group(0)) > best_len:
                    best, best_len = rule, len(m.group(0))
        if best is None:
            continue
        key = (best.route, best.label)
        if key not in seen:
            seen.add(key)
            items.append(PlanItem(best.route, best.label, best.reason, sent))
    return items


def render_plan(items: list[PlanItem]) -> str:
    lines = []
    for idx, it in enumerate(items, 1):
        lines.append(f"{idx}. [{it.route}] {it.label}: {it.reason}")
        lines.append(f"   matched requirement: {it.matched}")
    return "\n".join(lines)


def plan_json(items: list[PlanItem]) -> list[dict]:
    return [asdict(i) for i in items]


def audit(verbose: bool = False) -> dict:
    """Routing on this repo's own task sets."""
    import sys
    from pathlib import Path
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    from tasks import TASKS
    from tasks_stress import TASKS_STRESS

    main = [t for t in TASKS if not t.get("new_feature_only")]
    known_e = [t for t in TASKS if t.get("new_feature_only")]

    fp = [(t["id"], items) for t in main
          for items in [plan_requirement(t["hint"])] if any(i.route == "E"
                                                            for i in items)]
    tp = [t["id"] for t in known_e
          if any(i.route == "E" for i in plan_requirement(t["hint"]))]
    miss = [t["id"] for t in known_e
            if not any(i.route == "E" for i in plan_requirement(t["hint"]))]
    # stress grafts: the E lives in the appended sentence
    s_miss = []
    for t in TASKS_STRESS:
        host_hint_len = len(t["hint"]) - len(
            [g for g in __import__("_eda_stress_build").GRAFTS
             if g["id"] == t["id"]][0]["hint_add"])
        add = t["hint"][host_hint_len:]
        if not any(i.route == "E" for i in plan_requirement(add)):
            s_miss.append(t["id"])
    if verbose:
        print(f"main batch ({len(main)}): misrouted to E -> "
              f"{[i for i, _ in fp] or 'none'}")
        for tid, items in fp:
            for it in items:
                if it.route == "E":
                    print(f"    {tid}: [{it.label}] <- {it.matched[:90]}")
        print(f"known SV-only set ({len(known_e)}): routed to E -> {len(tp)}, "
              f"missed -> {miss}")
        print(f"stress grafts (3): missed -> {s_miss or 'none'}")
    return {"false_positives": [i for i, _ in fp], "true_positives": tp,
            "misses": miss, "stress_misses": s_miss}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--requirement", default=None)
    a = ap.parse_args()
    if a.requirement:
        print(render_plan(plan_requirement(a.requirement)))
    else:
        audit(verbose=True)
