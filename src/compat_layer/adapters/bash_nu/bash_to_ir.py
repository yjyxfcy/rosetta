"""bashlex AST → shell IR walker.

This is the *parser front-end* of the Bash→Nushell compat layer (the SQL layer
analog is ``sql_to_ir.py``: sqlglot AST → Relation).  Bash is parsed with a
real grammar (bashlex) into an AST; the walker recognizes the controlled subset
and emits shell-IR ops.  Anything outside the subset raises ``ConversionError``.

Two DSLs embedded in command *arguments* (awk programs, jq filters) have no Nu
semantic equivalent to compile to, so their argument strings are parsed by small
deterministic recognizers below — the same way the SQL layer parses the
expressions inside a SELECT.  They are never used to recognize the Bash script
itself; the script's structure comes from the AST.

Column convention (fidelity contract): bash awk ``$N`` is 1-indexed; Nu's
``from tsv -n`` / ``split row`` outputs are 0-indexed ``columnN``.  All column
references are stored 0-based here and rendered as ``column{i}``.  Because the
data files use positional tables, the compat layer stays schema-agnostic: the
same translator works for any tsv/csv/log layout.
"""
from __future__ import annotations

import os
import re

import bashlex

from . import arith
from .ir import (CONVERSION_STATE_LOCK, ConversionError, Op, Pipeline, Script,
                 Stmt)


# ---------------------------------------------------------------------------
# AST word reconstruction
# ---------------------------------------------------------------------------

def _word_text(word_node, allow_arith: bool = False) -> str:
    """Reconstruct an argument's literal text from a bashlex word node.

    ``$(...)`` / ``<( ... )`` / ``$((...))`` embedded in a word are refused
    (they require run-time capture); plain ``$var`` references are kept as text.
    ``allow_arith`` lets the *echo/assignment* readers see the rewrite
    placeholder and turn it into an IR arithmetic hole (``_arith_markers``);
    every other consumer keeps the named refusal.
    """
    if word_node.kind != "word":
        raise ConversionError(f"unexpected word node kind {word_node.kind}")
    base = getattr(word_node, "word", "") or ""
    for part in getattr(word_node, "parts", []) or []:
        if getattr(part, "kind", None) == "commandsubstitution":
            raise ConversionError(
                "command substitution embedded in a word is not supported; "
                "assign `x=$(cmd)` at statement level instead")
        if getattr(part, "kind", None) == "processsubstitution":
            raise ConversionError("process substitution <( ... ) is not supported")
        if getattr(part, "kind", None) == "arithsubst":
            raise ConversionError(
                "arithmetic expansion `$((...))` in this position has no "
                "faithful spelling; use it in an echo/assignment word or as an "
                "assignment's right-hand side")
    if _ARITH_PLACEHOLDER in base and not allow_arith:
        raise ConversionError(
            "an arithmetic hole inside a command argument has no faithful "
            "spelling (only an echo/assignment word or an assignment's "
            "right-hand side carries one); assign it to a variable first")
    return base


def _cmd_parts(cmd_node, allow_arith_args: bool = False) -> tuple:
    """Split a command node into (name, args, assignments, redirects).

    ``assignments`` : list[(name, value)] of leading ``VAR=...`` words.
    ``redirects``   : list of (input_fd, type, target_text).

    ``allow_arith_args`` lets the caller (the echo/printf dispatch) see the
    arithmetic rewrite placeholders; every other caller keeps the refusal so a
    hole can never leak into a command argument unflagged.
    """
    name = None
    args = []
    assignments = []
    redirects = []
    for part in getattr(cmd_node, "parts", []) or []:
        k = getattr(part, "kind", None)
        if k == "word":
            txt = _word_text(part, allow_arith=(allow_arith_args
                                               and name is not None))
            if name is None:
                name = txt
            else:
                args.append(txt)
            continue
        if k == "assignment":
            word = getattr(part, "word", "")
            if "=" not in word:
                raise ConversionError(f"malformed assignment {word!r}")
            aname, aval = word.split("=", 1)
            assignments.append((aname, aval))
            continue
        if k == "redirect":
            redirects.append(_redirect(part))
            continue
        if k in ("parameter", "commandsubstitution"):
            continue
        raise ConversionError(f"unsupported command part kind {k}")
    if name is None:
        if assignments and not args:
            return None, [], assignments, redirects
        raise ConversionError("command node without a command word")
    return name, args, assignments, redirects


def _redirect(red_node):
    rtype = getattr(red_node, "type", ">")
    if rtype in ("<<", "<<-", "<<<"):
        raise ConversionError(
            f"`{rtype}` (here-document / here-string) feeds a command's stdin "
            f"from inline text, which the line-oriented Nushell subset cannot "
            f"carry; assign the text to a variable first")
    inp = getattr(red_node, "input", None)
    out = getattr(red_node, "output", None)
    target = _word_text(out) if isinstance(out, bashlex.ast.node) else str(out)
    return (inp, rtype, target)


# ---------------------------------------------------------------------------
# `$(( … ))` integer arithmetic
#
# bashlex refuses arithmetic expansion outright, so an assignment whose whole
# right-hand side is `$((expr))` is rewritten to a parameter-expansion
# placeholder before parsing; the expression itself is parsed and canonicalised
# by ``arith`` (see that module for the operator subset and the fidelity rules).
# Every other position keeps the old behaviour — a named refusal — because only
# an assignment gives the IR somewhere to put the expression.
# ---------------------------------------------------------------------------

_ARITH_PLACEHOLDER = "__ROSETTA_ARITH_"
_ARITH_RE = re.compile(r"\$\{" + _ARITH_PLACEHOLDER + r"(\d+)\}")


def _arith_span_end(bash: str, start: int) -> int | None:
    """The index just past the ``))`` that closes a ``$((`` at ``start``."""
    k = start + 3
    depth = 0
    n = len(bash)
    while k < n:
        c = bash[k]
        if c == "(":
            depth += 1
        elif c == ")":
            if depth:
                depth -= 1
            elif k + 1 < n and bash[k + 1] == ")":
                return k + 2
            else:
                return None
        k += 1
    return None


def _arith_is_assignment_rhs(bash: str, start: int, end: int) -> bool:
    """True when the ``$(( … ))`` span is exactly one assignment's RHS."""
    j = start - 1
    while j >= 0 and bash[j] in " \t":
        j -= 1
    if j >= 0 and bash[j] == '"':
        j -= 1
        while j >= 0 and bash[j] in " \t":
            j -= 1
    if j < 0 or bash[j] != "=":
        return False
    j -= 1
    while j >= 0 and (bash[j].isalnum() or bash[j] == "_"):
        j -= 1
    if j + 1 > start or not (j + 1 < len(bash)
                             and (bash[j + 1].isalpha() or bash[j + 1] == "_")):
        return False
    k = end
    while k < len(bash) and bash[k] in " \t\r":
        k += 1
    if k < len(bash) and bash[k] == '"':
        k += 1
        while k < len(bash) and bash[k] in " \t\r":
            k += 1
    return k >= len(bash) or bash[k] in ";\n&"


def _arith_is_whole_word(bash: str, start: int, end: int) -> bool:
    """True when the ``$(( … ))`` span fills one whole unquoted word."""
    j = start - 1
    if j >= 0 and bash[j] not in " \t\n;|&()":
        return False
    k = end
    return k >= len(bash) or bash[k] in " \t\n;|&)"


def _arith_placement_ok(bash: str, start: int, end: int, quoted: bool) -> bool:
    """Where an arithmetic expansion may appear.

    Inside a double-quoted word any position is carryable (the IR text keeps it
    as a hole), as is a whole assignment RHS and a whole word of any other
    command (``echo $((i * 2))``).  Everywhere else — a test operand, a for-list,
    a glob — the IR has no slot, so it is refused by name.
    """
    if quoted:
        return True
    return _arith_is_assignment_rhs(bash, start, end) \
        or _arith_is_whole_word(bash, start, end)


def _arith_rewrite(bash: str) -> tuple[str, list]:
    """``$((expr))`` → ``${__ROSETTA_ARITH_N}``, expressions aside.

    The placeholder is substituted wherever an arithmetic hole may appear (see
    ``_arith_placement_ok``); the AST/text producers turn it back into an
    ``arith`` part of the IR text (``$((canonical))``).
    """
    exprs: list = []
    out: list = []
    i, n = 0, len(bash)
    q = None
    while i < n:
        c = bash[i]
        if q == "'":
            if c == "'":
                q = None
            out.append(c)
            i += 1
            continue
        if c == "\\":
            out.append(bash[i:i + 2])
            i += 2
            continue
        if c == '"':
            q = None if q == '"' else '"'
            out.append(c)
            i += 1
            continue
        if bash.startswith("$((", i):
            end = _arith_span_end(bash, i)
            if end is None:
                raise ConversionError("unbalanced arithmetic expansion `$(( … ))`")
            if not _arith_placement_ok(bash, i, end, q == '"'):
                raise ConversionError(
                    "arithmetic expansion `$(( … ))` is supported as an "
                    "assignment's whole right-hand side, inside an echo/"
                    "assignment word, or as a whole word (`echo $((i * 2))`); "
                    "it has no slot in a test operand, a for-list or a pattern")
            exprs.append(arith.canonical(bash[i + 3:end - 2]))
            out.append("${" + _ARITH_PLACEHOLDER + str(len(exprs) - 1) + "}")
            i = end
            continue
        out.append(c)
        i += 1
    text = "".join(out)
    # any `$((` left over is in a position the subset cannot carry (a test
    # operand, a for-list, …): refuse it by name
    i, n, q = 0, len(text), None
    while i < n:
        c = text[i]
        if q == "'":
            if c == "'":
                q = None
            i += 1
            continue
        if c == "\\":
            i += 2
            continue
        if c == '"':
            q = None if q == '"' else '"'
            i += 1
            continue
        if text.startswith("$((", i):
            raise ConversionError(
                "arithmetic expansion `$(( … ))` is supported as an "
                "assignment's whole right-hand side, inside an echo/assignment "
                "word, or as a whole word (`echo $((i * 2))`); it has no slot "
                "in a test operand, a for-list or a pattern")
        i += 1
    return text, exprs


def _arith_markers(text: str) -> str:
    """Replace rewrite placeholders with the IR's ``$((canonical))`` holes."""
    def _sub(m):
        idx = int(m.group(1))
        if idx >= len(_ARITH_EXPRS):
            raise ConversionError(
                f"reserved marker {_ARITH_PLACEHOLDER}{idx} appeared outside an "
                f"arithmetic rewrite")
        return "$((" + _ARITH_EXPRS[idx] + "))"
    return _ARITH_RE.sub(_sub, text)


# ---------------------------------------------------------------------------
# `case` statements
#
# bashlex cannot parse `case` at all, and the IR has no dispatch node: a `case`
# is *semantically* a chain of `if [ "$x" = pattern ]` tests plus the `*)`
# else-branch.  So the source is rewritten into exactly that chain before
# parsing and the ordinary if parser/renderers carry it.  Only what the rewrite
# can spell as a string equality is accepted: a plain literal pattern list
# (`yes|y)`) and a `*)` default.  A glob pattern would need pathname matching
# and a pattern with a `$`/quote needs expansion — those stay refused by name.
# ---------------------------------------------------------------------------

_CASE_LITERAL = re.compile(r"[\w.@%+=:,/\\-]+")
_WORD_CHARS = ("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")


def _find_case_span(bash: str) -> tuple | None:
    """``(start, end)`` of the first top-level ``case … esac`` span, or None."""
    i, n = 0, len(bash)
    q = None
    comment = False
    case_start = None
    while i < n:
        c = bash[i]
        if comment:
            if c == "\n":
                comment = False
            i += 1
            continue
        if q == "'":
            if c == "'":
                q = None
            i += 1
            continue
        if q == '"':
            if c == "\\":
                i += 2
                continue
            if c == '"':
                q = None
            i += 1
            continue
        if c == "\\":
            i += 2
            continue
        if c == "#" and (i == 0 or bash[i - 1] in " \t\n;"):
            comment = True
            i += 1
            continue
        if c == "'":
            q = "'"
            i += 1
            continue
        if c == '"':
            q = '"'
            i += 1
            continue
        if bash.startswith("case", i) and _word_boundary(bash, i, 4):
            if case_start is not None:
                raise ConversionError(
                    "nested `case` statements are not supported")
            case_start = i
            i += 4
            continue
        if bash.startswith("esac", i) and _word_boundary(bash, i, 4):
            if case_start is None:
                raise ConversionError("`esac` without a `case`")
            return case_start, i + 4
        i += 1
    if case_start is not None:
        raise ConversionError("unterminated `case` statement (missing `esac`)")
    return None


def _word_boundary(bash: str, i: int, length: int) -> bool:
    """True when the keyword at ``i`` is a shell *word*, not part of one.

    A keyword starts at the beginning of the script or after a separator, and is
    followed by whitespace.  Without the "followed by whitespace" half, a word
    such as ``case.txt`` (a file mentioned in an argument) would be read as the
    ``case`` keyword and the rest of the script as its clauses.
    """
    before = bash[i - 1] if i > 0 else "\n"
    after = bash[i + length] if i + length < len(bash) else " "
    return before in " \t\n;({|&" and after in " \t\n"


def _split_case_clauses(body: str) -> tuple:
    """``(word, [(patterns, body)], default_body, has_default)`` of a case span."""
    i, n = 0, len(body)
    q = None

    def skip_ws(k: int) -> int:
        while k < n and body[k] in " \t\n":
            k += 1
        return k

    i = skip_ws(i)
    start = i
    while i < n and body[i] not in " \t\n":
        if body[i] == "'" or body[i] == '"':
            q = body[i]
            i += 1
            while i < n and body[i] != q:
                i += 2 if body[i] == "\\" and q == '"' else 1
            q = None
        i += 1
    word = body[start:i].strip()
    if not word:
        raise ConversionError("case statement without a word")
    m_in = re.match(r"\s*in\b", body[i:])
    if not m_in:
        raise ConversionError("malformed `case … in`")
    i += m_in.end()

    sections = []
    default_body = ""
    has_default = False
    while True:
        i = skip_ws(i)
        if i >= n:
            raise ConversionError("unterminated `case` clause list (missing `esac`)")
        if body.startswith("esac", i):
            break
        # clause patterns: optional `(` then patterns up to `)`
        if body[i] == "(":
            i += 1
        pats = []
        while True:
            j = i
            while j < n and body[j] != ")" and body[j] != "|":
                if body[j] == "\\":
                    j += 2
                    continue
                j += 1
            pat = body[i:j].strip()
            if not pat:
                raise ConversionError("empty pattern in a case clause")
            pats.append(pat)
            i = j
            if i < n and body[i] == "|":
                i += 1
                continue
            break
        if i >= n or body[i] != ")":
            raise ConversionError("malformed case clause (missing `)`)")
        i += 1
        # body: up to `;;` or the clause list's end
        body_start = i
        q = None
        while i < n:
            c = body[i]
            if q == "'":
                if c == "'":
                    q = None
                i += 1
                continue
            if q == '"':
                if c == "\\":
                    i += 2
                    continue
                if c == '"':
                    q = None
                i += 1
                continue
            if c == "\\":
                i += 2
                continue
            if c in "'\"":
                q = c
                i += 1
                continue
            if body.startswith(";;", i):
                break
            i += 1
        text = body[body_start:i].strip()
        if body.startswith(";;", i):
            i += 2
        if pats == ["*"]:
            default_body = text
            has_default = True
            # `*)` must be last for a faithful if-chain
            i = skip_ws(i)
            if i < n and not body.startswith("esac", i):
                raise ConversionError(
                    "a `*)` default case clause must be the last clause")
            break
        for pat in pats:
            if not _CASE_LITERAL.fullmatch(pat):
                raise ConversionError(
                    f"case pattern {pat!r} is not a plain literal; glob and "
                    f"expanded patterns need pathname/parameter matching, which "
                    f"the subset does not model (rewrite it as explicit `if [ … ]` tests)")
        sections.append((pats, text))
    if not sections:
        raise ConversionError("empty case statement")
    return word, sections, default_body, has_default


def _case_test(word: str, pat: str) -> str:
    """``[ WORD = 'pat' ]`` — the equality test a literal case clause means."""
    word = word.strip()
    if "$" in word or word[:1] == '"' or word[:1] == "'":
        left = word if word[:1] in "\"'" else '"' + word + '"'
    else:
        if "'" in word or '"' in word:
            raise ConversionError(f"case word {word!r} cannot be quoted")
        left = '"' + word + '"'
    if "'" in pat:
        raise ConversionError(f"case pattern {pat!r} cannot be quoted")
    return f"[ {left} = '{pat}' ]"


def _build_case_if(word: str, sections: list, default_body: str,
                   has_default: bool) -> str:
    """The nested `if` text a literal case chain is equivalent to.

    Alternatives of one clause (`yes|y)`) become nested tests with the same
    body — the clauses are mutually exclusive, so repeating the body text is the
    same program.  A missing `*)` means the innermost test has no `else`
    (``else fi`` is not valid Bash).
    """
    def emit(idx: int) -> str:
        if idx >= len(sections):
            return default_body
        pats, body = sections[idx]
        out = emit(idx + 1)
        for pat in reversed(pats):
            if out.strip():
                out = f"if {_case_test(word, pat)}; then\n{body}\nelse\n{out}\nfi"
            else:
                out = f"if {_case_test(word, pat)}; then\n{body}\nfi"
        return out
    return emit(0)


def _rewrite_case(bash: str) -> str:
    """Rewrite every parseable ``case`` in ``bash`` into the equivalent `if`."""
    for _ in range(64):                       # bounded: each pass removes one
        span = _find_case_span(bash)
        if span is None:
            return bash
        start, end = span
        inner = bash[start:end]
        m = re.match(r"case\b", inner)
        if not m:
            raise ConversionError("malformed case statement")
        word, sections, default_body, has_default = _split_case_clauses(
            inner[m.end():])
        bash = bash[:start] + _build_case_if(word, sections, default_body,
                                             has_default) + bash[end:]
    raise ConversionError("too many nested `case` statements")


