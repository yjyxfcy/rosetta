"""Bash integer arithmetic (``$(( … ))``) → canonical form → Nushell expression.

Bash has no AST for arithmetic we can borrow (bashlex refuses ``$(( … ))``
outright), so the tiny expression language in the common course shapes is parsed
here: ``+ - * /`` with unary minus, parentheses, integer literals and variable
references.  A fully parenthesized, whitespace-free text is the IR's canonical
spelling — it is valid Bash arithmetic as it stands, so ``ir_to_bash`` writes it
back inside ``$(( … ))``, and ``ir_to_nu`` renders it as a Nushell expression.

The fidelity choices:

* ``/`` is *integer* division in Bash (it truncates toward zero).  Nu's ``/``
  yields a float, so a division node is rendered with an explicit
  ``| into int``; ``(0 - 7) / 2`` becomes ``-3``, exactly as Bash computes it.
* ``%`` is **refused**: Nu's ``mod`` truncates toward negative infinity while
  Bash's remainder truncates toward zero (``-7 % 2`` is ``-1`` in Bash), and the
  only faithful Nu spelling duplicates both operands.  A construct that cannot
  be carried exactly is refused by name rather than approximated.
* A leading-zero literal (``010``) is refused: Bash reads it as octal.
* Comparisons, ``++``/``--``, assignment operators, bitwise operators and
  ``**`` are refused — the counter-loop shapes this supports never need them.
"""
from __future__ import annotations

from .ir import ConversionError

_NUM = "0123456789"
# A Bash function's `$N` becomes a named Nushell `def` parameter.
_ARG_PREFIX = "__rosetta_arg"
_IDENT_START = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_"
_IDENT_REST = _IDENT_START + _NUM


class _Err(ConversionError):
    pass


def _tokenize(text: str, nu: bool = False) -> list:
    """``(kind, value)`` tokens: num | var | op | pipe-word."""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c in _NUM:
            j = i
            while j < n and text[j] in _NUM:
                j += 1
            lit = text[i:j]
            if len(lit) > 1 and lit[0] == "0":
                raise _Err(
                    f"arithmetic literal {lit!r} is octal in Bash; the subset "
                    f"has no octal rendering")
            out.append(("num", lit))
            i = j
            continue
        if c == "$" and nu:
            j = i + 1
            if j < n and text[j] in _IDENT_START:
                j += 1
                while j < n and text[j] in _IDENT_REST:
                    j += 1
                out.append(("var", text[i + 1:j]))
                i = j
                continue
            raise _Err(f"unexpected `$` in arithmetic expression {text!r}")
        if c == "$" and not nu:
            # a function's positional parameter: `$(( $1 + $2 ))`.  The IR names
            # it after the def parameter the renderer will use.
            j = i + 1
            while j < n and text[j] in _NUM:
                j += 1
            if j == i + 1:
                raise _Err(f"unexpected `$` in arithmetic expression {text!r}")
            out.append(("var", _ARG_PREFIX + text[i + 1:j]))
            i = j
            continue
        if c in _IDENT_START:
            j = i + 1
            while j < n and text[j] in _IDENT_REST:
                j += 1
            word = text[i:j]
            if nu and word in ("into", "int"):
                out.append(("word", word))
                i = j
                continue
            out.append(("var", word))
            i = j
            continue
        if c in "+-*/()":
            out.append(("op", c))
            i += 1
            continue
        if c == "%":
            raise _Err(
                "the `%` (remainder) operator has no exact Nushell spelling "
                "(Bash truncates toward zero, Nu's `mod` toward negative "
                "infinity); compute it as `a - (a / b) * b` in an assignment")
        if nu and c == "|":
            out.append(("op", "|"))
            i += 1
            continue
        raise _Err(f"unsupported character {c!r} in arithmetic expression "
                   f"{text!r}")
    if not out:
        raise _Err("empty arithmetic expression")
    return out


