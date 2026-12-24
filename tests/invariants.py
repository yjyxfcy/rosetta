"""Invariant checks for the LaTeX/Typst pipeline.

Every defect this project has shipped was *silent*: the delivered Typst
compiled, so nothing complained, while a value, a symbol or a stretch of prose
was different.  One-at-a-time bug reports cannot keep up with that class of
failure, so this module states the properties a delivery must always have and
lets the corpus drive them.

The checks deliberately describe *invariants*, not implementations: they say
nothing about which engine ran or how the translation is spelled, only that the
delivered artifact still means what the source said.
"""

from __future__ import annotations

import re

# A LaTeX control sequence.  Typst has no such form, so one surviving in the
# output means the construct was never translated.
_LATEX_COMMAND = re.compile(r"\\[a-zA-Z]{2,}")

# A converter's own diagnostic text must never reach an artifact.
_ERROR_MARKERS = ("LaTeX Error", "! Undefined control sequence", "! Missing")

_CJK = re.compile(r"[\u4e00-\u9fff]")


def _without_typst_strings(text: str) -> str:
    """``text`` with the contents of Typst string literals blanked out.

    Punctuation inside a string is data (`mat(delim: "(")`), not structure, so
    counting it as a bracket would report a false imbalance.
    """
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', text)


def violations(latex: str, typst: str) -> list[str]:
    """Every invariant this delivery breaks, as short stable codes.

    An empty list means the delivery passed every check.  A non-empty list is a
    defect in the layer, not in the caller: each code names a way the artifact
    can differ from the source.
    """
    problems: list[str] = []

    leaked = sorted({m.group(0) for m in _LATEX_COMMAND.finditer(typst)})
    if leaked:
        problems.append("latex-leak:" + ",".join(leaked[:5]))

    for marker in _ERROR_MARKERS:
        if marker in typst:
            problems.append("error-text:" + marker)

    # A number the source wrote as one token must stay one token.  `33` split
    # into `3 3` is read by Typst as 3 times 3.
    collapsed = re.sub(r"\s+", " ", typst.replace("$", ""))
    for run in re.findall(r"\d{2,}", latex):
        if run not in collapsed and " ".join(run) in collapsed:
            problems.append("digit-split:" + run)

    # Prose must survive, in order.  A dropped character changes the meaning of
    # a sentence just as surely as a dropped symbol changes a formula.
    source_cjk = "".join(_CJK.findall(latex))
    if source_cjk:
        output_cjk = "".join(_CJK.findall(typst))
        cursor = 0
        for char in source_cjk:
            found = output_cjk.find(char, cursor)
            if found < 0:
                problems.append("cjk-lost:" + char)
                break
            cursor = found + 1

    # Structure stays balanced.  An odd number of bars means half of an
    # absolute value is gone, which still often compiles.
    body = _without_typst_strings(typst.replace("$", ""))
    if body.count("|") % 2:
        problems.append("bar-parity")
    for opener, closer in (("(", ")"), ("[", "]")):
        if body.count(opener) != body.count(closer):
            problems.append(f"unbalanced:{opener}{closer}")
    if typst.count("$") % 2:
        problems.append("unbalanced:$")

    return problems