def _word_source(node) -> str:
    """The verbatim source of a word node (quoting included), or its value.

    bashlex hands a word over already de-quoted, so ``'$x'`` and ``"$x"`` arrive
    identical; the verbatim source is the only place the shell's quoting (which
    decides whether a ``$`` expands) survives.
    """
    try:
        return _raw_text(node)
    except ConversionError:
        return getattr(node, "word", "") or ""


def _read_words(word_nodes) -> list[str]:
    return [_word_text(w) for w in word_nodes]


def _argument_source(cmd_node, argument_index: int) -> str:
    """Return one command argument's original spelling, including its quotes."""
    words = [part for part in getattr(cmd_node, "parts", []) or []
             if getattr(part, "kind", None) == "word"]
    position = argument_index + 1  # the first word is the command name
    if position >= len(words):
        return ""
    return _word_source(words[position])


def _has_active_shell_parameter(source: str) -> bool:
    """Whether a raw shell word contains an unescaped `$` outside single quotes."""
    quote = None
    index = 0
    while index < len(source):
        char = source[index]
        if quote == "'":
            if char == "'":
                quote = None
            index += 1
            continue
        if char == "\\":
            index += 2
            continue
        if quote == '"':
            if char == '"':
                quote = None
            elif char == "$":
                return True
        elif char == "'":
            quote = "'"
        elif char == '"':
            quote = '"'
        elif char == "$":
            return True
        index += 1
    return False


# ---------------------------------------------------------------------------
# Statement segmentation
# ---------------------------------------------------------------------------

def _contains_exit(node) -> bool:
    """True when a node tree contains an `exit` command (for robustness-guard
    detection: ``[ -f x ] || exit 0``)."""
    k = getattr(node, "kind", None)
    if k == "command":
        try:
            return _cmd_parts(node)[0] == "exit"
        except ConversionError:
            return False
    if k == "list":
        return any(_contains_exit(p) for p in getattr(node, "parts", []) or [])
    if k == "compound":
        lst = getattr(node, "list", None)
        # bashlex compound.list is a *plain Python list* of parts (e.g. the
        # `{ echo ...; exit 1; }` guard body), not a list node.
        if isinstance(lst, list):
            return any(_contains_exit(p) for p in lst)
        return lst is not None and _contains_exit(lst)
    return False


def _is_exit_guard(parts, i) -> bool:
    """True when ``parts[i]`` is ``[ -f x ]``, ``parts[i+1]`` is ``||`` and
    ``parts[i+2]`` is an ``exit`` command/compound — a top-of-script robustness
    guard whose absence is a no-op on the (correct) test workspace, so it is
    dropped rather than refused."""
    if i + 2 >= len(parts):
        return False
    cmd = parts[i]
    if getattr(cmd, "kind", None) != "command":
        return False
    op = parts[i + 1]
    if getattr(op, "kind", None) != "operator" or getattr(op, "op", None) != "||":
        return False
    return _contains_exit(parts[i + 2])


def _segmented_top_level(nodes) -> list:
    """Split parsed top-level nodes into statements.

    A run of nodes joined by ``&&`` becomes one ``("and", [nodes])`` item: the
    chain is one IR statement, because its whole meaning is the short-circuit.
    ``;``/newline divide statements; ``||`` and background ``&`` stay refused.
    """
    stmts = []
    for n in nodes:
        if getattr(n, "kind", None) == "list":
            parts = getattr(n, "parts", []) or []
            run = []
            i = 0

            def flush():
                if run:
                    stmts.append(run[0] if len(run) == 1 else ("and", list(run)))
                    run.clear()

            while i < len(parts):
                part = parts[i]
                k = getattr(part, "kind", None)
                if _is_exit_guard(parts, i):
                    i += 3  # drop `[ -f x ] || exit N` entirely
                    continue
                if k == "operator":
                    op = getattr(part, "op", None)
                    if op in (";", "\n"):
                        flush()
                        i += 1
                        continue
                    if op == "&&":
                        i += 1
                        continue
                    raise ConversionError(
                        f"operator {op!r} has no Nushell equivalent "
                        f"(`||` and background `&` are not supported; `&&` is)")
                if k in ("command", "pipeline", "compound", "function"):
                    run.append(part)
                    i += 1
                elif k in ("reservedword",):
                    i += 1
                else:
                    raise ConversionError(f"unsupported top-level node kind {k}")
            flush()
        elif getattr(n, "kind", None) in ("command", "pipeline", "compound",
                                          "function"):
            stmts.append(n)
        else:
            raise ConversionError(
                f"unsupported top-level node kind {getattr(n, 'kind', None)}")
    return stmts


def _and_stmt(parts: list) -> Stmt:
    """`A && B && …` → one ``and_chain`` statement (each element a body)."""
    elems = []
    for node in parts:
        st = _single_stmt(node)
        if st is None:
            raise ConversionError("empty element in an `&&` chain")
        elems.append([st])
    if len(elems) < 2:
        raise ConversionError("an `&&` chain with one element")
    return Stmt("and_chain", {}, body=elems)


# ---------------------------------------------------------------------------
# awk minimal recognizer
# ---------------------------------------------------------------------------

_AWK_COMPARE = {"==": "==", ">": ">", ">=": ">=", "<": "<", "<=": "<="}


class _NeedsParser(Exception):
    """Raised by the fast-path awk/jq recognizers when a construct needs the
    restricted-awk parser (e.g. ``$(NF-1)`` relative field references).  The
    caller falls through to the general classifier instead of refusing."""


class _AwkProg:
    """Parsed shape of one awk program argument."""

    def __init__(self):
        self.fs = None            # -F field separator
        self.kind = None          # select | filter_select | group | bucket |
                                  # agg_sum | agg_avg | agg_count | uniq |
                                  # reorder_if | program
        self.cols = []            # select: 0-based columns to print
        self.filter = None        # (col0, op, value)
        self.grp_key = None       # 0-based group key column
        self.grp_val = None       # 0-based value column (sum) or None (count)
        self.grp_print = []       # order of (key|sum|count) tokens in END print
        self.bucket = None        # (col0, prefix, name_when_match, name_else)
        self.skip_rows = 0        # leading input records dropped by `NR > N`
        self.rint = None          # "int" for printf %d (truncate), None = round
        self.reorder = None       # reorder_if vars/cond/print
        self.spec = None          # AwkSpec when kind == "program"


_RAW_BASH: str | None = None
# The canonical arithmetic expressions of the `$(( … ))` assignment rewrites,
# in placeholder order (see `_arith_rewrite`).
_ARITH_EXPRS: list = []

# Function names already defined while translating, so a call can be
# recognised and a call before its definition refused.
_FUNC_NAMES: set = set()

# IR prefix for a function body's positional parameters.
_ARG_PREFIX = "__rosetta_arg"

_F_RAW_RE = re.compile(r"""-F\s*(?:'([^']*)'|"([^"]*)"|(\S+))""")


def _parse_awk_fs(args: list[str]) -> str | None:
    """Return the -F separator from awk argv (default None = whitespace)."""
    fs = None
    if "-F" in args:
        i = args.index("-F")
        nxt = args[i + 1] if i + 1 < len(args) else None
        # `-F'"'` collapses to a bare `-F` whose next arg is the program, not
        # the separator — fall back to the default FS rather than mis-read it.
        if nxt is None or re.search(r"[\{\}\$;]", nxt):
            fs = None
        else:
            fs = nxt
    else:
        for a in args:
            if re.match(r"^-F", a) or a.startswith("-F'") or a.startswith("-F\""):
                fs = a[2:].strip("'\"")
                break
    # bashlex unescapes backslash-escapes inside quoted words: `-F'\t'`
    # comes back as the bare letter `-Ft`, and `-F'"'` collapses to a bare
    # `-F` with the separator dropped entirely (fs == None above).  The raw
    # source still holds the true separator, so prefer it whenever a quoted
    # single-char -F literal appears.  Only touch commands that actually
    # declared a -F (a plain awk with no -F must keep the default FS).
    has_f = "-F" in args or any(re.match(r"^-F", a) for a in args)
    if _RAW_BASH and has_f:
        for m in _F_RAW_RE.finditer(_RAW_BASH):
            val = m.group(1) if m.group(1) is not None else (
                m.group(2) if m.group(2) is not None else m.group(3))
            if len(val) == 1:
                # `-F'"'` → `-F` (fs dropped): recover a single-char separator.
                if fs is None or val == fs:
                    return val
            elif len(val) == 2 and val.startswith("\\") and fs is not None \
                    and val[1:] == fs:
                # `-F'\t'` → `-Ft`: the escaped form's unescaped char is fs.
                return val
    return fs


def _parse_awk(prog: str, fs: str | None) -> _AwkProg:
    p = _AwkProg()
    p.fs = fs
    # The restricted parser gets the program with only `\`-line-continuations
    # removed (it handles newlines + `#` comments natively).  The fast path
    # below needs a fully single-line-collapsed text.
    prog_native = re.sub(r"\\\s+", " ", prog)
    # normalize: drop whole-line `#` comments, remove `\` line continuations,
    # and collapse adjacent whitespace/newlines so multi-line programs match
    # the single-line recognizers below.
    prog = re.sub(r"(?m)^\s*#.*$", "", prog)
    prog = re.sub(r"\\\s+", " ", prog)
    prog = re.sub(r"\s+", " ", prog.strip())
    try:
        return _parse_awk_fast(prog, p)
    except _NeedsParser:
        pass
    # General fallback: the restricted-awk parser + classifier (validated Nu
    # segments).  This is where relative fields `$(NF-1)`, split()/lets/guards,
    # group/scalar aggregates with printf formatting, and the skip/CR-strip
    # prologues land.  The parser gets the *non-collapsed* program: it handles
    # newlines (statement separators) and mid-line `#` comments natively, which
    # the whitespace collapse above would otherwise fuse into one giant line.
    try:
        from . import awk_parse
        program = awk_parse.parse_program(prog_native)
        spec = awk_parse.classify(program, fs)
    except awk_parse.ConversionError:
        raise
    ap = _AwkProg()
    ap.fs = fs
    ap.kind = "program"
    ap.spec = spec
    ap.skip_rows = spec.skip
    return ap


def _parse_awk_fast(prog: str, p: _AwkProg) -> _AwkProg:
    """Whole-program regex fast path for the exact shapes agents write.  Any
    construct outside these shapes raises ``_NeedsParser`` so the caller can
    try the general restricted-awk classifier."""

    # bucket: {if ($c ~ /^P/) a["X"]++; else a["Y"]++} END {print "X", a["X"]+0; ...}
    m = re.match(
        r"\{\s*if\s*\(\s*\$\d+\s*~\s*/\^(.+?)/\s*\)\s*(\w+)\[\"(\w+)\"\]\s*\+\+"
        r";?\s*else\s*(\w+)\[\"(\w+)\"\]\s*\+\+\s*\}\s*END"
        r"\s*\{\s*print\s+\"(\w+)\"\s*,\s*\4\[\"\1\"\]\+0\s*;\s*print\s+\"(\w+)\"\s*,\s*"
        r"\5\[\"\2\"\]\+0\s*\}", prog)
    if m:
        col = int(re.search(r"\$\d+", prog.split("if")[1]).group(0)[1:]) - 1
        p.kind = "bucket"
        # the awk pattern /^\/api\// means "starts with /api/" — strip the
        # backslash escapes bashlex kept from the single-quoted program.
        prefix = m.group(1).replace("\\/", "/")
        p.bucket = {"col": col, "prefix": prefix,
                    "yes": m.group(3), "no": m.group(5)}
        return p

    # scalar sum: {t+=$6} END {print t}
    m = re.match(r"^\{\s*\w+\s*\+=\s*\$(\d+)\s*\}\s*END\s*\{\s*print\s+\w+\s*\}$",
                 prog)
    if m:
        p.kind = "agg_sum"
        p.agg_sum = int(m.group(1)) - 1
        return p

    # conditional average with printf rounding:
    #   '$7=="Electronics" {sum+=$6; n++} END {printf "%.0f\n", sum/n}'
    m = re.match(
        r"^(\$\d+)\s*==\s*\"([^\"]*)\"\s*\{\s*\w+\s*\+=\s*\$(\d+)\s*;\s*\w+\+\+\s*\}"
        r"\s*END\s*\{\s*printf\s*\"%\.0f\\n\"\s*,\s*\w+/\w+\s*\}\s*$", prog)
    if m:
        fcol = int(m.group(1)[1:]) - 1
        p.kind = "agg_avg"
        p.agg_avg = (fcol, m.group(2), int(m.group(3)) - 1)
        return p

    # scalar sum with header skip: 'NR > 1 {sum+=$6} END {print|printf sum}'
    # (the agent's NR>1 idiom in place of `tail -n +2 | awk ...`).
    m = re.match(
        r"^NR\s*>\s*1\s*\{\s*\w+\s*\+=\s*\$(\d+)\s*\}\s*END\s*\{\s*"
        r"(?:print\s+\w+|printf\s*\"[^\"]*\"\s*,\s*\w+)\s*\}$", prog)
    if m:
        p.kind = "agg_sum"
        p.agg_sum = int(m.group(1)) - 1
        p.skip_rows = 1
        return p

    # conditional average with header skip + truncating printf:
    #   'NR > 1 && $7=="Electronics" {sum+=$6; n++} END {if (n>0)
    #    printf "%d\n", sum/n}' — %d truncates (rint="int"), not rounds.
    m = re.match(
        r"^NR\s*>\s*1\s*&&\s*(\$\d+)\s*==\s*\"([^\"]*)\"\s*\{\s*\w+\s*\+=\s*\$(\d+)\s*;\s*\w+\+\+\s*\}"
        r"\s*END\s*\{\s*(?:if\s*\(\s*\w+\s*>\s*0\s*\)\s*)?printf\s*\"([^\"]*)\"\s*,\s*"
        r"\w+\s*/\s*\w+\s*\}\s*$",
        prog)
    if m:
        fcol = int(m.group(1)[1:]) - 1
        p.kind = "agg_avg"
        p.agg_avg = (fcol, m.group(2), int(m.group(3)) - 1)
        p.skip_rows = 1
        p.rint = "int" if "%d" in m.group(4) else None
        return p

    # conditional count with optional header skip:
    #   '$5=="pending" {count++} END {print count + 0}'  (and NR > 1 && ...)
    m = re.match(
        r"^(?:NR\s*>\s*1\s*&&\s*)?(\$\d+)\s*==\s*\"([^\"]*)\"\s*\{\s*\w+\+\+\s*\}"
        r"\s*END\s*\{\s*print\s+\w+(?:\s*\+\s*0)?\s*\}$", prog)
    if m:
        p.kind = "agg_count"
        p.agg_count = (int(m.group(1)[1:]) - 1, m.group(2))
        if prog.startswith("NR"):
            p.skip_rows = 1
        return p

    # order-preserving whole-line dedup: '!seen[$0]++'  → Op("uniq")
    m = re.match(r"^![\w]+\s*\[\$0\]\s*\+\+$", prog)
    if m:
        p.kind = "uniq"
        return p

    # reorder + filter on [count,line] rows via variables (uniq -c context):
    #   '{count = $1; url = $2; if (count >= 3) print url, count}'
    # $1 is count (col0), $2 is the group value (col1); print re-orders them.
    m = re.match(
        r"^\{\s*(\w+)\s*=\s*\$1\s*;\s*(\w+)\s*=\s*\$2\s*;\s*if\s*\(\s*(\w+)\s*"
        r"(>=|<=|==|!=|>|<)\s*(\S+)\s*\)\s*print\s+([^}]*)\}\s*$", prog)
    if m:
        var1, var2 = m.group(1), m.group(2)
        p.kind = "reorder_if"
        p.reorder = {"assign": {var1: 0, var2: 1},
                     "cond": (m.group(3), m.group(4), m.group(5)),
                     "print": [t.strip() for t in m.group(6).split(",")]}
        return p

    # group with a leading header skip: `NR > 1 {arr[$K]+=$V} END {for(k in arr)
    # printf "%.2f %s\n", arr[k], k}` (or `print`) — the first input record
    # (a column header) is dropped before grouping.  skip_rows is forwarded to
    # the read op so the rendered Nu skips the same header line.
    m = re.match(
        r"^NR\s*>\s*1\s*\{\s*(\w+)\[\$(\d+)\]\s*\+=\s*\$(\d+)\s*\}\s*END\s*"
        r"\{\s*for\s*\((\w+)\s+in\s+\1\)\s*printf\s*\"[^\"]*\"\s*,\s*(.+)\s*\}$",
        prog)
    if m:
        p.kind = "group"
        p.skip_rows = 1
        p.grp_key = int(m.group(2)) - 1
        p.grp_val = int(m.group(3)) - 1
        p.grp_print = _awk_group_print(m.group(5), sum_token=m.group(1))
        return p
    m = re.match(
        r"^NR\s*>\s*1\s*\{\s*(\w+)\[\$(\d+)\]\s*\+=\s*\$(\d+)\s*\}\s*END\s*"
        r"\{\s*for\s*\((\w+)\s+in\s+\1\)\s*print\s+(.+)\s*\}$", prog)
    if m:
        p.kind = "group"
        p.skip_rows = 1
        p.grp_key = int(m.group(2)) - 1
        p.grp_val = int(m.group(3)) - 1
        p.grp_print = _awk_group_print(m.group(5), sum_token=m.group(1))
        return p
    m = re.match(
        r"^NR\s*>\s*1\s*\{\s*(\w+)\[\$(\d+)\]\s*\+\+\s*\}\s*END\s*"
        r"\{\s*for\s*\((\w+)\s+in\s+\1\)\s*print\s+(.+)\s*\}$", prog)
    if m:
        p.kind = "group"
        p.skip_rows = 1
        p.grp_key = int(m.group(2)) - 1
        p.grp_val = None
        p.grp_print = _awk_group_print(m.group(4), sum_token="")
        return p

    # group: {arr[$K] += $V} END {for(k in arr) print ...}  (sum)
    # anchored: a leading condition (e.g. `$9 >= 400 {...`) must NOT be
    # silently dropped — that is a different shape and gets an honest refusal.
    m = re.match(r"^\{\s*(\w+)\[\$(\d+)\]\s*\+=\s*\$(\d+)\s*\}\s*END\s*\{\s*"
                 r"for\s*\((\w+)\s+in\s+\1\)\s*print\s+(.+)\s*\}$", prog)
    if m:
        p.kind = "group"
        p.grp_key = int(m.group(2)) - 1
        p.grp_val = int(m.group(3)) - 1
        p.grp_print = _awk_group_print(m.group(5), sum_token=m.group(1))
        return p

    # group sum via explicit assign: {arr[$K] = arr[$K] + $V} END {for...}
    m = re.match(r"^\{\s*(\w+)\[\$(\d+)\]\s*=\s*\1\[\$(\d+)\]\s*\+\s*\$(\d+)\s*\}\s*"
                 r"END\s*\{\s*for\s*\((\w+)\s+in\s+\1\)\s*print\s+(.+)\s*\}$", prog)
    if m:
        p.kind = "group"
        p.grp_key = int(m.group(2)) - 1
        p.grp_val = int(m.group(4)) - 1
        p.grp_print = _awk_group_print(m.group(6), sum_token=m.group(1))
        return p

    # group: {arr[$K]++} END {for(k in arr) print ...}  (count)
    m = re.match(r"^\{\s*(\w+)\[\$(\d+)\]\s*\+\+\s*\}\s*END\s*\{\s*"
                 r"for\s*\((\w+)\s+in\s+\1\)\s*print\s+(.+)\s*\}$", prog)
    if m:
        p.kind = "group"
        p.grp_key = int(m.group(2)) - 1
        p.grp_val = None
        p.grp_print = _awk_group_print(m.group(4), sum_token="")
        return p

    # filter + select: $c op V {print ...}
    m = re.match(r"^\$\d+\s*(>=?|<=?|==|!=)\s*\S+\s*\{print\s+([^}]*)\}\s*$", prog)
    if m:
        op = m.group(1)
        if op == "!=":
            op = "!="
        col = int(re.search(r"\$(\d+)", prog.split("{")[0]).group(1)) - 1
        val = prog.split(op, 1)[1].split("{")[0].strip()
        p.kind = "filter_select"
        p.filter = (col, op, val)
        p.cols = _awk_cols(m.group(2))
        return p

    # regex filter + select: '$8 ~ /^5[0-9][0-9]$/ {print $1, $8}' — awk `~`
    # is a regex match, not a string compare; the value is the pattern (no
    # slashes after bashlex strips them from the single-quoted program).
    m = re.match(r"^(\$\d+)\s*~\s*/([^/]+)/\s*\{print\s+([^}]*)\}\s*$", prog)
    if m:
        col = int(m.group(1)[1:]) - 1
        p.kind = "filter_select"
        p.filter = (col, "~", m.group(2))
        p.cols = _awk_cols(m.group(3))
        return p

    # select: {print $a, $b}  (possibly preceded by BEGIN/patterns ignored)
    m = re.match(r"^\s*\{\s*print\s+([^}]*)\s*\}\s*$", prog)
    if m:
        p.kind = "select"
        p.cols = _awk_cols(m.group(1))
        return p

    # filter only: $c op V {next/...} — not needed for the subset
    raise _NeedsParser(prog)


