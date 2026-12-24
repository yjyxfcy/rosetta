"""Bash → IR → Nushell compat layer IR types.

This mirrors the SQL layer's ``sql_to_ir.py -> Relation`` symmetry: bashlex AST
is walked into a list of recognized shell operations (the IR shell analogue of
the Relational IR), and ``ir_to_nu`` renders them to Nu 0.114.1.

Anything the walker cannot recognize exactly raises ``ConversionError``.
"""
from __future__ import annotations

import re
import threading


# The Bash/Nushell front end and generators keep per-conversion context in
# module-level variables. Public entry points share this reentrant lock so
# concurrent Harness sessions cannot overwrite one another's context.
CONVERSION_STATE_LOCK = threading.RLock()


class ConversionError(Exception):
    """The Bash construct is outside the compat layer's controlled subset."""


class Op:
    """One recognized operation; the shell-IR node (shell analogue of a
    relational operator in the SQL layer)."""

    __slots__ = ("op_type", "params")

    def __init__(self, op_type: str, **params):
        self.op_type = op_type
        self.params = params

    def __repr__(self):
        return f"Op({self.op_type}, {self.params})"


class Pipeline:
    """A recognized pipeline: an ordered list of Ops ending in how it prints."""

    __slots__ = ("ops",)

    def __init__(self, ops: list):
        self.ops = ops

    def __repr__(self):
        return f"Pipeline({self.ops!r})"


class Stmt:
    """A non-pipeline statement: assignment / echo / if / for / file op.

    One st_type is not a *translation*: ``passthrough`` holds a fragment of
    Nushell that no IR op denotes (a Nu-only value, a step outside the subset),
    carried as its own text in ``params["text"]``.  It is the reverse leg's
    counterpart of ``converter``'s ``# @NU-PASSTHROUGH`` block: the renderers
    hand it back in each language's own spelling (raw Nu for ``ir_to_nu``,
    marker comments for ``ir_to_bash``) and neither reads it, so it costs the
    fidelity contract nothing.  Where the ops *are* the meaning, this is the
    one node whose meaning is "this text, exactly".
    """

    __slots__ = ("st_type", "params", "body")

    def __init__(self, st_type: str, params: dict | None = None,
                 body: list | None = None):
        self.st_type = st_type
        self.params = params or {}
        self.body = body  # nested statement list for if/for bodies

    def __repr__(self):
        return f"Stmt({self.st_type}, {self.params})"


class Script:
    __slots__ = ("stmts",)

    def __init__(self, stmts: list):
        self.stmts = stmts

    def __repr__(self):
        return f"Script({self.stmts!r})"


def text_refs(text: str) -> list:
    """Split interpolated text into ``('lit', str)`` / ``('ref', name)`` /
    ``('arith', expr)`` parts.

    The IR carries one text spelling for both renderers: ``$var`` (and
    ``${var}``) are live references, ``$(( … ))`` is an arithmetic hole,
    everything else is literal.  A ``$`` that is not one of those is not
    representable in *both* languages at once — Bash cannot tell a literal
    ``$x`` from an expanding one once its quotes are gone (see
    ``bash_to_ir._echo_word_text``), so it is refused here rather than rendered
    as whichever the caller happens to mean.
    """
    out: list = []
    buf: list = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "$":
            if text.startswith("$((", i):
                depth = 0
                j = i + 3
                end = None
                while j < n:
                    if text[j] == "(":
                        depth += 1
                    elif text[j] == ")":
                        if depth:
                            depth -= 1
                        elif j + 1 < n and text[j + 1] == ")":
                            end = j + 2
                            break
                        else:
                            break
                    j += 1
                if end is None:
                    raise ConversionError(
                        f"unbalanced arithmetic hole in interpolated text: "
                        f"{text[i:i + 24]!r}")
                if buf:
                    out.append(("lit", "".join(buf)))
                    buf = []
                out.append(("arith", text[i + 3:end - 2]))
                i = end
                continue
            m = re.match(r"\$(?:\{(\w+)\}|(\w+))", text[i:])
            if m is None:
                raise ConversionError(
                    f"a literal `$` in interpolated text has no common Bash/"
                    f"Nushell spelling: {text[i:i + 20]!r}")
            if buf:
                out.append(("lit", "".join(buf)))
                buf = []
            out.append(("ref", m.group(1) or m.group(2)))
            i += m.end()
            continue
        buf.append(c)
        i += 1
    if buf:
        out.append(("lit", "".join(buf)))
    return out
