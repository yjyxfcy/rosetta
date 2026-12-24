# -*- coding: utf-8 -*-
"""The paired R x E task set (18 tasks) for the coverage-planner path.

R donors are chosen by MEASURED gap, not by structural completeness: every one
is a main-batch task where the bare-Typst agent genuinely underperforms and the
layer carries it.  "Genuinely" is audited per run, not read off the checklist --
an earlier pass called the citation misses a judge artefact and was wrong: the
bare runs contained no citation syntax at all (`@key=0 #cite(=0`).

  R donor   bare (main batch, v4-pro)   what bare actually did wrong
  P28       0/3                         wrote zero citations in any of 3 runs
  P24       0/3                         wrote zero citations in any of 3 runs
  P25       1/3                         two runs cite nothing
  P23       1/3                         citations short / no reference list
  P30       1/3                         no reference list; visual title
  P4        2/3 (+compile 1/3)          bibliography YAML parse failure
  P29       1/3 (+compile 1/3)          "reference equation without numbering"
  P2        1/3 (+compile 1/3)          wrote a URL as a label
  P16       2/3                         used *bold* where italic was required

E families are the ones whose Typst snippet is verified to (a) compile and
(b) actually fire on the rendered document.  Five of six are constructs an agent
can hand-write; the outline-entry one it cannot (measured 0/6), and that
asymmetry is deliberate: it is the moving-frontier case, where neither
condition reaches E and the honest result is "the layer does not rescue it".

CONSTRUCTION CONSTRAINT (learned the hard way): a Typst show rule only affects
content that FOLLOWS it, so every E snippet is spliced at the top of the
document -- in the LaTeX gold right after \\begin{document}, in the native gold
right after the leading #set block.  A rule placed after the body compiles and
does nothing.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from tasks import TASKS, checklist_for              # noqa: E402
from tasks_typst import NATIVE_TYPS                 # noqa: E402
from coverage_planner import plan_requirement, plan_json   # noqa: E402

_T = {t["id"]: t for t in TASKS}

# ---------------------------------------------------------------------------
# E materials -- each snippet verified to compile AND fire
# ---------------------------------------------------------------------------
E_MATERIALS: dict[str, dict] = {
    "show": {
        "can": True,
        "label": "Typst content show rule",
        "typst": '#show "TODO": "DONE"',
        "hint": ("In the final document every occurrence of the word TODO must "
                 "render as DONE, without the body text being edited to "
                 "achieve it."),
        "want": [r'#show\s+"TODO"'],
        "plain": [r"\bTODO\b"],          # the body must still contain TODO
    },
    "state": {
        "can": True,
        "label": "Typst state/context",
        "typst": ('#let seen = state("seen", ())\n'
                  '#let note(name) = {\n'
                  '  seen.update(s => s + (name,))\n'
                  '  context [Covered so far: #seen.get().join(", ").]\n'
                  '}'),
        "hint": ("Each top-level section must end with a recap line reading "
                 "\"Covered so far: \" followed by the names of the sections "
                 "covered so far, separated by \", \" and closed with a full "
                 "stop. The line must be produced from a value the document "
                 "accumulates as it goes; it must not be typed out."),
        "want": [r"\bstate\s*\(", r"\bcontext\b"],
        "plain": [],
    },
    "count": {
        "can": True,
        "label": "Typst counter",
        "typst": ('#let ln = counter("line")\n'
                  '#let mark() = {\n'
                  '  ln.step()\n'
                  '  context [Line #ln.get().first() of #ln.final().first(): ]\n'
                  '}'),
        "hint": ("Every listed item must be preceded by \"Line N of M: \", where "
                 "N is its position among the listed items and M is how many "
                 "listed items there are. If an item is added or removed the "
                 "numbering must still be correct without being edited."),
        "want": [r"\bcounter\s*\(", r"\bcontext\b"],
        "plain": [],
    },
    "restyle": {
        "can": True,
        "label": "Typst regex restyle",
        "typst": ('#show regex("[A-Z]{2,4}-\\\\d+"): '
                  'it => text(fill: red, weight: "bold")[#it]'),
        "hint": ("Every ticket identifier -- two to four capital letters, a "
                 "hyphen, and a number -- must render in bold red, without the "
                 "text being edited."),
        "want": [r"\bregex\s*\(", r"fill:\s*red"],
        "plain": [r"[A-Z]{2,4}-\d+"],
    },
    "dates": {
        "can": True,
        "label": "Typst regex text transform",
        "typst": ('#let _mon = ("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug",'
                  '"Sep","Oct","Nov","Dec")\n'
                  '#show regex("\\\\d{4}-\\\\d{2}-\\\\d{2}"): it => {\n'
                  '  let p = it.text.split("-")\n'
                  '  [#p.at(2).trim("0") #_mon.at(int(p.at(1)) - 1) #p.at(0)]\n'
                  '}'),
        "hint": ("Every date written in ISO form (YYYY-MM-DD) must render as "
                 "DD Mon YYYY, without the source text being edited."),
        "want": [r"\bregex\s*\(", r"split\s*\("],
        "plain": [r"\d{4}-\d{2}-\d{2}"],
    },
    "toc": {
        "can": False,        # measured: agents wrote the pre-0.13 API, 0/6
        "label": "Typst outline entry customization",
        "typst": ('#show outline.entry: it => {\n'
                  '  it.element.body\n'
                  '  [ --- ]\n'
                  '  context text(fill: red, weight: "bold")[\n'
                  '    #it.element.location().page()\n'
                  '  ]\n'
                  '}\n#outline()'),
        "hint": ("The document must open with a table of contents listing every "
                 "section; each entry must read the section title, a space, an "
                 "em dash, a space, then that section's page number in bold "
                 "red. The contents must be produced by Typst from the headings "
                 "themselves -- not typed out."),
        "want": [r"outline\.entry", r"\boutline\s*\("],
        "plain": [],
    },
}

# ---------------------------------------------------------------------------
# pairing: 9 R donors x 2 E families each = 18 tasks (every E family appears 3x)
# ---------------------------------------------------------------------------
PAIRS = [
    ("P28", "show"), ("P28", "state"),
    ("P24", "count"), ("P24", "toc"),
    ("P25", "restyle"), ("P25", "dates"),
    ("P23", "show"), ("P23", "count"),
    ("P4",  "state"), ("P4",  "toc"),
    ("P16", "restyle"), ("P16", "dates"),
    ("P30", "show"), ("P30", "toc"),
    ("P29", "state"), ("P29", "count"),
    ("P2",  "restyle"), ("P2", "dates"),
]


def _tex_with_e(full_tex: str, snippet: str) -> str:
    """E block right after \\begin{document} (show rules must precede content)."""
    block = ("% @TYPST-PASSTHROUGH\n"
             + "\n".join("% " + ln for ln in snippet.splitlines())
             + "\n% @END-TYPST-PASSTHROUGH\n")
    anchor = "\\begin{document}\n"
    return full_tex.replace(anchor, anchor + "\n" + block, 1)


# ---------------------------------------------------------------------------
# Marker injection
# ---------------------------------------------------------------------------
# The main-batch handouts are short stubs: most carry no sections, no list and
# none of the literal marks the text-rule E families act on.  An E that says
# "every occurrence of TODO must render as DONE" is unsatisfiable in a document
# with no TODO, and "each section ends with a recap" needs at least two
# sections.  So the marker material is injected into BOTH handouts and into the
# gold -- it is ordinary document content, and it is what makes the two
# requirements simultaneously well-posed.
MARK = {
    "show":    "TODO: verify the remaining items before release.",
    "restyle": "Ticket ENG-42 and OPS-1180 are still waiting on review.",
    "dates":   "The freeze starts on 2026-03-14.",
}
_LIST_TEX = ("\\begin{itemize}\n"
             "  \\item Schema version bumped to 14.\n"
             "  \\item Backfill job completed in six minutes.\n"
             "  \\item Index rebuild finished without errors.\n"
             "\\end{itemize}\n")
_LIST_TYP = ("- Schema version bumped to 14.\n"
             "- Backfill job completed in six minutes.\n"
             "- Index rebuild finished without errors.\n")
_SECTIONS_TEX = ("\\section{Notes}\n\nThis section records the outstanding work.\n\n"
                 "\\section{Summary}\n\nA short summary closes the document.\n")
_SECTIONS_TYP = "== Notes\n\nThis section records the outstanding work.\n\n== Summary\n\nA short summary closes the document.\n"

_NEEDS_SECTIONS = {"toc", "state"}
_NEEDS_LIST = {"count"}


def _extra_tex(e_key: str, have_sections: int):
    parts = []
    if e_key in _NEEDS_SECTIONS and have_sections < 2:
        parts.append(_SECTIONS_TEX)
    if e_key in _NEEDS_LIST:
        parts.append(_LIST_TEX)
    if e_key in MARK:
        parts.append(MARK[e_key] + "\n")
    return "\n".join(parts)


def _extra_typ(e_key: str, have_sections: int):
    parts = []
    if e_key in _NEEDS_SECTIONS and have_sections < 2:
        parts.append(_SECTIONS_TYP)
    if e_key in _NEEDS_LIST:
        parts.append(_LIST_TYP)
    if e_key in MARK:
        parts.append(MARK[e_key] + "\n")
    return "\n".join(parts)


def _inject_tex(tex: str, e_key: str) -> str:
    extra = _extra_tex(e_key, tex.count("\\section{"))
    if not extra:
        return tex
    return tex.replace("\\end{document}", "\n" + extra + "\n\\end{document}", 1)


def _inject_typ(typ: str, e_key: str) -> str:
    if not typ:
        return typ
    extra = _extra_typ(e_key, typ.count("== "))
    return typ.rstrip() + "\n\n" + extra if extra else typ


def build() -> list[dict]:
    out = []
    for r_id, e_key in PAIRS:
        r = _T[r_id]
        e = E_MATERIALS[e_key]
        tid = f"cov_{r_id.lower()}_{e_key}"
        out.append({
            "id": tid,
            "r_id": r_id,
            "e_key": e_key,
            "e_can": e["can"],
            "name": f"{r.get('name', r_id)} + {e['label']}",
            "hint": r["hint"].rstrip() + "\n\n" + e["hint"],
            "partial_tex": _inject_tex(r["partial"], e_key),
            "partial_typ": _inject_typ(NATIVE_TYPS.get(r_id, ""), e_key),
            "full_tex": _inject_tex(r["full"], e_key),
            "gold_compat_tex": _tex_with_e(_inject_tex(r["full"], e_key), e["typst"]),
            "e_snippet": e["typst"],
            "e_want": e["want"],
            "e_plain": e["plain"],
            "r_items": checklist_for(r, "typst"),
        })
    return out


TASKS_COV = build()
TASKS_COV_BY_ID = {t["id"]: t for t in TASKS_COV}


def attach_plans() -> None:
    """Fill each task's coverage plan from the planner (mutates TASKS_COV)."""
    for t in TASKS_COV:
        t["plan"] = plan_json(plan_requirement(t["hint"]))


attach_plans()


if __name__ == "__main__":
    attach_plans()
    print(f"{len(TASKS_COV)} tasks")
    for t in TASKS_COV:
        es = [i["label"] for i in t["plan"] if i["route"] == "E"]
        print(f"  {t['id']:18s} R={t['r_id']:4s} E={t['e_key']:8s} "
              f"can={str(t['e_can']):5s} plan_E={es or '<<< 规划器没识别出 E'}")