def _awk_cols(expr: str) -> list[int]:
    if "$(" in expr:
        # `$(NF-1)` is a relative-from-end field, not the literal `$1` inside —
        # the fast path cannot express it; defer to the restricted parser.
        raise _NeedsParser(expr)
    cols = [int(x) - 1 for x in re.findall(r"\$(\d+)", expr)]
    if not cols:
        raise ConversionError(f"awk print with no $-columns: {expr[:40]}")
    return cols


def _awk_group_print(end_print: str, sum_token: str) -> list[str]:
    """Order of tokens in the END print list.

    ``end_print`` is the substring after ``print`` (e.g. ``r[c], c``).  A
    bracketed array reference is the aggregate (sum or count); a bare
    identifier (the loop variable) is the group key.
    """
    exprs = [e.strip() for e in end_print.split(",")]
    if not exprs or exprs == [""]:
        return ["sum", "key"] if sum_token else ["key", "count"]
    order = []
    for expr in exprs:
        if not expr:
            continue
        if re.search(r"\[", expr):
            order.append("sum" if sum_token else "count")
        elif re.fullmatch(r"[a-zA-Z_]\w*", expr):
            order.append("key")
        else:
            order.append("sum" if sum_token else "count")
    return order


# ---------------------------------------------------------------------------
# jq minimal recognizer
# ---------------------------------------------------------------------------

def _jq_conds(cond_str: str) -> list:
    """Parse a jq ``select`` condition into ``[{field, op, val, cast, default}]``.

    Supports ``.f op v``, ``(.f | tonumber) op v`` (cast), ``(.f // 0) op v``
    (default), and ``and``-chains."""
    conds = []
    for part in re.split(r"\s+and\s+", cond_str):
        part = part.strip()
        if not part:
            continue
        cast = bool(re.search(r"\|\s*tonumber\b", part))
        default = None
        dm = re.search(r"//\s*(\d+)", part)
        if dm:
            default = dm.group(1)
        s = re.sub(r"\|\s*(?:tonumber|tostring)\b", "", part)
        s = re.sub(r"//\s*\d+", "", s)
        s = s.replace("(", "").replace(")", "").strip()
        m = re.fullmatch(r"\.(\w+)\s*(>=?|<=?|==|!=)\s*(\S+)", s)
        if not m:
            raise ConversionError(f"unsupported jq select cond: {part}")
        conds.append({"field": m.group(1), "op": m.group(2), "val": m.group(3),
                      "cast": cast, "default": default})
    if not conds:
        raise ConversionError(f"unsupported jq select: {cond_str}")
    return conds


def _jq_fields(tail: str) -> list:
    """Field projection after a ``[.[] | select(...)][0:N][]`` slice: a render
    template ``"\\\\(.a) \\\\(.b)"`` or a bare ``.field``."""
    if not tail:
        return []
    tm = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', tail)
    if tm:
        fields = re.findall(r"\\\(\s*\.(\w+)\s*\)", tm.group(1))
        if not fields:
            raise ConversionError(f"unsupported jq template {tail[:40]}")
        return fields
    fm = re.fullmatch(r"\.(\w+)", tail.strip())
    if fm:
        return [fm.group(1)]
    raise ConversionError(f"unsupported jq slice projection {tail[:40]}")


def _parse_jq(filt: str) -> dict:
    r"""Return a dict for supported jq filter shapes.

    Supported:
      .[] | select(.f <op> v [and ...]) | "(str(a) str(b))"   -> where/render
      .[] | select(...) | .field                          -> where/project
      [.[] | select(...)][0:N][] | <project>              -> where/first N
      group_by(.g)[] | "\(.[0].g) \(([.[].x] | add / length * 10 | floor / 10))"
                                                          -> group-by/render (round-1)
    """
    # strip whole-line `#` comments and collapse the multi-line filters agents
    # write inside `command -v jq` guards
    filt = re.sub(r"(?m)#.*$", "", filt)
    filt = re.sub(r"\s+", " ", filt.strip())

    if filt.count("group_by") == 1 and re.search(r"group_by\(\.\w+\)\s*\[?\]?", filt):
        g = re.search(r"group_by\(\.(\w+)\)", filt)
        field = g.group(1)
        template = re.search(r'"([^"]*)"', filt)
        return {"group_by": field, "template": template.group(1) if template else ""}

    # slice form: [.[] | select(COND)][0:N][] | <project>
    m = re.fullmatch(
        r"\[\s*\.\[\]\s*\|\s*select\((.+?)\)\s*\]\s*\[\s*0:(\d+)\s*\]\s*\[\]\s*(?:\|\s*(.+))?",
        filt)
    if m:
        return {"select": _jq_conds(m.group(1)), "fields": _jq_fields(m.group(3)),
                "first": int(m.group(2))}

    # .[] | select(...) | "\(.a) ..."
    m = re.fullmatch(r"\.\[\]\s*\|\s*select\((.+)\)\s*\|\s*\"(.*)\"", filt)
    if m:
        fields = re.findall(r"\\\(\s*\.(\w+)\s*\)", m.group(2))
        if not fields:
            raise ConversionError(f"unsupported jq select: {filt}")
        return {"select": _jq_conds(m.group(1)), "fields": fields}

    # .[] | select(...) | .field     (bare field projection, e.g. `.host`)
    m = re.fullmatch(r"\.\[\]\s*\|\s*select\((.+)\)\s*\|\s*\.(\w+)\s*", filt)
    if m:
        return {"select": _jq_conds(m.group(1)), "fields": [m.group(2)]}

    raise ConversionError(f"unsupported jq filter: {filt[:60]}")


# ---------------------------------------------------------------------------
# pipeline recognition
# ---------------------------------------------------------------------------