class _Parser:
    """Recursive descent: expr := term (('+'|'-') term)*, term := unary
    (('*'|'/') unary)*, unary := '-' unary | atom, atom := num | var | '(' expr ')'."""

    def __init__(self, toks: list):
        self.toks = toks
        self.i = 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self):
        node = self.expr()
        self._skip_pipe()
        if self.i != len(self.toks):
            raise _Err(f"trailing tokens in arithmetic expression: "
                       f"{self.toks[self.i:]!r}")
        return node

    def _skip_pipe(self):
        """Consume the ``| into int`` the renderer puts after a division."""
        if self.peek() == ("op", "|"):
            self.take()
            if self.take()[1] != "into" or self.take()[1] != "int":
                raise _Err("only `| into int` may follow a division expression")

    def expr(self):
        node = self.term()
        while self.peek()[1] in ("+", "-") and self.peek()[0] == "op":
            op = self.take()[1]
            node = ("bin", op, node, self.term())
        return node

    def term(self):
        node = self.unary()
        while self.peek()[1] in ("*", "/") and self.peek()[0] == "op":
            op = self.take()[1]
            node = ("bin", op, node, self.unary())
        return node

    def unary(self):
        if self.peek() == ("op", "-"):
            self.take()
            return ("neg", self.unary())
        return self.atom()

    def atom(self):
        kind, value = self.take()
        if kind == "num":
            return ("num", value)
        if kind == "var":
            return ("var", value)
        if (kind, value) == ("op", "("):
            node = self.expr()
            self._skip_pipe()
            if self.take() != ("op", ")"):
                raise _Err("unbalanced parentheses in arithmetic expression")
            return node
        raise _Err(f"unexpected token {value!r} in arithmetic expression")


def _parse(text: str, nu: bool = False):
    return _Parser(_tokenize(text, nu=nu)).parse()


def canonical(text: str, nu: bool = False) -> str:
    """The IR's canonical spelling of an arithmetic expression."""
    return _emit_bash(_parse(text, nu=nu))


def _emit_bash(node, argmap=None) -> str:
    argmap = argmap or {}
    kind = node[0]
    if kind == "num":
        return node[1]
    if kind == "var":
        return argmap.get(node[1], node[1])
    if kind == "neg":
        return "(0-" + _emit_bash(node[1], argmap) + ")"
    return ("(" + _emit_bash(node[2], argmap) + node[1]
            + _emit_bash(node[3], argmap) + ")")


def to_bash(canon: str, argmap: dict | None = None) -> str:
    """Canonical text as valid Bash arithmetic (it already is; re-checked).

    ``argmap`` maps IR variable names back to the Bash spelling a function body
    needs: ``__rosetta_arg1`` → ``$1``.
    """
    return _emit_bash(_parse(canon), argmap or {})


def arg_name(index: int) -> str:
    """The IR/def parameter name for a function's ``$index``."""
    return _ARG_PREFIX + str(index)


def to_nu(canon: str, coerce: frozenset = frozenset()) -> str:
    """Canonical text as a Nushell integer expression.

    ``coerce`` names variables whose Bash value is a *string* (a `read` loop's
    variables).  Bash arithmetic parses such a value as a number (a non-numeric
    one is 0); Nu would reject an int/string operation, so those references are
    rendered with an explicit numeric coercion.  The IR itself keeps the plain
    variable, so the reverse leg maps the coercion away again.
    """
    return _emit_nu(_parse(canon), coerce)


def _emit_nu(node, coerce: frozenset = frozenset()) -> str:
    kind = node[0]
    if kind == "num":
        return node[1]
    if kind == "var":
        name = node[1]
        if name in coerce:
            return f"(try {{(${name} | into int)}} catch {{0}})"
        return "$" + name
    if kind == "neg":
        return "(0 - " + _emit_nu(node[1], coerce) + ")"
    op = node[1]
    left, right = _emit_nu(node[2], coerce), _emit_nu(node[3], coerce)
    if op == "/":
        # Bash integer division truncates toward zero; Nu's `/` is float.
        return f"(({left} / {right}) | into int)"
    return f"({left} {op} {right})"
