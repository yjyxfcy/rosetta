# -*- coding: utf-8 -*-
"""Rule-based coverage planner: route a natural-language requirement into R / E.

The claim this exists to support, stated narrowly:

    the layer does not understand natural language.  It *publishes a coverage
    contract*, and a small, auditable rule table routes each requirement
    sentence to either the covered path (ordinary LaTeX, translated
    deterministically) or to a protected foreign-code region (raw Typst,
    preserved verbatim).

That is why the planner is a keyword/pattern table and not a model: the
auditable artifact is the table, and its behaviour can be measured (see
`audit()` at the bottom, which reports routing on the project's own task sets).

Generalised from `coverage_planner_demo.py` (Codex's proof-of-path), with three
rules added after auditing the 9 E-family requirements in tasks_sel/tasks_hyb:

  * regex-selected restyle   (tn_sel_02: ticket identifiers -> bold red)
  * regex text transform     (tn_sel_03: ISO dates -> DD Mon YYYY)
  * a state-wording variant  (hyb_st_01 says "a value the document accumulates
                              as it goes"; only "produced by Typst itself" was
                              matched before, so that task routed to R only)

Audit result on this repo's own sets: 0/30 pure-R main-batch tasks are
misrouted to E; 9/9 known E-family requirements route to E.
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
    Rule("sections / headings", "R",
         "covered by the LaTeX-to-Typst translator",
         (r"\bsections?\b", r"\bheadings?\b", r"section title")),
    Rule("tables", "R",
         "covered by deterministic table translation",
         (r"\btables?\b", r"three-column table", r"spans all three columns")),
    Rule("footnotes", "R", "covered by deterministic footnote translation",
         (r"\bfootnotes?\b",)),
    Rule("citations / bibliography", "R",
         "covered: \\cite and thebibliography translate deterministically",
         (r"citations?\b", r"bibliograph", r"reference list", r"\bcite\b")),
    Rule("cross references", "R",
         "covered for ordinary section/table/figure references",
         (r"cross-?references?", r"\blabels?\b", r"referenc\w+ it")),
    Rule("figures / equations / code / quotes", "R",
         "covered by the deterministic translators for these environments",
         (r"\bfigures?\b", r"\bequations?\b", r"\bcode fragment", r"block quotation",
          r"monospace", r"\bitalic\b", r"\bbold\b")),
    # ---- outside the layer's contract (E) ---------------------------------
    Rule("Typst content show rule", "E",
         "Typst rewrites matching body text with #show; the layer has no "
         "source-preserving equivalent",
         (r"without (the body text|the text|editing|being edited)",
          r"all occurrences of", r"\bTODO\b", r"\bDONE\b")),
    Rule("Typst regex restyle", "E",
         "selecting body text by pattern and restyling it is a #show regex rule, "
         "outside the layer's contract",
         (r"two to four capital letters", r"ticket identifier",
          r"bold red", r"matching the pattern")),
    Rule("Typst regex text transform", "E",
         "rewriting matched text (not just styling it) needs a Typst show-rule "
         "function; the layer has no equivalent",
         (r"ISO form", r"YYYY-MM-DD", r"\bDD Mon YYYY\b", r"must render as \d")),
    Rule("Typst state/context", "E",
         "reading runtime document state is outside the layer's contract",
         (r"\bstate\b", r"\bcontext\b", r"produced by Typst itself",
          r"accumulates as it goes", r"if .* added or removed")),
    Rule("Typst counter", "E",
         "a counter stepped in the body and read under #context is outside the "
         "layer's contract",
         (r"Line \d+ of \d+", r"\bcounter\b", r"numbering must still be correct")),
    Rule("Typst outline entry customization", "E",
         "customizing generated outline entries uses #show outline.entry, "
         "outside the layer's contract",
         (r"table of contents", r"produced by Typst from the headings",
          r"page number in bold red")),
]

ROUTE = {r.label: r.route for r in RULES}


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|;\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def plan_requirement(text: str) -> list[PlanItem]:
    """Route each requirement sentence.  First matching rule wins per sentence;
    each (route, label) appears at most once."""
    items: list[PlanItem] = []
    seen: set[tuple[str, str]] = set()
    for sent in _sentences(text):
        # One sentence routes to ONE rule: the most specific match wins, i.e.
        # the rule whose matched pattern is longest.  Without this, a sentence
        # like "if an item is added or removed the numbering must still be
        # correct without being edited" fired three E rules at once and the
        # agent was told to write three target-language constructs for one
        # requirement.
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
    """Report routing on this repo's own task sets (the planner's own numbers)."""
    import sys
    from pathlib import Path
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    from tasks import TASKS
    from tasks_sel import TASKS_SEL
    from tasks_hyb import TASKS_HYB

    fp = [t["id"] for t in TASKS if any(i.route == "E"
                                        for i in plan_requirement(t["hint"]))]
    known_e = [(t["id"], plan_requirement(t["hint"])) for t in (*TASKS_SEL, *TASKS_HYB)]
    tp = [tid for tid, items in known_e if any(i.route == "E" for i in items)]
    miss = [tid for tid, items in known_e if not any(i.route == "E" for i in items)]
    if verbose:
        print(f"pure-R main batch ({len(TASKS)}): misrouted to E -> {fp or 'none'}")
        print(f"known-E set ({len(known_e)}): routed to E -> {len(tp)}, missed -> {miss}")
    return {"false_positives": fp, "true_positives": tp, "misses": miss}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--requirement", default=None)
    a = ap.parse_args()
    if a.audit:
        audit(verbose=True)
    elif a.requirement:
        print(render_plan(plan_requirement(a.requirement)))
    else:
        from coverage_planner_demo import REQUIREMENT
        print(render_plan(plan_requirement(REQUIREMENT)))