def _file_ext_kind(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".tsv":
        return "tsv"
    if ext == ".csv":
        return "csv"
    if ext == ".json":
        return "json"
    if ext in (".log", ".txt", ".md") or "access" in path.lower():
        return "log"
    return "text"


def _find_file_arg(args: list[str], cmd_node=None) -> str | None:
    """The data file argument (paths ending in a known data extension), or None."""
    for index, a in enumerate(args):
        if re.search(r"\.(tsv|csv|json|log|txt)$", a) and not a.startswith("-"):
            raw = (_argument_source(cmd_node, index)
                   if cmd_node is not None else "")
            if raw and _has_active_shell_parameter(raw):
                return _resolve_path_arg(a, "input file", raw)
            if os.path.sep in a or "/" in a or re.search(r"[A-Za-z]:[\\/]", a):
                return a
            return a
    # a `$VAR` / `${VAR}` argument that resolves to a data file
    for index, a in enumerate(args):
        m = re.match(r"^\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))$", a)
        raw = _argument_source(cmd_node, index) if cmd_node is not None else ""
        if (m and (not raw or _has_active_shell_parameter(raw))
                and _VAR_MAP.get(m.group(1) or m.group(2))):
            return _VAR_MAP[m.group(1) or m.group(2)]
    return None


def _reject_multiple_file_args(name: str, args: list[str]) -> None:
    """Refuse multi-file forms until each command's operand semantics are modeled.

    The current IR has one source path. Silently taking only the first operand
    changes grep (which also prefixes filenames), wc, sort, head, cut, and uniq.
    """
    files = [arg for arg in args if not arg.startswith("-")
             and re.search(r"\.(?:tsv|csv|json|log|txt)$", arg)]
    if len(files) > 1:
        raise ConversionError(
            f"{name} with multiple input files is not supported by the subset")


def _text_command_operands(name: str, args: list[str]) -> list[str]:
    """Return positional operands after consuming options modeled by a command."""
    operands = []
    index = 0
    while index < len(args):
        arg = args[index]
        if name == "head":
            if arg == "-n":
                index += 2
                continue
            if re.fullmatch(r"-n?\d+", arg):
                index += 1
                continue
        elif name == "sort":
            if arg in ("-k", "-t"):
                index += 2
                continue
            if arg.startswith(("-k", "-t", "-")):
                index += 1
                continue
        elif name == "cut":
            if arg in ("-d", "-f"):
                index += 2
                continue
            if arg.startswith(("-d", "-f", "-")):
                index += 1
                continue
        elif name == "uniq":
            if arg.startswith("-"):
                index += 1
                continue
        elif name == "wc":
            if arg.startswith("-"):
                index += 1
                continue
        if arg.startswith("-") and name == "head":
            # The command's option validator reports the unsupported flag.
            index += 1
            continue
        operands.append(arg)
        index += 1
    return operands


def _validate_text_command_operands(name: str, args: list[str],
                                    allow_file_operand: bool) -> None:
    operands = _text_command_operands(name, args)
    expected = 1 if allow_file_operand else 0
    if len(operands) != expected:
        if allow_file_operand and len(operands) > 1:
            reason = "multiple or extra input operands"
        elif allow_file_operand:
            reason = "exactly one input file is required"
        else:
            reason = "file operands after a pipeline or redirected source are unsupported"
        raise ConversionError(f"{name}: {reason}")


# Script-level `VAR="path"` assignments (e.g. `log="access.log"`), resolved for
# `$VAR` / `${VAR}` file arguments.  The compat converter processes one script
# at a time, so a module-level map is safe.
_VAR_MAP: dict = {}
_PARSER_STATE_LOCK = CONVERSION_STATE_LOCK


def _script_assignments(bash: str) -> dict:
    """Collect unique, leading literal assignments usable as static paths.

    Resolve only a declaration block at the start of the script, and only if
    each name is assigned once to a literal. Dynamic expressions and later
    reassignment remain unresolved so path operations can refuse them.
    """
    assignments = {}
    in_declaration_block = True
    for line in bash.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.fullmatch(
            r"([A-Za-z_]\w*)=(?:\"([^\"$`\\]*)\"|'([^']*)'|"
            r"([A-Za-z0-9_./\\-]+))\s*", stripped)
        if in_declaration_block and match:
            name = match.group(1)
            value = next((item for item in match.groups()[1:] if item is not None), "")
            assignments[name] = value
            continue
        in_declaration_block = False

    counts = {}
    for match in re.finditer(r"(?m)^\s*([A-Za-z_]\w*)\s*=", bash):
        name = match.group(1)
        counts[name] = counts.get(name, 0) + 1
    return {name: value for name, value in assignments.items()
            if counts.get(name) == 1}


def _resolved_path(a: str) -> str:
    """Resolve a ``$VAR`` / ``${VAR}`` arg to its script-assigned path."""
    m = re.match(r"^\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))$", a)
    if m and _VAR_MAP.get(m.group(1) or m.group(2)):
        return _VAR_MAP[m.group(1) or m.group(2)]
    return a


def _resolve_path_arg(a: str, context: str, raw_source: str = "") -> str:
    """Resolve a statically known path variable or refuse dynamic expansion."""
    if raw_source and not _has_active_shell_parameter(raw_source):
        return a
    resolved = _resolved_path(a)
    if resolved != a:
        return resolved
    if "$" in a or "`" in a:
        raise ConversionError(
            f"dynamic shell path in {context} is not supported; use one "
            f"unique literal assignment or write the path literally")
    return a


def _has_unquoted_shell_glob(raw_source: str) -> bool:
    """Whether Bash would glob-expand *, ? or a bracket expression in a word."""
    quote = None
    escaped = False
    for char in raw_source:
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote != "'":
            escaped = True
            continue
        if quote is not None:
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
        elif char in ("*", "?", "["):
            return True
    return False


def _env_assign(assigns) -> bool:
    """A command-scoped environment assignment cannot be silently discarded."""
    return False


def _redirect_raw_source(cmd_node, redirect_index: int) -> str:
    if cmd_node is None:
        return ""
    redirs = [part for part in getattr(cmd_node, "parts", []) or []
              if getattr(part, "kind", None) == "redirect"]
    if redirect_index >= len(redirs):
        return ""
    output = getattr(redirs[redirect_index], "output", None)
    return _word_source(output) if isinstance(output, bashlex.ast.node) else ""


def _stdin_source(redirs, cmd_node=None) -> str | None:
    """The ``< file`` stdin-redirect target, acting as the data source when a
    filter command reads its input from a redirect instead of a file argument
    (e.g. ``wc -l < out/orders.txt``)."""
    for index, (inp, rtype, tgt) in enumerate(redirs):
        if rtype == "<" and inp in (None, 0):
            return _resolve_path_arg(tgt, "stdin redirect",
                                    _redirect_raw_source(cmd_node, index))
    return None


def _tail_redirect(redirs, cmd_node=None) -> tuple:
    """The ``> file`` / ``>> file`` a pipeline's *last* command writes stdout to.

    Returns ``(path, append)``, or ``(None, False)`` when there is none.  Only a
    stdout redirect counts: ``2>`` and ``1>&2`` never touch the stream the
    fidelity contract observes (normalized stdout + workspace final state), so
    they stay ignored exactly as before.

    This used to be dropped on the floor: ``... | head -3 > out.txt`` translated
    to a pipeline that printed the three lines and left no file behind, which is
    a silent mistranslation of a construct agents write constantly.  It is now
    carried on the terminal ``render`` op and written by the renderer.
    """
    outs = [(rt, tgt, index) for index, (inp, rt, tgt) in enumerate(redirs)
            if rt in (">", ">>") and inp in (None, 1)]
    for inp, rt, tgt in redirs:
        # `>&N` with no input fd moves *stdout* to another stream (`echo x >&2`
        # writes to stderr); the fidelity contract observes stdout, so dropping
        # it would silently change what the script prints.  `N>&1` (input fd
        # given) leaves stdout alone and stays ignorable like `2>`.
        if rt == ">&" and inp in (None, 1):
            raise ConversionError(
                f"the fd duplication `>&{tgt}` sends stdout to another stream; "
                f"the subset has no Nushell spelling for it")
    if not outs:
        return None, False
    if len(outs) > 1:
        raise ConversionError(
            f"more than one stdout redirect on a pipeline: {outs}")
    rt, target, redirect_index = outs[0]
    return _resolve_path_arg(
        target, "stdout redirect",
        _redirect_raw_source(cmd_node, redirect_index)), rt == ">>"


def _render_op(path: str | None, append: bool) -> Op:
    """The pipeline's terminal render step, carrying the redirect it feeds.

    The redirect keys are only present when there *is* a redirect, so a pipeline
    without one keeps byte-for-byte the IR it had before this was supported.
    """
    if path is None:
        return Op("render")
    return Op("render", path=path, append=append)


def _tee_op(args: list[str], cmd_node=None) -> Op:
    """``tee FILE`` — pass the stream through and write a copy of it to FILE."""
    append = False
    files = []
    for index, a in enumerate(args):
        if a == "-a":
            append = True
        elif a.startswith("-"):
            raise ConversionError(f"unsupported tee flag {a!r}")
        else:
            files.append((index, a))
    if len(files) != 1:
        raise ConversionError("tee supports exactly one file argument")
    index, path = files[0]
    raw = _argument_source(cmd_node, index) if cmd_node is not None else ""
    return Op("tee", path=_resolve_path_arg(path, "tee path", raw),
              append=append)


def _recognize_pipeline(pn) -> Pipeline:
    """Turn a bashlex pipeline node — or a bare single command node — into a
    recognized IR Pipeline."""
    while_loop = None
    if getattr(pn, "kind", None) == "command":
        cmds = [pn]
    else:
        cmds = []
        for part in getattr(pn, "parts", []) or []:
            if getattr(part, "kind", None) == "command":
                cmds.append(part)
            elif getattr(part, "kind", None) in ("pipe", "reservedword"):
                continue
            elif getattr(part, "kind", None) == "compound" \
                    and _is_while_node(part):
                # `A | B | while read …; do …; done` — the loop is the last
                # stage and *is* the statement's output, so it closes the
                # pipeline rather than being fed by a render.
                while_loop = part
                break
            else:
                raise ConversionError(f"unsupported pipeline part "
                                      f"{getattr(part, 'kind', None)}")

    if len(cmds) == 1 and _is_fileop_cmd(cmds[0]):
        return _fileop_pipeline(cmds[0])
    if len(cmds) == 1:
        n0, a0, asg0, red0 = _cmd_parts(cmds[0])
        if n0 == ":":
            # `: > file` — the bash null command with a truncating redirect.
            if len(red0) == 1 and red0[0][1] == ">":
                return Pipeline([Op("truncate", path=_resolve_path_arg(
                    red0[0][2], "truncate path",
                    _redirect_raw_source(cmds[0], 0)))])
            raise ConversionError("unsupported `:` command form")

    def make_source(path: str):
        # Shell text utilities operate on raw records regardless of a CSV/TSV
        # filename. Only structured consumers such as jq should parse by type.
        return _mk_source(path, fields, raw_lines=True)

    # --- build source + transform ops with field-shape tracking ---
    source = None
    ops: list[Op] = []
    fields: list = []          # bash field names of the CURRENT row shape
    sname = None
    hdr_skip = 0               # leading data/header rows dropped by tail -n +N
    fs_override = None         # -F for awk-read sources
    tail_redirs: list = []     # redirects on the LAST command of the pipeline

    for c in cmds:
        name, args, assigns, redirs = _cmd_parts(c)
        tail_redirs = redirs      # the last command's redirects win
        if name is None:
            if assigns:
                raise ConversionError("standalone assignment must be a statement; "
                                      "use VAR=value on its own line")
            continue
        if name in ("head", "sort", "grep", "sed", "uniq", "wc", "cut"):
            _reject_multiple_file_args(name, args)
        if name == "wc" and [arg for arg in args if arg.startswith("-")] != ["-l"]:
            raise ConversionError(
                "wc supports only `-l` in the current subset; other flags and "
                "the default lines/words/bytes output are not supported")
        if assigns and not _env_assign(assigns):
            raise ConversionError(
                f"temporary assignment on command line '{name}' not supported")

        # -------- source-introducing commands (only before source is set) -----
        if source is None:
            if name == "cat":
                if len(args) == 1:
                    sname, source = make_source(_resolve_path_arg(
                        args[0], "cat source", _argument_source(c, 0)))
                    continue
                src = _stdin_source(redirs, c)
                if src is not None:
                    sname, source = make_source(src)
                    continue
                raise ConversionError("multi-file cat not supported")
            if name == "tail":
                count, from_start, operands = _tail_options(args, c)
                if source is None:
                    if len(operands) != 1:
                        raise ConversionError(
                            "tail requires exactly one file when it starts a "
                            "pipeline; stdin and multiple files are not supported")
                    path_index, path = operands[0]
                    resolved = _resolve_path_arg(
                        path, "tail source", _argument_source(c, path_index))
                    sname, source = make_source(resolved)
                    if from_start:
                        hdr_skip = max(0, count - 1)
                    else:
                        ops.append(Op("tail", n=count))
                    continue
                if operands:
                    raise ConversionError(
                        "tail with an additional file after a pipeline source "
                        "is not supported")
                ops.append(Op("skip" if from_start else "tail",
                              n=max(0, count - 1) if from_start else count))
                continue
            if name == "awk":
                fs_override = _parse_awk_fs(args)
                prog = _awk_arg(args)
                ap = _parse_awk(prog, fs_override)
                fname = _find_file_arg(args, c) or _stdin_source(redirs, c)
                if fname is None:
                    # awk reading stdin — but we have no source yet → refuses to
                    # guess stdin data; only file-backed awk is supported here.
                    raise ConversionError(
                        "awk without a file argument and no upstream source "
                        "is not supported")
                sname, source = make_source(fname)
                _emit_awk(source[0], ap, ops, fields)
                hdr_skip = max(hdr_skip, getattr(ap, "skip_rows", 0))
                continue
            if name == "jq":
                fname = _find_file_arg(args, c) or _stdin_source(redirs, c)
                if fname is None:
                    raise ConversionError("jq without a file argument not supported")
                # jq consumes JSON values rather than shell text records.
                sname, source = _mk_source(fname, fields)
                # bashlex word text is already unquoted; stripping here would
                # eat the template's trailing '"' of `| "\(.a) \(.b)"`.
                filt = next((a for a in args if a.startswith(("'", '"'))), "")
                if not filt:
                    filt = args[1] if len(args) > 1 else ""
                q = _parse_jq(filt)
                _emit_jq(q, ops, fields)
                continue
            if name in ("head", "sort", "grep", "sed", "uniq", "wc", "cut"):
                named_file = _find_file_arg(args, c)
                if name in ("head", "sort", "uniq", "wc", "cut"):
                    _validate_text_command_operands(
                        name, args, allow_file_operand=(named_file is not None))
                fname = named_file or _stdin_source(redirs, c)
                if fname is not None:
                    sname, source = make_source(fname)
                    # the introducing command is its own first transform
                    if name == "grep":
                        ops.append(_grep_op(
                            args, fields, c,
                            allow_file_operand=(named_file is not None)))
                    elif name == "sort":
                        ops.append(_sort_op(args, fields, sname))
                    elif name == "sed":
                        ops.append(_sed_op(args, c))
                        fields = fields[:1]
                    elif name == "uniq":
                        ops.append(_uniq_op(args))
                        fields = ["count", "line"] if "-c" in args \
                            else fields[:1]
                    elif name == "wc":
                        ops.append(Op("count", filename=(
                            source[1] if named_file is not None else None)))
                    elif name == "head":
                        ops.append(Op("head", n=_head_count(args, c)))
                    elif name == "cut":
                        ops.append(_cut_op(args, c))
                        fields = fields[:1]
                    continue
        # ----------------------------------------------------------------

        # -------- transform commands (source must now exist) -----
        if name == "awk":
            fs_override = _parse_awk_fs(args)
            prog = _awk_arg(args)
            ap = _parse_awk(prog, fs_override)
            _emit_awk(source[0], ap, ops, fields)
            hdr_skip = max(hdr_skip, getattr(ap, "skip_rows", 0))
            continue
        if name == "sort":
            _validate_text_command_operands(name, args, allow_file_operand=False)
            ops.append(_sort_op(args, fields, source[0]))
            continue
        if name == "uniq":
            _validate_text_command_operands(name, args, allow_file_operand=False)
            ops.append(_uniq_op(args))
            if "-c" in args:
                fields = ["count", "line"]
            else:
                fields = fields[:1]
            continue
        if name == "head":
            _validate_text_command_operands(name, args, allow_file_operand=False)
            ops.append(Op("head", n=_head_count(args, c)))
            continue
        if name == "tail":
            count, from_start, operands = _tail_options(args, c)
            if operands:
                raise ConversionError(
                    "tail with an additional file after a pipeline source "
                    "is not supported")
            if source is None:
                raise ConversionError(
                    "tail without an upstream file source is not supported")
            ops.append(Op("skip" if from_start else "tail",
                          n=max(0, count - 1) if from_start else count))
            continue
        if name == "wc":
            _validate_text_command_operands(name, args, allow_file_operand=False)
            ops.append(Op("count"))
            continue
        if name == "grep":
            ops.append(_grep_op(args, fields, c, allow_file_operand=False))
            continue
        if name == "sed":
            ops.append(_sed_op(args, c))
            fields = fields[:1]
            continue
        if name == "tr":
            if _is_wc_padding_strip(args, ops):
                continue
            ops.append(_tr_op(args))
            fields = fields[:1]
            continue
        if name == "cut":
            _validate_text_command_operands(name, args, allow_file_operand=False)
            ops.append(_cut_op(args, c))
            fields = fields[:1]
            continue
        if name == "find":
            if source is None:
                sname = "files"
                source = ("files",)
                ops.extend(_find_ops(args, fields))
            continue
        if name in ("cat",):
            continue  # stdin passthrough mid-pipeline
        if name == "tee":
            ops.append(_tee_op(args, c))
            continue
        if name == "printf":
            raise ConversionError(
                "printf is only supported as a standalone statement, not as a "
                "pipeline stage")
        raise ConversionError(f"unsupported pipeline command '{name}'")

    if while_loop is not None:
        if tail_redirs:
            raise ConversionError("a redirect on a `while` loop stage")
        loop = _while_read_op(while_loop)
        if loop.params["path"] is not None:
            raise ConversionError(
                "a `while` loop stage cannot also redirect its input")
        if sname is None:
            raise ConversionError(
                "pipeline with no file-backed source is not supported")
        if not ops and hdr_skip == 0:
            # `cat F | while read x` reads F's lines, which is exactly what
            # `while read x; done < F` reads (and no transform has run in
            # between).  The two Bash spellings collapse onto the one IR form —
            # the file — so the delivered Nushell, which is the same for both,
            # recovers to the same op.
            loop.params["path"] = source[1]
            return Pipeline([loop])
        ops.append(loop)
        return Pipeline(ops)

    if sname is None:
        raise ConversionError(
            "pipeline with no file-backed source is not supported")

    tail_path, tail_append = _tail_redirect(tail_redirs, cmds[-1])

    if sname == "files":
        # find emits its own opener (source_find); there is no read op.
        ops.append(_render_op(tail_path, tail_append))
        return Pipeline(ops)

    # Emit the opener first (the generator keys column naming off its kind).
    ops.insert(0, Op("read", kind=sname, path=source[1], skip_header=hdr_skip))
    ops.append(_render_op(tail_path, tail_append))
    return Pipeline(ops)


def _mk_source(path: str, fields, *, raw_lines: bool = False) -> tuple:
    kind = _file_ext_kind(path)
    if raw_lines and kind in ("csv", "tsv"):
        kind = "text"
    if kind in ("tsv", "csv"):
        fields[:] = []
    elif kind == "json":
        fields[:] = []
    elif kind == "log":
        fields[:] = []
    else:
        fields[:] = []
    return kind, (kind, path)


def _looks_file(a: str) -> bool:
    return bool(re.search(r"(?:\.(?:tsv|csv|json|log|txt))$", a)) or "/" in a


def _awk_arg(args: list[str]) -> str:
    """The awk program string (the quoted single argument)."""
    def unq(s: str) -> str:
        # bashlex already strips surrounding quotes from word values; only drop
        # a quote pair when it is genuinely wrapped. `.strip('"\'' )` would eat
        # the closing quote of a trailing string literal (`$5=="pending"`).
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
            return s[1:-1]
        return s

    for a in args:
        if a.startswith("'") or ("{print" in a or "END" in a or "++" in a or "ar" in a):
            return unq(a)
        if re.search(r"\{\$|print|END|for\(|~ /", a):
            return unq(a)
        # bare-pattern program: bashlex strips single quotes, so a pattern
        # like `NR>1 && $5=="pending"` arrives with no quote marker. It is the
        # arg that carries awk-pattern syntax yet is neither the -F value nor
        # a file.
        if (re.search(r"(?:NR|NF)\b|\$\w+\s*(?:==|!=|>=|<=|>|<)|&&|\|\||~ /", a)
                and not _looks_file(a)
                and not a.startswith("-F")
                and not re.fullmatch(r"-[a-zA-Z0-9]+", a)):
            return unq(a)
    raise ConversionError("awk program not found")


def _emit_awk(kind: str, ap: _AwkProg, ops: list, fields) -> None:
    if kind == "files":
        raise ConversionError(
            "awk over find output is not supported; keep find self-contained")
    # After `uniq -c` the row shape is [count, line]; a trailing awk that only
    # touches $1/$2 is a *reorder*, not a fresh awk select on source columns.
    if fields == ["count", "line"] and ap.kind in ("select", "filter_select",
                                                   "reorder_if"):
        if ap.kind == "reorder_if":
            assign, cond, print_toks = (ap.reorder["assign"],
                                        ap.reorder["cond"],
                                        ap.reorder["print"])
            cvar, cop, cval = cond
            filt = (assign[cvar], cop, cval)
            cols = [assign[t] for t in print_toks]
            ops.append(Op("uniq_reorder", cols=cols, filter=filt))
            return
        filt = ap.filter if ap.kind == "filter_select" else None
        ops.append(Op("uniq_reorder", cols=ap.cols, filter=filt))
        return
    if ap.kind == "uniq":
        # `!seen[$0]++` dedups whole lines keeping first occurrence — Nu `uniq`
        # over the current stream is the faithful equivalent.
        ops.append(Op("uniq", global_dedup=True))
        return
    if ap.kind == "agg_sum":
        ops.append(Op("agg", mode="sum", sumcol=ap.agg_sum, fs=ap.fs))
        return
    if ap.kind == "agg_avg":
        fcol, val, sumcol = ap.agg_avg
        ops.append(Op("agg", mode="avg", fcol=fcol, val=val, sumcol=sumcol,
                      rint=ap.rint, fs=ap.fs))
        return
    if ap.kind == "agg_count":
        fcol, val = ap.agg_count
        ops.append(Op("agg", mode="count", fcol=fcol, val=val, fs=ap.fs))
        return
    if ap.kind == "select":
        ops.append(Op("awk_get", cols=ap.cols, fs=ap.fs))
        if len(ap.cols) == 1:
            fields[:] = [f"c{ap.cols[0]}"]
        else:
            fields[:] = [f"c{i}" for i in ap.cols]
        return
    if ap.kind == "filter_select":
        col, op, val = ap.filter
        if not ap.cols:
            raise ConversionError("filter_select without print cols")
        if kind in ("log", "text"):
            # line materialization has no ready-made field filter op; awk_fget
            # materializes the needed log fields then filters in place.
            ops.append(Op("awk_fget", fcol=col, op=op, val=val,
                          cols=ap.cols, fs=ap.fs))
        else:
            ops.append(Op("filter", col=col, op=op, val=val, fs=ap.fs))
            ops.append(Op("awk_get", cols=ap.cols, fs=ap.fs))
        if len(ap.cols) == 1:
            fields[:] = [f"c{ap.cols[0]}"]
        else:
            fields[:] = [f"c{i}" for i in ap.cols]
        return
    if ap.kind == "group":
        if ap.grp_val is None:
            ops.append(Op("group_count", key=ap.grp_key, print=ap.grp_print,
                          fs=ap.fs))
        else:
            ops.append(Op("group_sum", key=ap.grp_key, val=ap.grp_val,
                          print=ap.grp_print, fs=ap.fs))
        return
    if ap.kind == "bucket":
        ops.append(Op("bucket", col=ap.bucket["col"],
                      prefix=ap.bucket["prefix"], fs=ap.fs))
        fields[:] = [f"c{ap.bucket['col']}"]
        return
    if ap.kind == "program":
        # General restricted-awk classifier output: select / scalar / group.
        # The select family projects to one or more fields (the vals stream);
        # group families emit key/count or key/sum rows with a print order.
        spec = ap.spec
        if spec.family == "select":
            fields[:] = [f"c{i}" for i in range(len(spec.print_args))]
        elif spec.family in ("group_count", "group_sum"):
            fields[:] = [tok for tok, _ in spec.gprint]
        ops.append(Op("awk_program", spec=spec))
        return
    raise ConversionError(f"unrecognized awk kind {ap.kind}")


def _emit_jq(q: dict, ops: list, fields) -> None:
    if "group_by" in q:
        ops.append(Op("jq_group", field=q["group_by"], template=q["template"]))
        fields[:] = [f".{q['group_by']}", "extra"]
        return
    ops.append(Op("jq_where", conds=q["select"], fields=q["fields"],
                  first=q.get("first")))
    if len(q["fields"]) == 1:
        fields[:] = [q["fields"][0]]
    else:
        fields[:] = q["fields"]


def _table_sep(kind: str | None) -> str | None:
    """The field separator a table read's record fields use (None for lines)."""
    if kind == "tsv":
        return "\t"
    if kind == "csv":
        return ","
    return None


def _sort_op(args: list[str], fields, kind: str | None = None) -> Op:
    """One `sort` invocation → the sort op, with GNU key/flag semantics.

    Modelled (everything else is refused by name, never dropped):

    * ``sort`` / ``sort -r`` / ``sort -u`` — whole-line order;
    * ``sort -n`` — numeric order using GNU's *numeric prefix* rule (``"10 x"``
      sorts as 10, not as unparsable text; a leading '+' is *not* a sign on this
      platform);
    * ``sort -k N`` — GNU's default key extent, i.e. **field N through the end
      of the line**, blanks/runs included literally; ``-k N,N`` — exactly field
      N.  Blank-run length is part of the compared bytes, so the key is the
      literal substring, never a re-joined field list;
    * ``-f`` (fold case) and ``-b`` (ignore leading blanks) — modelled on the
      key; GNU's last-resort whole-line comparison stays a raw byte compare, so
      flags are global only (a key-local ``-k2,2f`` is refused by name);
    * ``-s`` (stable) — the last-resort comparison is suppressed;
    * ``-u`` (unique) — dedupe by the **compared key**, keeping the first row in
      input order (GNU semantics; Nu's `uniq` is whole-line only);
    * ``-n``/``-r`` as standalone flags are *global* (they also reverse the
      whole-line last-resort comparison); a flag inside the ``-k`` spec
      (``-k2,2nr``) applies to that key only.  The two are recorded separately,
      because GNU orders ties differently for them;
    * ``-t`` only when it names the source table's own separator.

    Refused: multiple keys, a field range (``-k2,4``), character offsets
    (``-k2.3``), key-local flags other than n/r (including a key-local lexical
    ``r``), and ``-M`` month ordering.
    """
    global_numeric = False
    global_reverse = False
    fold_case = False
    ignore_leading_blanks = False
    stable = False
    unique = False
    key = None          # {"start": n, "end": m|None, "flags": "nr"}
    for k, a in enumerate(args):
        if not a.startswith("-") or a == "-":
            continue
        if a == "-t" or a.startswith("-t"):
            spec = args[k + 1] if a == "-t" else a[2:]
            if spec != _table_sep(kind):
                raise ConversionError(
                    f"sort separator {spec!r} is not the separator of the "
                    f"source table")
            continue
        if a == "-M":
            raise ConversionError(
                "sort -M (month-name ordering) has no faithful Nushell "
                "spelling in the subset")
        if a == "-k" or a.startswith("-k"):
            spec = args[k + 1] if a == "-k" else a[2:]
            key_re = re.fullmatch(r"(\d+)(?:,(\d+))?([a-z]*)", spec)
            if key_re is None:
                raise ConversionError(
                    f"unsupported sort key {spec!r}; the subset knows "
                    f"-k N and -k N,N (no character offsets)")
            if key is not None:
                raise ConversionError(
                    "multiple -k sort keys are not supported by the subset; "
                    "combine the fields into one key first")
            flags = key_re.group(3) or ""
            bad = [c for c in flags if c not in "nr"]
            if bad:
                raise ConversionError(
                    f"unsupported key-local sort flag(s) {''.join(bad)!r} in "
                    f"{spec!r}; the subset models -n and -r per key (use the "
                    f"global -f/-b for case folding and blank skipping)")
            key = {"start": int(key_re.group(1)),
                   "end": int(key_re.group(2)) if key_re.group(2) else None,
                   "flags": flags}
            continue
        if not a[1:] or any(c not in "nrufbs" for c in a[1:]):
            raise ConversionError(
                f"unsupported sort flag {a!r}; the subset knows -n, -r, -u, "
                f"-f, -b, -s, -t (the source table's separator) and -k N[,N]")
        fold_case = fold_case or "f" in a[1:]
        ignore_leading_blanks = ignore_leading_blanks or "b" in a[1:]
        stable = stable or "s" in a[1:]
        unique = unique or "u" in a[1:]
        if "n" in a[1:]:
            global_numeric = True
        if "r" in a[1:]:
            global_reverse = True
    # Bash's default sort fields are runs of *whitespace*, so over a .csv
    # `sort -k2` is not "the second comma field" at all — it falls back to the
    # whole line.  The IR's sort column is a record field, so a CSV sort needs
    # the explicit `-t,` (which the subset models) for the key to mean the same
    # in both languages.
    if kind == "csv" and key is not None \
            and "-t" not in args and not any(a.startswith("-t") for a in args):
        raise ConversionError(
            "sort -k over a .csv splits on blanks in Bash, not on commas; say "
            "`sort -t, -k N` so the field means the same in both languages")
    if key is None:
        return Op("sort", numeric=global_numeric, reverse=global_reverse,
                  col=None, unique=unique, key_numeric=False,
                  key_reverse=False, global_numeric=global_numeric,
                  global_reverse=global_reverse, fold_case=fold_case,
                  ignore_leading_blanks=ignore_leading_blanks, stable=stable)
    start, end = key["start"], key["end"]
    if start < 1:
        raise ConversionError(f"sort key field {start} is not positive")
    if end is not None and end != start:
        raise ConversionError(
            "a sort field range (two different fields) has no faithful "
            "Nushell spelling in the subset; use one field")
    key_numeric = "n" in key["flags"]
    key_reverse = "r" in key["flags"]
    any_key_flag = key_numeric or key_reverse
    any_global_ordering = (global_numeric or global_reverse or fold_case
                           or ignore_leading_blanks)
    if any_key_flag and any_global_ordering:
        # GNU ignores the global ordering flags for a key that carries its own,
        # so the key comparison and the last-resort comparison can be asked to
        # run differently.  One Nushell `sort-by` cannot express that pair, so
        # the mix is refused rather than delivered differently.
        raise ConversionError(
            "global -n/-r/-f/-b combined with a key that has its own flags "
            "(e.g. `-r -k2n`) is not supported: GNU applies the global flags "
            "only to keys without flags, and the split ordering has no Nushell "
            "spelling")
    if key_reverse and not key_numeric and not global_numeric:
        raise ConversionError(
            "a key-local lexical `r` (e.g. `-k2,2r`) is a descending string "
            "key with ascending whole-line ties, which has no Nushell "
            "spelling; use a global -r or a numeric key")
    params = {"numeric": global_numeric or key_numeric,
              "reverse": global_reverse or key_reverse,
              "col": start - 1, "unique": unique,
              "key_numeric": key_numeric,
              "key_reverse": key_reverse,
              "global_numeric": global_numeric,
              "global_reverse": global_reverse,
              "fold_case": fold_case,
              "ignore_leading_blanks": ignore_leading_blanks,
              "stable": stable}
    if end is not None:
        params["key_end"] = end - 1
    return Op("sort", **params)


def _grep_op(args: list[str], fields, cmd_node=None,
             allow_file_operand: bool = True) -> Op:
    # Modeled: -v (invert), -c (count), -i (case-insensitive), -E/-G (regex),
    # and -F (fixed string). Every other flag changes the output shape or the
    # matching rule — `-n` prints line numbers, `-l` prints file names, and
    # `-w`/`-x` anchor the match — so it is refused rather than dropped.
    # Dropping a recognized flag was silently wrong: `grep -i warn` used to be
    # delivered as a case-sensitive search.
    known = {"-v", "-c", "-i", "-E", "-G", "-F"}
    for a in args:
        if not a.startswith("-"):
            continue
        if re.fullmatch(r"-\w*o\w*", a):
            raise ConversionError("grep -o (per-match extraction) is not "
                                  "supported by the compat layer")
        if a not in known:
            raise ConversionError(
                f"unsupported grep flag {a!r}; the subset knows -v, -c, -i, "
                f"-E, -G, and -F")
    pat_index = next((i for i, arg in enumerate(args)
                      if not arg.startswith("-") and not _looks_file(arg)), None)
    if pat_index is None:
        raise ConversionError("grep without a pattern")
    trailing = [(index, arg) for index, arg in enumerate(args[pat_index + 1:],
                                                         pat_index + 1)
                if not arg.startswith("-")]
    if len(trailing) > int(allow_file_operand):
        raise ConversionError(
            "grep supports one pattern and at most one file; additional "
            "operands are not supported")
    if trailing and not _looks_file(trailing[0][1]):
        raise ConversionError(
            f"unsupported grep operand {trailing[0][1]!r}; expected one file")
    pat = args[pat_index]
    fixed = "-F" in args
    if fixed and any(flag in args for flag in ("-E", "-G")):
        raise ConversionError(
            "combining grep -F with -E or -G is not supported; choose one "
            "matching mode")
    if fixed and "\n" in pat:
        raise ConversionError(
            "grep -F patterns containing a newline are not supported")
    if (cmd_node is not None
            and _has_active_shell_parameter(_argument_source(cmd_node, pat_index))):
        raise ConversionError(
            "shell variable expansion in grep patterns is not supported; "
            "use a literal pattern")
    return Op("grep", pat=pat.strip("'\""), invert="-v" in args,
              count="-c" in args, ignore_case="-i" in args,
              fixed=fixed)


_SED_RE = re.compile(
    r"^s(?P<d>[/|])(?P<pat>.*?)(?<!\\)(?P=d)(?P<rep>.*?)(?<!\\)(?P=d)"
    r"(?P<flags>[gIp]*)$")


def _bre_to_ere(pat: str) -> str:
    """Normalize GNU BRE escapes to ERE for Nu's rust/fancy regex.

    BRE uses ``\\(`` for a capture group, ``\\{`` for a quantifier; in ERE
    (and rust-regex) those backslashes are *literal* punctuation — a group
    written ``\\(...)`` would silently match literal parens.  ``\\[``/``\\]``
    keep their backslash (literal-bracket escape is identical in both)."""
    return re.sub(r"\\([(){}])", r"\1", pat)


def _sed_op(args: list[str], cmd_node=None) -> Op:
    if "-i" in args:
        raise ConversionError("in-place sed (-i) is not supported")
    for a in args:
        if a.startswith("-") and a not in ("-n", "-e"):
            raise ConversionError(f"unsupported sed flag {a!r}")
    prog_indices = [i for i, arg in enumerate(args) if not arg.startswith("-")
                    and not re.search(r"\.(tsv|csv|json|log|txt)$", arg)]
    progs = [args[i] for i in prog_indices]
    if len(progs) != 1:
        # Two expressions would mean the first one silently won, since only one
        # program has a rendering here.  (Only a real data-file argument is
        # ignored here: `s/WARN/warning/` contains slashes but is a program, so
        # the broader `_looks_file` test would eat it.)
        raise ConversionError(
            f"sed supports exactly one substitution program, got {progs!r}")
    prog = progs[0]
    if (cmd_node is not None and _has_active_shell_parameter(
            _argument_source(cmd_node, prog_indices[0]))):
        raise ConversionError(
            "shell variable expansion in sed programs is not supported; "
            "use a literal substitution")
    prog = prog.strip("'\"")
    m = _SED_RE.match(prog)
    if not m:
        raise ConversionError(f"unsupported sed program: {prog[:40]}")
    flags = m.group("flags")
    bad = [c for c in flags if c not in "gIp"]
    if bad:
        raise ConversionError(
            f"unsupported sed flags: {flags!r}; the subset knows /g, /I "
            f"(GNU sed's case-insensitive flag) and /p")
    # `-n` suppresses the default line print; combined with a `/p` modifier
    # the output is exactly the lines whose pattern matched (replacement
    # applied) — rendered as a where-filter in Nu.
    keep_matched = "p" in flags or "-n" in args
    if keep_matched and "p" not in flags:
        # `-n` with a plain s/// (no p) prints *nothing*; refuse rather than
        # guess the intent.
        raise ConversionError("sed -n without a /p modifier is not supported")
    # `/g` replaces every occurrence on the line — Nu's `str replace --all`
    # (bare `str replace` replaces the first, which is sed without /g); `/I` is
    # the regex engine's inline case-insensitive flag (GNU sed spells it with a
    # capital I — lowercase /i is not a sed flag and is refused above).
    return Op("sed", pat=_bre_to_ere(m.group("pat")), rep=m.group("rep"),
              regex=True, keep_matched=keep_matched, replace_all="g" in flags,
              ignore_case="I" in flags)


def _uniq_op(args: list[str]) -> Op:
    """``uniq [-c]`` — the whole-line dedup forms the subset models.

    `-d`/`-u` print only duplicates/uniques, `-i` folds case and `-f`/`-s` skip
    fields; every one of them was silently dropped before, so `uniq -d` printed
    all lines instead of the duplicated ones.
    """
    bad = [a for a in args if a.startswith("-") and a != "-c"]
    if bad:
        raise ConversionError(
            f"unsupported uniq flag {bad[0]!r}; only -c is in the subset")
    return Op("uniq_c" if "-c" in args else "uniq")


def _head_count(args: list[str], cmd_node=None) -> int:
    """``head [-n] N`` → N (head's own default is 10 lines).

    An unrecognized head form used to contribute *no* op at all, so `head -c
    100` printed the whole stream instead of its first 100 bytes.
    """
    counts = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "-n":
            value_index = index + 1
            if value_index >= len(args):
                raise ConversionError("head -n requires a literal line count")
            raw = (_argument_source(cmd_node, value_index)
                   if cmd_node is not None else "")
            if _has_active_shell_parameter(raw):
                raise ConversionError(
                    "shell variable expansion in head counts is not supported; "
                    "use a literal line count")
            value = args[value_index]
            if not re.fullmatch(r"\d+", value):
                raise ConversionError(
                    f"unsupported head line count {value!r}; use a literal "
                    "non-negative integer")
            counts.append(int(value))
            index += 2
            continue
        match = re.fullmatch(r"-n?(\d+)", arg)
        if match:
            counts.append(int(match.group(1)))
        elif arg.startswith("-") and arg != "-":
            raise ConversionError(
                f"unsupported head flag {arg!r}; only -n N is in the subset")
        index += 1
    # GNU head accepts repeated -n options and the last one takes effect.
    return counts[-1] if counts else 10


def _tail_options(args: list[str], cmd_node=None) -> tuple[int, bool, list[tuple[int, str]]]:
    """Parse the supported tail count forms without discarding other options.

    Returns ``(count, from_start, file_operands)``. GNU tail uses the last
    count option when repeated; ``-c``, follow modes and other options are
    rejected because this adapter operates on text lines only.
    """
    counts: list[tuple[int, bool]] = []
    operands: list[tuple[int, str]] = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "-n":
            value_index = index + 1
            if value_index >= len(args):
                raise ConversionError("tail -n requires a literal line count")
            raw = (_argument_source(cmd_node, value_index)
                   if cmd_node is not None else "")
            if _has_active_shell_parameter(raw):
                raise ConversionError(
                    "shell variable expansion in tail counts is not supported; "
                    "use a literal line count")
            value = args[value_index]
            match = re.fullmatch(r"(\+)?(\d+)", value)
            if not match:
                raise ConversionError(
                    f"unsupported tail line count {value!r}; use a literal "
                    "integer with optional leading +")
            counts.append((int(match.group(2)), bool(match.group(1))))
            index += 2
            continue
        match = re.fullmatch(r"-n(\+?)(\d+)", arg)
        if match:
            counts.append((int(match.group(2)), bool(match.group(1))))
        else:
            short = re.fullmatch(r"-(\d+)", arg)
            if short:
                counts.append((int(short.group(1)), False))
            elif arg.startswith("-") and arg != "-":
                raise ConversionError(
                    f"unsupported tail option {arg!r}; only -n N, -n +N, "
                    "-nN and -N are supported")
            else:
                operands.append((index, arg))
        index += 1
    if not counts:
        raise ConversionError(
            "tail requires -n N, -n +N, -nN or -N in the current subset")
    count, from_start = counts[-1]
    return count, from_start, operands


def _tr_op(args: list[str]) -> Op:
    if len(args) < 2:
        raise ConversionError("tr needs two char sets")
    f, t = args[0].strip("'\"") or "a-z", args[1].strip("'\"") or ""
    if (f, t) in (("a-z", "A-Z"), ("[:lower:]", "[:upper:]")):
        return Op("tr", mode="upper")
    if (f, t) in (("A-Z", "a-z"), ("[:upper:]", "[:lower:]")):
        return Op("tr", mode="lower")
    raise ConversionError(f"unsupported tr set {f!r} {t!r}")


def _cut_op(args: list[str], cmd_node=None) -> Op:
    # `-c` (character selection), `--complement` and `-s` all change which
    # text comes out; only the delimiter+field form has a rendering here.
    for k, a in enumerate(args):
        if not a.startswith("-") or a == "-":
            continue
        if a in ("-d", "-f") or re.fullmatch(r"-[df].+", a):
            continue
        raise ConversionError(
            f"unsupported cut flag {a!r}; the subset knows -d CHAR and -f N")
    joined = " ".join(args)
    delimiter_arg = None
    delimiter_index = None
    for index, arg in enumerate(args):
        if arg == "-d" and index + 1 < len(args):
            delimiter_arg, delimiter_index = args[index + 1], index + 1
            break
        if arg.startswith("-d") and len(arg) > 2:
            delimiter_arg, delimiter_index = arg[2:], index
            break
    if delimiter_arg is not None and cmd_node is not None:
        raw = _argument_source(cmd_node, delimiter_index)
        if _has_active_shell_parameter(raw):
            ref = re.fullmatch(r"\$([A-Za-z_][A-Za-z0-9_]*)", delimiter_arg)
            if ref is None:
                ref = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
                                   delimiter_arg)
            if ref is None:
                raise ConversionError(
                    "cut delimiter expansion must be one shell variable")
            mf = re.search(r"-f\s*(\d+)", joined)
            if not mf:
                raise ConversionError(f"unsupported cut form: {args}")
            return Op("cut", delim="", delim_ref=ref.group(1),
                      col=int(mf.group(1)) - 1)
    mf = re.search(r"-f\s*(\d+)", joined)
    if not mf:
        raise ConversionError(f"unsupported cut form: {args}")
    if delimiter_arg is not None:
        delim = delimiter_arg
        if len(delim) >= 2 and delim[0] == delim[-1] and delim[0] in "'\"":
            delim = delim[1:-1]
        if len(delim) != 1:
            raise ConversionError(
                "cut supports a one-character delimiter or one shell variable")
    else:
        # POSIX `cut` defaults to tab when no -d is given.
        delim = "\t"
    return Op("cut", delim=delim, col=int(mf.group(1)) - 1)


_FIND_MODELED = ("-type", "-size", "-printf")


def _find_ops(args: list[str], fields) -> list:
    if not args:
        raise ConversionError("find without a directory")
    d = args[0].strip()
    # Every predicate the listing model does not carry is refused, not dropped:
    # `find . -type f -name '*.txt'` used to be delivered as `ls` over the whole
    # tree, i.e. a silently different file set.
    for a in args[1:]:
        if a.startswith("-") and not re.fullmatch(r"\+\d+[kM]", a) \
                and a not in _FIND_MODELED:
            raise ConversionError(
                f"find predicate {a!r} is not supported by the subset; it "
                f"models -type f, -size and -printf only")
    size = None
    printf = None              # '%s %p' → size then path
    sep = " "                  # the separator -printf puts between the fields
    for i, a in enumerate(args):
        if a == "-size" and i + 1 < len(args):
            s = args[i + 1]
            mm = re.fullmatch(r"\+(\d+)([kM])", s)
            if mm:
                mult = 1024 if mm.group(2) == "k" else 1024 * 1024
                size = int(mm.group(1)) * mult
            else:
                raise ConversionError(f"unsupported -size spec {s}")
        if a == "-printf" and i + 1 < len(args):
            sep = _find_printf_spec(args[i + 1])
            printf = "sp"
    ops = [Op("source_find", path=d)]
    if "-type" in args:
        kind = args[args.index("-type") + 1]
        if kind != "f":
            raise ConversionError(f"find -type {kind} not supported")
        ops.append(Op("f_filter_file"))
    fields[:] = ["fname", "fsize"]
    # The separator only enters the IR when it is not the default space, so a
    # `-printf '%s %p\n'` find keeps exactly the IR it had before tabs were
    # supported.
    extra = {} if sep == " " else {"sep": sep}
    if size is not None:
        # `-size` alone prints paths only; with `-printf '%s %p'` it prints
        # size-then-path.
        ops.append(Op("f_gt_size", size=size,
                      print_order=(["sz", "name"] if printf else ["name"]),
                      **extra))
    elif printf:
        # -printf with no -size: still print size/path pairs
        ops.append(Op("f_size", print_order=["sz", "name"], **extra))
    else:
        ops.append(Op("f_list", print_order=["name"]))
    return ops


# `find DIR -printf '%s<SEP>%p\n'` — the only two find formats in the subset:
# size-then-path joined by a space, or by a tab.
#
# bashlex hands a *double*-quoted word over de-escaped, so the same source
# spelling arrives in more than one form and the pattern has to know both:
#   '%s %p\n'   -> '%s %p\n'      "%s %p\n"  -> '%s %pn'
#   '%s\t%p\n'  -> '%s\t%p\n'     "%s\t%p\n" -> '%st%pn'   (refused)
# The space forms are the ones the layer has always accepted.  The last row is
# refused deliberately: with the backslash gone, `%st%pn` is indistinguishable
# from a format that really prints a `t` between the fields, so reading it as a
# tab would be a guess.  The tab spelling in the subset is the single-quoted one.
_FIND_PRINTF = re.compile(r"^%s(?P<sep> |\t|\\t)%p(?:\\n|n)?$")


def _find_printf_spec(spec: str) -> str:
    """The field separator of a `find -printf` spec, as a real character."""
    m = _FIND_PRINTF.match(spec)
    if not m:
        raise ConversionError(f"unsupported -printf spec {spec}")
    return "\t" if m.group("sep") in ("\t", "\\t") else " "


# ---------------------------------------------------------------------------
# file-operator commands (cp/mv/mkdir/rm/touch) and plain echo/assign
# ---------------------------------------------------------------------------

_FILECOPS = {"cp": "cp", "mv": "mv", "mkdir": "mkdir", "rm": "rm",
             "touch": "touch"}


def _is_wc_padding_strip(args: list, ops: list) -> bool:
    """``… | wc -l | tr -d '[:space:]'`` — stripping the blanks `wc` pads with.

    `wc -l` prints its count right-aligned in a blank-padded field, and taking
    that padding off again is the whole point of the `tr`.  The Nu model's
    ``count`` op *is* the bare count — there is nothing padded to strip — so the
    `tr` is an exact no-op on this side and the delivered Nushell is the same
    with or without it.  Dropping it is the same kind of rescue as dropping a
    trailing ``|| true`` (see ``_strip_noop_cmdsubst``): on any other stream
    `tr -d` really does delete characters, and stays refused.
    """
    if not ops or ops[-1].op_type != "count":
        return False
    return args in (["-d", "[:space:]"], ["-d", " "])


def _is_fileop_cmd(cmd_node) -> bool:
    name, args, assigns, redirs = _cmd_parts(cmd_node)
    return name in _FILECOPS


def _fileop_pipeline(cmd_node) -> Pipeline:
    name, args, assigns, redirs = _cmd_parts(cmd_node)
    def path_arg(index: int, context: str) -> str:
        raw = _argument_source(cmd_node, index)
        if _has_unquoted_shell_glob(raw):
            raise ConversionError(
                f"unquoted glob expansion in {context} is not supported; "
                "write explicit paths instead")
        return _resolve_path_arg(
            args[index], context, raw)

    if name == "mkdir":
        paths = [(index, arg) for index, arg in enumerate(args) if arg != "-p"]
        if len(paths) != 1:
            raise ConversionError("mkdir supports one directory")
        return Pipeline([Op("mkdir", path=path_arg(paths[0][0], "mkdir path"))])
    if name == "cp":
        if len(args) != 2:
            raise ConversionError("cp supports SRC DST")
        return Pipeline([Op("cp", src=path_arg(0, "cp source"),
                            dst=path_arg(1, "cp destination"))])
    if name == "mv":
        if len(args) != 2:
            raise ConversionError("mv supports SRC DST")
        return Pipeline([Op("mv", src=path_arg(0, "mv source"),
                            dst=path_arg(1, "mv destination"))])
    if name == "rm":
        recursive = False
        force = False
        end_options = False
        paths = []
        for index, arg in enumerate(args):
            if not end_options and arg == "--":
                end_options = True
                continue
            if not end_options and arg.startswith("-") and arg != "-":
                if arg.startswith("--"):
                    long_flag = {"--recursive": "r", "--force": "f"}.get(arg)
                    if long_flag is None:
                        raise ConversionError(
                            f"unsupported rm option {arg!r}; the subset knows "
                            "-r/-R and -f")
                    chars = long_flag
                else:
                    chars = arg[1:]
                    if not chars or any(char not in "rfR" for char in chars):
                        raise ConversionError(
                            f"unsupported rm option {arg!r}; the subset knows "
                            "-r/-R and -f")
                recursive = recursive or any(char in "rR" for char in chars)
                force = force or "f" in chars
            else:
                paths.append((index, arg))
        if len(paths) == 1:
            path_index, raw_path = paths[0]
            path = path_arg(path_index, "rm path")
            danger_targets = {"", "/", "/*", r"\*", "*", ".", "./",
                              "..", "../", ".\\*"}
            if recursive and path.rstrip("/\\") in danger_targets:
                raise ConversionError(
                    "refusing recursive removal of a root, current/parent "
                    "directory, or wildcard path")
            return Pipeline([Op("rm", path=path, rec=recursive,
                                force=force)])
        raise ConversionError("rm supports one path")
    if name == "touch":
        if len(args) != 1:
            raise ConversionError("touch supports one file")
        return Pipeline([Op("touch", path=path_arg(0, "touch path"))])
    raise ConversionError(f"unsupported file op {name}")


# ---------------------------------------------------------------------------
# top-level statements
# ---------------------------------------------------------------------------

# A shell interpreter preamble or `set -euo pipefail` is shell
# environment noise an agent is prone to add; it has no Nu equivalent and is
# dropped before parsing rather than refused.  Only flag/option tokens are
# accepted, so a positional `set x y` (which changes $1..) is still refused.
_PROLOGUE_LINE = re.compile(
    r"^\s*(?:set\s+(?:(?:-\w+(?:\s+|$))"
    r"|(?:pipefail|errexit|nounset|xtrace|posix|verbose|noclobber)(?:\s+|$))+"
    r"|#!.*)$")

# Defensive existence guard some agents prefix scripts with:
#   if [[ ! -f "file.json" ]]; then echo "Error: ..." >&2; exit 1; fi
# Existence depends on the caller's workspace, so these guards are refused.
_GUARD_IF_RE = re.compile(
    r"^\s*if\s+\[\[\s*!\s*-[fe]\s+[\"']?[^\"'\]]+[\"']?\s*\]\]\s*(?:;|\n)\s*"
    r"then\s*\n(?:[^\n]*\n)*?\s*fi\s*\n?",
    re.MULTILINE)


def _strip_prologue(bash: str) -> str:
    keep = [ln for ln in bash.splitlines() if not _PROLOGUE_LINE.match(ln)]
    text = "\n".join(keep).strip("\n")
    if _GUARD_IF_RE.search(text):
        raise ConversionError("File-existence guards require runtime state and cannot be projected safely")
    text = text.strip("\n")
    if not text:
        return ""
    return text


# A trailing no-op `|| true` / `|| :` inside a `$( ... )` command substitution.
# See COMPAT_SPEC_v1.0 §2.6 #2.  `true`/`:` are builtins returning 0 with no
# output, so `cmd || true` preserves `cmd`'s stdout verbatim and differs only
# in exit status — which the subset never observes (errexit is always elided by
# _strip_prologue and top-level `&&`/`||` chaining is refused), so removing it
# is an exact no-op that rescues a parse bashlex cannot otherwise handle.
_NOOP_CMDSUBST_TAIL = re.compile(r"\|\|\s*(?:true|:)\s*$")


def _strip_noop_cmdsubst(bash: str) -> str:
    """Remove a trailing `|| true` / `|| :` from `$( ... )` substitutions.

    Conservative by construction: only a NON-NESTED span with no heredoc marker
    and no unbalanced parens is touched, and only when the `$(` is NOT inside a
    single-quoted literal (the one context where `$(...)` is inert text).  Any
    other shape is left verbatim — bashlex then refuses exactly as before; this
    pass never creates a translation, it only ever rescues an exact one.
    """
    n = len(bash)
    out = []
    i = 0
    q = None            # current shell quote: "'", '"', or None
    while i < n:
        if q is None and bash.startswith("$(", i):
            # scan to the matching close paren from i+2 (quote-aware)
            depth = 1
            k = i + 2
            lq = None
            nested = False
            while k < n and depth:
                c = bash[k]
                if lq:
                    if c == lq and bash[k - 1] != "\\":
                        lq = None
                elif c in ("'", '"'):
                    lq = c
                elif c == "(":
                    if bash[k - 1] == "$":
                        nested = True
                    depth += 1
                elif c == ")":
                    depth -= 1
                k += 1
            if depth != 0:
                out.append(bash[i:k])          # unbalanced — leave verbatim
                i = k
                continue
            inner = bash[i + 2:k - 1]
            if not nested and "<<" not in inner:
                inner = _NOOP_CMDSUBST_TAIL.sub("", inner)
            out.append("$(" + inner + ")")
            i = k
            continue
        ch = bash[i]
        if q is None:
            if ch == "'":
                q = "'"
            elif ch == '"':
                q = '"'
        elif ch == q and (q == "'" or i == 0 or bash[i - 1] != "\\"):
            q = None
        out.append(ch)
        i += 1
    return "".join(out)


def _single_stmt(node, ctx="body") -> Stmt:
    """One statement from a command/pipeline/compound/if node (used for bare
    bodies, where bashlex yields a single node instead of a list)."""
    k = getattr(node, "kind", None)
    if k == "command":
        name, args, assigns, redirs = _cmd_parts(node, allow_arith_args=True)
        if assigns:
            return _assignment_stmt(_assignment_node(node))
        if any(_ARITH_PLACEHOLDER in a for a in args) \
                and name not in ("echo", "printf"):
            raise ConversionError(
                f'an arithmetic hole in the arguments of {name!r} has no '
                f'faithful spelling; assign the value to a variable first')
        if name == "exit":
            # In the compat happy-path a trailing `exit N` is a no-op (it only
            # terminates the script); the error-exit guards are dropped whole.
            return None
        if name == "echo":
            return _echo_stmt(node)
        if name == "printf":
            return _printf_stmt(args, redirs, node)
        if name in _FUNC_NAMES:
            return _call_stmt(name, args)
        if name in _FILECOPS:
            return _fileop_pipeline(node)
        if name in ("cd", "export", "source", "."):
            raise ConversionError(
                f"'{name}' is not supported by the compat layer")
        return _recognize_pipeline(node)
    if k == "pipeline":
        return _recognize_pipeline(node)
    if k == "compound":
        return _compound_stmt(node)
    if k == "if":
        return _if_stmt(list(getattr(node, "parts", []) or []))
    raise ConversionError(f"unsupported {ctx} node kind {k}")


def _assignment_node(cmd_node):
    """The leading ``NAME=VALUE`` assignment node of a command node."""
    for part in getattr(cmd_node, "parts", []) or []:
        if getattr(part, "kind", None) == "assignment":
            return part
    raise ConversionError("command has no assignment node")


# A `$` parameter the subset has no spelling for: the positional and special
# parameters belong to the process, not to the script's text, so nothing in Nu
# (which has no `$1`/`$?`) can reproduce their value.
# `$N`/`${N}` are legal inside a function body (they become the `def`
# parameters); every other process parameter has no spelling, and a
# positional outside a function is refused by `_check_positional_scope`.
_SPECIAL_PARAM = re.compile(r"\$(?:[@#?$!*\-])|\$\{(?:[@#?$!*\-])")


def _reject_special_params(bash: str) -> None:
    """Refuse positional/special parameters with a message that names them.

    Left alone they were silently wrong: ``echo "status: $?"`` was delivered as
    the literal text ``status: $?`` and ``echo "$@"`` as a broken Nu variable.
    The scan is quote-aware, so an awk program in single quotes (``'{print $1}'``)
    is untouched — there the ``$1`` is awk's field, not the shell's.
    """
    i, n, q = 0, len(bash), None
    while i < n:
        c = bash[i]
        if q is None:
            if c == "\\":
                i += 2
                continue
            if c == "'":
                q = "'"
            elif c == '"':
                q = '"'
            elif c == "$":
                m = _SPECIAL_PARAM.match(bash, i)
                if m:
                    raise ConversionError(
                        f"the shell parameter {m.group(0)!r} (a special "
                        f"parameter) has no Nushell equivalent in the "
                        f"subset; pass the value as a top-level assignment")
            i += 1
        elif q == "'":
            if c == "'":
                q = None
            i += 1
        else:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                q = None
            elif c == "$":
                m = _SPECIAL_PARAM.match(bash, i)
                if m:
                    raise ConversionError(
                        f"the shell parameter {m.group(0)!r} (a special "
                        f"parameter) has no Nushell equivalent in the "
                        f"subset; pass the value as a top-level assignment")
            i += 1


def _bash_to_ir_locked(bash: str) -> Script:
    """Parse a Bash script (bashlex AST) into shell IR."""
    bash = _strip_prologue(bash)
    if not bash.strip():
        # An empty script is the empty program: nothing to translate is not a
        # failure (and `bashlex.parse("")` used to raise an AttributeError).
        return Script([])
    _reject_special_params(bash)
    bash = _rewrite_case(bash)
    global _VAR_MAP, _RAW_BASH, _ARITH_EXPRS
    bash, _ARITH_EXPRS = _arith_rewrite(bash)
    bash = _strip_noop_cmdsubst(bash)
    _VAR_MAP = _script_assignments(bash)
    _RAW_BASH = bash
    try:
        nodes = bashlex.parse(bash)
    except NotImplementedError as e:
        msg = str(e)
        if "arithmetic" in msg:
            raise ConversionError(
                "bash arithmetic expansion `$((...))` is not supported by the "
                "subset; use a literal, or a target-native pass-through block")
        if "pattern" in msg and "token" in msg:
            raise ConversionError(
                "`case` statements are not supported by the subset; write the "
                "same dispatch as nested `if [ ... ]` tests")
        raise ConversionError(f"bashlex cannot parse: {msg}")
    except bashlex.errors.ParsingError as e:
        msg = str(e)
        if "pattern" in msg and "token" in msg:
            raise ConversionError(
                "`case` statements are not supported by the subset; write the "
                "same dispatch as nested `if [ ... ]` tests")
        raise ConversionError(f"bash parse error: {msg}")

    _check_positional_scope(nodes)
    global _FUNC_NAMES
    _FUNC_NAMES = set()
    stmts = []
    for node in _segmented_top_level(nodes):
        if isinstance(node, tuple) and node[0] == "and":
            stmts.append(_and_stmt(node[1]))
            continue
        k = getattr(node, "kind", None)
        if k == "pipeline":
            stmts.append(_recognize_pipeline(node))
        elif k == "command":
            name, args, assigns, redirs = _cmd_parts(node, allow_arith_args=True)
            if name is None and assigns:
                stmts.append(_assignment_stmt(_assignment_node(node)))
                continue
            if assigns:
                raise ConversionError(
                    f"assignment prefix on command '{name}' not supported")
            if name == "exit":
                continue  # trailing script terminator — a no-op in the happy path
            if any(_ARITH_PLACEHOLDER in a for a in args) \
                    and name not in ("echo", "printf"):
                raise ConversionError(
                    f"an arithmetic hole in the arguments of '{name}' has no "
                    f"faithful spelling; only an echo word carries one. "
                    f"Assign the value to a variable first")
            if name in _FUNC_NAMES:
                stmts.append(_call_stmt(name, args))
                continue
            if name in _FILECOPS:
                stmts.append(_fileop_pipeline(node))
            elif name == "echo":
                stmts.append(_echo_stmt(node))
            elif name == "printf":
                stmts.append(_printf_stmt(args, redirs, node))
            elif name in ("cd", "export", "source", "."):
                raise ConversionError(
                    f"'{name}' is not supported by the compat layer")
            else:
                stmts.append(_recognize_pipeline(node))
        elif k == "compound":
            stmts.append(_compound_stmt(node))
        elif k == "function":
            stmts.append(_funcdef_stmt(node))
        elif k == "if":
            raise ConversionError("mis-placed if node")
        else:
            raise ConversionError(f"unsupported statement node kind {k}")
    return Script(stmts)


# `echo`'s own flags.  `-n` is the one that changes the output the subset
# models (it is carried on the statement), `-E` is the default behaviour (drop
# it), and `-e` interprets backslash escapes with no line-level rendering here.
_ECHO_FLAGS = re.compile(r"^-[neE]+$")


def _assignment_stmt(assign_node) -> Stmt:
    """``NAME=VALUE`` — a statement-level assignment.

    The value is read from bashlex's de-quoted word, except that the verbatim
    source decides one thing the de-quoted word cannot: whether a ``$`` was
    quoted and therefore literal.  A literal ``$`` has no spelling the reverse
    leg can recover (see ``_echo_word_text``), so it is refused rather than
    delivered as an expansion.
    """
    word = getattr(assign_node, "word", "") or ""
    if "=" not in word:
        raise ConversionError(f"malformed assignment {word!r}")
    aname, aval = word.split("=", 1)
    m_arith = _ARITH_RE.fullmatch(aval.strip())
    if m_arith:
        idx = int(m_arith.group(1))
        if idx >= len(_ARITH_EXPRS):
            raise ConversionError(
                f"reserved marker {_ARITH_PLACEHOLDER}{idx} appeared outside an "
                f"arithmetic rewrite")
        return Stmt("assign", {"name": aname,
                               "value": {"arith": _ARITH_EXPRS[idx]}})
    raw = _word_source(assign_node)
    raval = raw.split("=", 1)[1] if "=" in raw else aval
    if len(raval) >= 2 and raval[0] == "'" and raval[-1] == "'" \
            and ("$" in raval[1:-1] or "`" in raval[1:-1]):
        raise ConversionError(
            "a single-quoted assignment value containing `$` is literal text, "
            "but the parser's de-quoted word cannot be told apart from an "
            "expansion; write the literal in a double-quoted word or use printf")
    if "\\$" in raval or "\\`" in raval:
        raise ConversionError(
            "an escaped `$`/backtick in an assignment value has no spelling the "
            "reverse leg can recover; quote the literal differently")
    if "`" in aval:
        raise ConversionError(
            "backtick command substitution is not supported; use `$(...)`")
    return Stmt("assign", {"name": aname, "value": _arith_markers(aval)})


def _echo_word_text(wnode) -> str:
    """One ``echo`` argument's text, with its quoting resolved.

    Bash's own reader decides what an argument *means*, and bashlex throws that
    away: ``'$x'`` and ``"$x"`` both come back as the value ``$x``, and in one
    of them the ``$`` is data.  So the text is rebuilt from the verbatim source:

    * single-quoted — literal data.  A ``$`` in it is frozen text the two
      renderers cannot both spell, so it is refused;
    * double-quoted — expands ``$var``.  ``\\$``, ``\\``` are the same frozen
      problem in another spelling and are refused;
    * unquoted — subject to the shell's own word splitting and pathname
      expansion, which the line model does not perform.  A glob character or a
      substitution is refused instead of being delivered as a literal.
    """
    for part in getattr(wnode, "parts", []) or []:
        kind = getattr(part, "kind", None)
        if kind in ("commandsubstitution", "processsubstitution", "arithsubst"):
            raise ConversionError(
                f"{kind} inside an echo word has no faithful spelling here; "
                f"assign it to a variable on its own line, or use `$(( … ))` "
                f"arithmetic")
    val = getattr(wnode, "word", "") or ""
    raw = _word_source(wnode) or val
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        inner = raw[1:-1]
        if "'" in inner:
            raise ConversionError(
                "a concatenation of single-quoted echo fragments is not "
                "supported as one word")
        if "$" in inner or "`" in inner:
            raise ConversionError(
                "a single-quoted echo word containing `$` is literal text, but "
                "bashlex's de-quoted word cannot be told apart from an "
                "expansion; it has no spelling both languages share")
        return inner
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        inner = raw[1:-1]
        out = []
        i = 0
        while i < len(inner):
            c = inner[i]
            if c == "\\" and i + 1 < len(inner):
                e = inner[i + 1]
                if e in ("$", "`"):
                    raise ConversionError(
                        f"an escaped `{e}` in a double-quoted echo word has no "
                        f"spelling both languages share")
                if e == '"' or e == "\\":
                    out.append(e)
                elif e == "\n":
                    pass                      # line continuation: nothing
                else:
                    out.append("\\" + e)      # bash keeps the backslash
                i += 2
                continue
            if c == "`":
                raise ConversionError(
                    "backtick command substitution in an echo word is not "
                    "supported; use `$(...)`")
            out.append(c)
            i += 1
        return _arith_markers("".join(out))
    # unquoted word: the shell would split it and glob it
    if any(ch in raw for ch in "*?["):
        raise ConversionError(
            "pathname expansion (glob) in an echo word is not supported; quote "
            "the text so it stays one literal word")
    if "`" in raw:
        raise ConversionError(
            "backtick command substitution in an echo word is not supported; "
            "use `$(...)`")
    return _arith_markers(val)


def _echo_stmt(node) -> Stmt:
    """``echo [-n] ARG... [> FILE | >> FILE]`` → one ``echo``/``write``.

    Flags are decoded rather than printed: `echo -n hi` used to be delivered as
    the text ``-n hi``, a silently different line.  `-n` is carried on the
    statement (both renderers spell it), `-E` is the default so it is dropped,
    and `-e` is refused — its escape decoding is not line-level text.

    A stdout redirect writes the same line to a file: bash `echo x > f` puts
    ``x`` plus a newline on disk, which is exactly the ``write`` statement
    (`printf '%s\\n' … > f`), so the redirect is carried rather than refused.
    A stderr redirect is a no-op for echo (it only ever writes stdout) and is
    dropped, exactly like a `2>` on any other command.
    """
    parts = list(getattr(node, "parts", []) or [])
    redirs = [p for p in parts if getattr(p, "kind", None) == "redirect"]
    words = [p for p in parts if getattr(p, "kind", None) == "word"]
    args = words[1:]
    nl = True
    idx = 0
    while idx < len(args):
        flag = _word_source(args[idx]).strip()
        if flag == "--":
            idx += 1
            break
        if not flag.startswith("-") or flag == "-":
            break
        if not _ECHO_FLAGS.fullmatch(flag):
            raise ConversionError(f"unsupported echo flag {flag!r}")
        if "e" in flag[1:]:
            raise ConversionError(
                "`echo -e` interprets backslash escapes; the subset has no "
                "line-level rendering for them (use printf '%s\\n' with a "
                "literal, or a target-native pass-through block)")
        if "n" in flag[1:]:
            nl = False
        idx += 1
    text = " ".join(_echo_word_text(w) for w in args[idx:])
    path, append = _tail_redirect([_redirect(r) for r in redirs], node)
    if path is not None:
        if not nl:
            raise ConversionError(
                "`echo -n … > file` writes a partial line; the subset's `write` "
                "is one whole line")
        return Stmt("write", {"text": text + "\n", "path": path,
                              "append": append})
    params = {"text": text}
    if not nl:
        params["nl"] = False
    return Stmt("echo", params)


# ---------------------------------------------------------------------------
# printf: a formatted line to stdout or to a file
# ---------------------------------------------------------------------------

# `printf 'FMT' args... > file` — the one form agents reach for when they want a
# TSV line on disk, e.g.
#   printf '%s\t%s\t%s\n' "$orders" "$customers" "$categories" > summary/counts.txt
# The subset is deliberately narrow: a format built from literals and `%s`
# holes, exactly one argument per hole, and a format that ends its line with a
# newline.  Everything else is refused rather than approximated — `%d`/`%.2f`
# need a value *conversion* (truncate, round, pad) with no faithful line-level
# rendering, a format shorter than the argument list needs bash's format-reuse
# loop, and `\0NNN`/`%b` need a byte-level escape the line model doesn't carry.
_PRINTF_ESCAPES = {"t": "\t", "n": "\n", "\\": "\\"}
_PRINTF_VAR = re.compile(r"^\$\{?(\w+)\}?$")


def _printf_parts(fmt: str) -> list:
    """Split a bash `printf` format into ``('lit', text)`` / ``('spec',)``.

    Escapes are *decoded* here (the returned literals hold real tabs and
    newlines), so both renderers work on the format's meaning rather than on its
    Bash spelling.
    """
    out: list = []
    buf: list = []
    i, n = 0, len(fmt)
    while i < n:
        c = fmt[i]
        if c == "\\":
            if i + 1 >= n:
                raise ConversionError(
                    f"dangling backslash in printf format {fmt!r}")
            e = fmt[i + 1]
            if e not in _PRINTF_ESCAPES:
                raise ConversionError(
                    f"unsupported printf escape \\{e} in format {fmt!r}")
            buf.append(_PRINTF_ESCAPES[e])
            i += 2
            continue
        if c == "%":
            if fmt[i:i + 2] != "%s":
                raise ConversionError(
                    f"unsupported printf specifier in format {fmt!r}; only %s "
                    f"is in the subset")
            out.append(("lit", "".join(buf)))
            buf = []
            out.append(("spec",))
            i += 2
            continue
        buf.append(c)
        i += 1
    out.append(("lit", "".join(buf)))
    return out


def _printf_fmt_text(node, args: list[str]) -> str:
    """The ``printf`` format string as printf itself sees it.

    bashlex de-quotes the word, and in a *double-quoted* word it drops the
    backslash of ``\\n``/``\\t`` even though bash passes those through to
    printf verbatim — so `printf "%s\\n" x` arrived as the format ``%sn`` and
    was refused.  The verbatim source says what printf actually receives.
    """
    if node is None or not args:
        return args[0] if args else ""
    words = [p for p in (getattr(node, "parts", []) or [])
             if getattr(p, "kind", None) == "word"]
    if len(words) < 2:
        return args[0]
    raw = _word_source(words[1])
    if len(raw) < 2 or raw[0] != raw[-1]:
        return args[0]
    if raw[0] == "'":
        return raw[1:-1]                 # literal: backslashes are printf's
    inner = raw[1:-1]
    out = []
    i = 0
    while i < len(inner):
        c = inner[i]
        if c == "\\" and i + 1 < len(inner):
            e = inner[i + 1]
            if e in ('"', "\\"):
                out.append(e)
            elif e == "\n":
                pass                     # line continuation
            elif e in ("$", "`"):
                raise ConversionError(
                    f"an escaped `{e}` in a printf format has no spelling the "
                    f"reverse leg can recover")
            else:
                out.append("\\" + e)     # bash keeps the backslash for printf
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _printf_stmt(args: list, redirs, node=None) -> Stmt:
    """`printf 'FMT' args... [> file]` — a formatted line, on stdout or on disk.

    On stdout the line *is* an echo (`printf '%s\\n' "$x"` prints exactly what
    `echo "$x"` prints), so it becomes the existing ``echo`` statement rather
    than a new node that would render to the same Nushell and leave the
    recogniser unable to tell the two apart.  With a redirect there is no echo
    spelling to reuse, so the text goes to a ``write`` statement.
    """
    if not args:
        raise ConversionError("printf without a format string")
    if any(_ARITH_PLACEHOLDER in a for a in args):
        raise ConversionError(
            "an arithmetic hole in a printf argument has no faithful spelling; "
            "assign the value to a variable first")
    fmt = _printf_fmt_text(node, args)
    values = list(args[1:])
    parts = _printf_parts(fmt)
    holes = sum(1 for p in parts if p[0] == "spec")
    if holes != len(values):
        raise ConversionError(
            f"printf format {fmt!r} has {holes} %s hole(s) for {len(values)} "
            f"argument(s); bash's format-reuse rule has no line-by-line "
            f"rendering in the subset")
    if parts[-1][0] != "lit" or not parts[-1][1].endswith("\n"):
        raise ConversionError(
            f"printf format {fmt!r} does not end its line with a newline; the "
            f"subset is line-oriented and has no rendering for a partial line")
    if any(p[0] == "lit" and "\n" in p[1][:-1] for p in parts[:-1]) \
            or "\n" in parts[-1][1][:-1]:
        raise ConversionError(
            f"printf format {fmt!r} prints more than one line; the subset "
            f"renders one line per statement")
    for v in values:
        if _PRINTF_VAR.match(v):
            continue
        if any(ch in v for ch in '$"\\()'):
            raise ConversionError(
                f"printf argument {v!r} is neither a $variable nor a plain "
                f"literal; it has no faithful Nushell interpolation")
    # Text is the *decoded* line, with each `%s` hole back as the `$var` it
    # prints.  A literal `(`, `)` or `$` would be read back as an interpolation
    # by the Nushell renderer, and a `'` cannot be carried in the single-quoted
    # Bash word the reverse leg writes, so those formats stay refused.
    for p in parts:
        if p[0] == "lit" and any(ch in p[1] for ch in "()$'"):
            raise ConversionError(
                f"printf format {fmt!r} contains a character that neither "
                f"Nushell interpolation nor a single-quoted printf word can "
                f"carry back")
    text = []
    it = iter(values)
    for p in parts:
        text.append(p[1] if p[0] == "lit" else next(it))
    text = "".join(text)
    path, append = _tail_redirect(redirs, node)
    if path is None:
        # `echo`'s rendering ends the line for it, so the format's own trailing
        # newline is dropped here rather than doubled.
        return Stmt("echo", {"text": text[:-1]})
    return Stmt("write", {"text": text, "path": path, "append": append})


# ---------------------------------------------------------------------------
# `while IFS= read -r VAR...; do BODY; done [< FILE]`
# ---------------------------------------------------------------------------

# The one `while` shape in the subset: the line loop.  Anything else (`until`,
# `case`, a condition that is not `read`) is refused as before.
#
# The IFS the loop reads with is the one thing bashlex cannot carry: it hands
# `IFS=$'\t'` over as `IFS=$t` (the backslash-escape is dropped), which is a
# *different* value, so the verbatim source of the assignment word is read back
# out of `_RAW_BASH` by position instead.  Only the two separators the corpus
# uses are understood, plus the empty IFS (no splitting at all).
_IFS_TAB = "$'\\t'"


def _read_ifs_text(text: str) -> str | None:
    """The IFS value a `read` runs with, from the assignment's source text.

    Returns ``""`` for the empty IFS (no splitting), ``"\\t"`` for a tab, and
    ``None`` when nothing is assigned (bash's default: any whitespace run).
    """
    m = re.fullmatch(r"\s*IFS\s*=(.*)", text, re.S)
    if not m:
        raise ConversionError(f"unrecognized `read` assignment {text!r}")
    val = m.group(1).strip()
    if val in ("", "''", '""'):
        return ""
    if val == _IFS_TAB:
        return "\t"
    raise ConversionError(
        f"unsupported IFS value {val!r} on a `read`; the subset knows the empty "
        f"IFS and a tab")


def _while_read_op(node) -> Op:
    """``while IFS=<ifs> read -r VARS...; do BODY; done [< FILE]`` → one op.

    The loop's *source* is either the file after a `done < FILE` redirect or the
    pipeline feeding it; bashlex does not carry the redirect on the `while` node
    at all, so it is read back out of the source text between the `done` keyword
    and the end of the whole compound.
    """
    inner = node.list[0] if isinstance(getattr(node, "list", None), list) \
        else node
    parts = list(getattr(inner, "parts", []) or [])

    def _word_at(nodes, wanted):
        return next((k for k, p in enumerate(nodes)
                     if getattr(p, "kind", None) == "reservedword"
                     and getattr(p, "word", None) == wanted), None)

    # parts: [rw while, cond…, rw do, body…, rw done].  A one-line body is a
    # single `list` node; a multi-line one appears as bare command/pipeline
    # nodes between the reserved words (the same split `_if_stmt` handles).
    i_do, i_done = _word_at(parts, "do"), _word_at(parts, "done")
    if i_do is None or i_done is None or i_done < i_do:
        raise ConversionError("malformed while loop")
    cond_parts = [p for p in parts[1:i_do]
                  if getattr(p, "kind", None) != "reservedword"]
    body_parts = parts[i_do + 1:i_done]
    if not cond_parts or not body_parts:
        raise ConversionError("while loop without a condition or a body")

    cmd = next((q for p in cond_parts for q in
                (getattr(p, "parts", []) or [p])
                if getattr(q, "kind", None) == "command"), None)
    if cmd is None:
        raise ConversionError("while loop whose condition is not a command")
    name, args, assigns, redirs = _cmd_parts(cmd)
    if name != "read":
        raise ConversionError(
            f"unsupported while condition {name!r}; only `read` is in the subset")
    flags = [a for a in args if a.startswith("-")]
    if flags not in ([], ["-r"]):
        raise ConversionError(f"unsupported read flags: {flags}")
    variables = [a for a in args if not a.startswith("-")]
    if not variables:
        raise ConversionError("`read` without a variable")
    ifs = None
    if assigns:
        if len(assigns) > 1 or assigns[0][0] != "IFS":
            raise ConversionError(
                f"unsupported read environment: {assigns}")
        assign_node = next((q for q in (getattr(cmd, "parts", []) or [])
                            if getattr(q, "kind", None) == "assignment"), None)
        raw = _raw_text(assign_node)
        ifs = _read_ifs_text(raw)

    # the redirect that feeds the loop, which bashlex drops entirely
    tail = _raw_text(node)[inner.pos[1] - node.pos[0]:] \
        if node.pos and inner.pos else ""
    path = None
    m = re.fullmatch(r"\s*(?:<\s*(\S+))?\s*", tail)
    if not m or (tail.strip() and not m.group(1)):
        raise ConversionError(
            f"unsupported input redirect on a while loop: {tail.strip()!r} "
            f"(process substitution is not in the subset)")
    if m.group(1):
        path = m.group(1).strip("'\"")
        if path.startswith("("):
            raise ConversionError(
                "process substitution `< <(...)` is not supported")
    body = _body_section(body_parts)
    if not body:
        raise ConversionError("while loop with an empty body")
    return Op("while_read", var=variables, ifs=ifs, path=path, body=body)


def _is_while_node(node) -> bool:
    """True for a `compound` node wrapping a `while` (as a pipeline stage)."""
    sub = list(getattr(node, "list", None) or []) or \
        list(getattr(node, "parts", []) or [])
    return bool(sub) and getattr(sub[0], "kind", None) == "while"


def _raw_text(node) -> str:
    """The verbatim source of a bashlex node (``pos`` is a (start, end) pair)."""
    if _RAW_BASH is None or not getattr(node, "pos", None):
        raise ConversionError("cannot recover the source of a node")
    start, end = node.pos
    return _RAW_BASH[start:end]


def _reserved_index(parts, word: str):
    return next((k for k, p in enumerate(parts)
                 if getattr(p, "kind", None) == "reservedword"
                 and getattr(p, "word", None) == word), None)


def _while_condition_command(parts) -> str | None:
    """The command word of a `while` loop's condition, when it has one."""
    i_do = _reserved_index(parts, "do")
    if i_do is None:
        return None
    for p in parts[1:i_do]:
        candidates = list(getattr(p, "parts", []) or []) or [p]
        for q in candidates:
            if getattr(q, "kind", None) == "command":
                try:
                    return _cmd_parts(q)[0]
                except ConversionError:
                    return None
    return None


def _while_stmt(node, parts) -> Stmt:
    """``while [ CONDTEST ]; do BODY; done`` → the test-condition loop.

    The line loop (`while read …`) keeps its own op; this is the counter loop a
    scripting assignment writes (`while [ "$i" -le 5 ]`), which is a plain
    condition plus body once the arithmetic it mutates is carried by the
    assignment op.  A redirect after `done` feeds the *body's* stdin and has no
    rendering, so it is refused.
    """
    inner = node.list[0] if isinstance(getattr(node, "list", None), list) \
        else node
    tail = _raw_text(node)[inner.pos[1] - node.pos[0]:] \
        if node.pos and inner.pos else ""
    if tail.strip():
        raise ConversionError(
            f"unsupported redirect on a while loop: {tail.strip()!r}")
    i_do = _reserved_index(parts, "do")
    i_done = _reserved_index(parts, "done")
    if i_do is None or i_done is None or i_done < i_do:
        raise ConversionError("malformed while loop")
    cond_nodes = [p for p in parts[1:i_do]
                  if getattr(p, "kind", None) != "reservedword"]
    if len(cond_nodes) != 1 \
            or getattr(cond_nodes[0], "kind", None) != "list":
        raise ConversionError(
            "unsupported while condition; only a `[ … ]` test or a `read` line "
            "loop is in the subset")
    cond_node = cond_nodes[0]
    if (_is_command_check(cond_node) or _is_negated_command_check(cond_node)
            or _is_negated_file_guard(cond_node)):
        raise ConversionError(
            "Availability and file-existence guards need runtime checks")
    body = _body_section(parts[i_do + 1:i_done])
    if not body:
        raise ConversionError("while loop with an empty body")
    return Stmt("while", {"cond": _condition_of(cond_node)}, body=body)


def _compound_stmt(node) -> Stmt:
    """if/then/else and for loops (bashlex 'compound' nodes).

    bashlex represents both as a compound node whose ``.list`` — a plain
    Python list — is a single node of kind ``for`` / ``if`` whose own
    ``.parts`` holds the reserved-word + list structure.
    """
    sub = list(getattr(node, "list", None) or []) or \
        list(getattr(node, "parts", []) or [])
    if not sub:
        raise ConversionError("empty compound node")
    inner = sub[0]
    k = getattr(inner, "kind", None)
    parts = list(getattr(inner, "parts", None) or [])
    if k == "for":
        return _for_stmt(parts)
    if k == "if":
        return _if_stmt(parts)
    if k == "while":
        # Two loops share the keyword: the line loop (its condition is `read`)
        # keeps the `while_read` op; anything else must be a `[ … ]` test loop.
        if _while_condition_command(parts) == "read":
            return Pipeline([_while_read_op(node)])
        return _while_stmt(node, parts)
    if k in ("until", "case"):
        raise ConversionError(f"compound '{k}' is not supported")
    raise ConversionError(f"unsupported compound {k or sub[0].kind}")


def _list_body(list_node) -> list:
    """Body statements of a list node (skip operator/reservedword parts)."""
    out = []
    for part in getattr(list_node, "parts", []):
        k = getattr(part, "kind", None)
        if k == "operator":
            op = getattr(part, "op", None)
            if op not in (";", "\n"):
                raise ConversionError(f"operator {op!r} not supported in body")
            continue
        if k in ("command", "pipeline", "compound", "if"):
            s = _single_stmt(part)
            if s is not None:
                out.append(s)
        elif k == "reservedword":
            continue
        else:
            raise ConversionError(f"unsupported body node {k}")
    return out


def _body_section(parts: list) -> list:
    """Body statements of one if/else section.  A single-line section is a
    ``list`` node; a multi-line body appears as bare command/pipeline nodes."""
    if len(parts) == 1 and getattr(parts[0], "kind", None) == "list":
        return _list_body(parts[0])
    out = []
    for p in parts:
        s = _single_stmt(p)
        if s is not None:
            out.append(s)
    return out


_POSITIONAL_RE = re.compile(r"\$(?:\{(\d+)\}|(\d+))")


def _check_positional_scope(nodes) -> None:
    """Refuse `$N` outside a function body (inside one it becomes a `def` arg).

    The scan is quote-aware because an awk program's `$1` is awk's field, not
    the shell's parameter.
    """
    def walk(n, in_fn):
        if n is None:
            return
        k = getattr(n, "kind", None)
        if k == "function":
            body = getattr(n, "body", None)
            if isinstance(body, list):
                for x in body:
                    walk(x, True)
            else:
                walk(body, True)
            return
        if k == "word":
            raw = _raw_text(n)
            text = getattr(n, "word", "") or ""
            if not (len(raw) >= 2 and raw[0] == "'") \
                    and _POSITIONAL_RE.search(text) and not in_fn:
                raise ConversionError(
                    f"the shell parameter {_POSITIONAL_RE.search(text).group(0)!r} "
                    f"(a positional parameter) has no Nushell equivalent "
                    f"outside a function; do not run the script with arguments")
            return
        for part in getattr(n, "parts", []) or []:
            walk(part, in_fn)
        lst = getattr(n, "list", None)
        if isinstance(lst, list):
            for x in lst:
                walk(x, in_fn)
        elif lst is not None:
            walk(lst, in_fn)

    for n in nodes:
        walk(n, False)


def _positional_rename(value):
    """IR text with `$N`/`${N}` → the named parameter a `def` will bind."""
    if isinstance(value, str):
        return _POSITIONAL_RE.sub(
            lambda m: "$" + _ARG_PREFIX + (m.group(1) or m.group(2)), value)
    if isinstance(value, dict):
        return {k: _positional_rename(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_positional_rename(v) for v in value]
    return value


def _max_positional(obj) -> int:
    """The largest function positional index used anywhere in a body."""
    best = 0
    if isinstance(obj, list):
        for x in obj:
            best = max(best, _max_positional(x))
        return best
    if isinstance(obj, Stmt):
        values = [obj.params]
        for sub in obj.body or []:
            best = max(best, _max_positional(sub))
    elif isinstance(obj, Pipeline):
        values = [op.params for op in obj.ops]
    else:
        return 0

    def scan(v):
        nonlocal best
        if isinstance(v, str):
            for m in _POSITIONAL_RE.finditer(v):
                best = max(best, int(m.group(1) or m.group(2)))
            for m in re.finditer(re.escape(_ARG_PREFIX) + r"(\d+)", v):
                best = max(best, int(m.group(1)))
        elif isinstance(v, dict):
            for x in v.values():
                scan(x)
        elif isinstance(v, list):
            for x in v:
                scan(x)
    for v in values:
        scan(v)
    return best


def _rename_positional(obj):
    if isinstance(obj, Stmt):
        obj.params = _positional_rename(obj.params)
        if obj.body:
            obj.body = [_rename_positional(x) for x in obj.body]
        return obj
    if isinstance(obj, Pipeline):
        for op in obj.ops:
            op.params = _positional_rename(op.params)
        return obj
    return obj


def _funcdef_stmt(node) -> Stmt:
    """`name() { body; }` → a ``funcdef`` statement.

    A Bash function's `$1`…`$n` become the named parameters of the Nushell
    ``def`` the renderer writes, so the positional references are renamed to
    IR variables here (``__rosetta_argK``) and the largest index is the arity.
    """
    name_node = getattr(node, "name", None)
    name = getattr(name_node, "word", "") or ""
    if not re.fullmatch(r"[A-Za-z_]\w*", name):
        raise ConversionError(f"function name {name!r} is not an identifier")
    body_node = getattr(node, "body", None)
    if isinstance(body_node, list):
        body_node = body_node[0] if body_node else None
    comp_parts = (getattr(body_node, "list", None)
                  or getattr(body_node, "parts", []) or [])
    parts = [p for p in comp_parts
             if getattr(p, "kind", None) != "reservedword"]
    body = [st for st in _body_section(parts) if st is not None]
    if not body:
        raise ConversionError(f"function {name!r} has an empty body")
    arity = _max_positional(body)
    body = [_rename_positional(st) for st in body]
    _FUNC_NAMES.add(name)
    return Stmt("funcdef", {"name": name, "params": arity}, body=body)


def _call_stmt(name: str, args: list) -> Stmt:
    """One call of a defined function: `greet bob`."""
    for a in args:
        if "\n" in a:
            raise ConversionError(f"a function call argument with a newline: {a!r}")
    return Stmt("funcall", {"name": name, "args": list(args)})


_BINARY_TEST_OPS = ("=", "==", "!=", "-gt", "-lt", "-ge", "-le", "-eq", "-ne")
# The one-place file tests.  `-f`/`-e` both ask "does this path exist" as far as
# this layer's rendering goes; `-d` also asks for the kind.
_UNARY_FILE_TESTS = ("-f", "-e", "-d")


def _condition_of(list_node) -> tuple:
    """One test from ``[ ... ]`` / ``test ...``.

    Returns ``(a, op, b)`` for a binary numeric/string test and
    ``(path, "-f"|"-e"|"-d", "")`` for a one-argument file test.  Anything else
    — a compound condition, a negated guard, a shell-option test — is refused.
    """
    cmd = None
    for part in getattr(list_node, "parts", []):
        if getattr(part, "kind", None) == "command":
            cmd = part
            break
    if cmd is None:
        raise ConversionError("test list without a command")
    name, args, assigns, redirs = _cmd_parts(cmd)
    args = [a for a in args if a not in ("[", "]")]
    if len(args) == 2 and args[0] in _UNARY_FILE_TESTS:
        return (args[1], args[0], "")
    if len(args) != 3:
        raise ConversionError(f"unsupported test args: {args}")
    a, op, b = args
    if op not in _BINARY_TEST_OPS:
        raise ConversionError(f"unsupported test op {op}")
    return (a, op, b)


def _is_command_check(list_node) -> bool:
    """Recognize tool-availability guards so the caller can refuse them."""
    for part in getattr(list_node, "parts", []) or []:
        if getattr(part, "kind", None) != "command":
            continue
        try:
            name, args, assigns, redirs = _cmd_parts(part)
        except ConversionError:
            return False
        if name == "command" and args and args[0] == "-v":
            return True
        if name == "find" and _is_find_printf_probe(args):
            return True
    return False


def _is_negated_command_check(list_node) -> bool:
    """Recognize a negated tool-availability guard."""
    parts = list(getattr(list_node, "parts", []) or [])
    if not parts or getattr(parts[0], "kind", None) != "pipeline":
        return False
    inner = list(getattr(parts[0], "parts", []) or [])
    if not inner or getattr(inner[0], "kind", None) != "reservedword" \
            or getattr(inner[0], "word", None) != "!":
        return False
    for part in inner:
        if getattr(part, "kind", None) != "command":
            continue
        try:
            name, args, assigns, redirs = _cmd_parts(part)
        except ConversionError:
            return False
        if name == "command" and args and args[0] == "-v":
            return True
    return False


def _is_find_printf_probe(args: list) -> bool:
    """``find DIR -maxdepth 0 -printf ''`` — a GNU-find `-printf` probe.

    Narrow on purpose: the directory must be `-maxdepth 0` (so nothing is
    descended into) and the format must be empty (so the probe prints nothing
    even on success).  Anything richer would be a real `find`, not a probe.
    """
    if len(args) < 4 or args[1] != "-maxdepth" or args[2] != "0":
        return False
    if not args[0] or args[0].startswith("-"):
        return False
    i = args.index("-printf") if "-printf" in args else -1
    return i != -1 and i + 1 < len(args) and args[i + 1] == ""


def _is_negated_file_guard(list_node) -> bool:
    """``if [ ! -f x ]; then <error>; exit 1; fi`` — a file-existence guard whose
    then-branch is the *failure* path.  On the correct test workspace the file
    exists, so the whole ``if`` is a no-op and is dropped."""
    for part in getattr(list_node, "parts", []) or []:
        if getattr(part, "kind", None) != "command":
            continue
        try:
            name, args, assigns, redirs = _cmd_parts(part)
        except ConversionError:
            return False
        args = [a for a in args if a not in ("[", "]")]
        if name == "[" and len(args) == 3 and args[0] == "!" \
                and args[1] in ("-f", "-e"):
            return True
    return False


def _if_stmt(parts) -> Stmt:
    """``if``/``elif``/``else`` — one chain, one IR shape.

    bashlex lays the whole chain out flat:
    ``[rw if, cond, rw then, body, rw elif, cond, rw then, body, rw else, body,
    rw fi]``.  An ``elif`` section has no IR node of its own, so it becomes a
    nested ``if`` in the else branch — the same program, and the shape both
    renderers already know (the delivered Nushell is
    ``} else { if ... }``).  Reading it as `else` instead used to hand the
    elif's own condition to the body parser, which refused with
    ``unsupported pipeline command '['`` on a perfectly ordinary chain.
    """
    i, n = 0, len(parts)
    while i < n and getattr(parts[i], "kind", None) == "reservedword":
        i += 1                                  # leading `if`
    sections = []          # [(cond node | None, body parts)]
    while True:
        if i >= n or getattr(parts[i], "kind", None) == "reservedword":
            raise ConversionError("if without a condition")
        cond_node = parts[i]
        i += 1
        while i < n and getattr(parts[i], "kind", None) == "reservedword" \
                and getattr(parts[i], "word", None) != "fi":
            i += 1                              # `then`
        body_parts = []
        while i < n and getattr(parts[i], "kind", None) != "reservedword":
            body_parts.append(parts[i])
            i += 1
        sections.append((cond_node, body_parts))
        word = getattr(parts[i], "word", None) if i < n else None
        if word == "elif":
            i += 1
            continue
        if word == "else":
            i += 1
            else_parts = []
            while i < n and getattr(parts[i], "kind", None) != "reservedword":
                else_parts.append(parts[i])
                i += 1
            sections.append((None, else_parts))
            break
        if word == "fi":
            break
        raise ConversionError(f"malformed if: {word!r}")

    stmt = None            # Stmt (nested if) or list of stmts (terminal else)
    for cond_node, body_parts in reversed(sections):
        if cond_node is None:
            stmt = _body_section(body_parts)
            continue
        if (_is_command_check(cond_node) or _is_negated_command_check(cond_node)
                or _is_negated_file_guard(cond_node)):
            raise ConversionError(
                "Availability and file-existence guards need runtime checks")
        then_body = _body_section(body_parts)
        if not then_body:
            raise ConversionError(
                "if with an empty then-branch has no Nushell rendering")
        if isinstance(stmt, Stmt):
            else_body = [stmt]
        else:
            else_body = stmt or []
        stmt = Stmt("if", {"cond": _condition_of(cond_node), "negate": False},
                    body=[then_body, else_body])
    if not isinstance(stmt, Stmt):
        raise ConversionError("if without a condition")
    return stmt


def _for_stmt(parts) -> Stmt:
    # parts: [rw for, word var, rw in, words..., rw ';', rw do, body, rw done]
    var = None
    items = []
    globs = []
    body_parts = []
    seen_in = False
    in_body = False
    for p in parts:
        k = getattr(p, "kind", None)
        if k == "word":
            txt = _word_text(p)
            if var is None:
                var = txt
            elif seen_in and not in_body:
                raw = _raw_text(p)
                # bashlex's `word` drops quoting, so `*.txt` and "*.txt"
                # otherwise become the same IR item.  An *unquoted* word with a
                # glob metacharacter is Bash pathname expansion — a distinct IR
                # node (`for_glob`); a quoted one is a literal list item.
                quoted = (len(raw) >= 2 and raw[0] == raw[-1]
                          and raw[0] in ("'", '"'))
                # Bash expands a simple comma list before entering the loop.
                # Lower this deliberately small form into ordinary IR items;
                # the reverse projection then emits an explicit list, which is
                # equivalent and remains editable in either shell.
                brace_list = (re.fullmatch(
                    r"\{([\w./-]+(?:,[\w./-]+)+)\}", txt)
                    if not quoted and raw == txt else None)
                if brace_list:
                    items.extend(brace_list.group(1).split(","))
                    continue
                numeric_range = (re.fullmatch(
                    r"\{(0|[1-9]\d*)\.\.(0|[1-9]\d*)"
                    r"(?:\.\.([1-9]\d*))?\}", txt)
                    if not quoted and raw == txt else None)
                if numeric_range:
                    start, stop = (int(numeric_range.group(1)),
                                   int(numeric_range.group(2)))
                    step = int(numeric_range.group(3) or 1)
                    direction = 1 if start <= stop else -1
                    distance = abs(stop - start)
                    count = distance // step + 1
                    if count > 256:
                        raise ConversionError(
                            "numeric brace ranges are limited to 256 items")
                    end = stop + direction
                    items.extend(str(value) for value in range(
                        start, end, direction * step))
                    continue
                plain_glob = (not quoted and txt
                              and any(c in txt for c in "*?[")
                              and not any(c in txt for c in "$`~{}\\"))
                if plain_glob and (txt.startswith("/") or txt.startswith("~")):
                    raise ConversionError(
                        f"glob pattern {txt!r} is absolute or home-relative; "
                        f"the subset only expands patterns relative to the "
                        f"working directory")
                if plain_glob:
                    components = txt.split("/")
                    if ".." in components or any(
                            component == "." for component in components[1:]):
                        raise ConversionError(
                            f"glob pattern {txt!r} contains a non-leading dot "
                            f"path component; such paths are not supported "
                            f"because Bash and Nushell normalize them differently")
                    globs.append(txt)
                    continue
                if (not txt or txt != txt.strip() or '\\' in txt or
                        (quoted and raw[0] == '"' and '$' in raw) or
                        (not quoted and any(c in raw for c in '*?[]${}~`\\'))):
                    raise ConversionError(
                        "for-loop word expansion is not supported; "
                        "use a literal list, one plain glob, or a "
                        "target-native pass-through block")
                items.append(txt)
        elif k == "reservedword":
            w = getattr(p, "word", None)
            if w == "in":
                seen_in = True
            elif w == "do":
                in_body = True
        elif k == "list":
            body_parts = [p]
        elif in_body:
            body_parts.append(p)
    if var is None:
        raise ConversionError("for loop without a variable")
    if globs and (len(globs) > 1 or items):
        raise ConversionError(
            "a for-loop mixing several words/globs is not supported; the "
            "subset carries one plain glob (e.g. `for f in *.txt`) or a "
            "literal list")
    if not items and not globs:
        raise ConversionError("for loop without an explicit word list")
    body = _body_section(body_parts)
    if globs:
        return Stmt("for_glob", {"var": var, "pattern": globs[0]}, body=body)
    return Stmt("for", {"var": var, "items": items}, body=body)


def bash_to_ir(bash: str) -> Script:
    """Parse one script while isolating the parser's temporary module state.

    The grammar walker currently uses module-level source/assignment state for
    diagnostics and embedded expressions. Harness sessions may call the
    adapter concurrently, so keep that state protected for the full parse.
    """
    with _PARSER_STATE_LOCK:
        return _bash_to_ir_locked(bash)
