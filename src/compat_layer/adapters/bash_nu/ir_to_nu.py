"""Shell IR → Nu 0.114.1 generator.

Renders the ops produced by ``bash_to_ir`` to Nushell, with a small
type-tracker over the data stream (the Nu analogue of a relation binder):

  * ``lines`` — raw text lines (from ``open --raw f | lines``)
  * ``rows``  — a table of records (named columns / json fields / materialized
                log records); ``positional`` rows are named ``column{i}``
  * ``vals``  — a flat list of scalar values
  * ``value`` — a single scalar (e.g. after ``length``)

Fidelity contract: the final stdout text of the rendered Nu equals Bash's
stdout on the same data (modulo the normalization used by the isolation gate:
whitespace collapse, numeric ``.0`` stripping, row sort).  Every rendered pattern
below was verified against nu 0.114.1 in the ``_nu_probe`` scratch dir.
"""
from __future__ import annotations

import os
import re

from . import arith
from .ir import (CONVERSION_STATE_LOCK, ConversionError, Op, Pipeline, Script,
                 Stmt, text_refs)
from .awk_parse import render_spec

# Per-script render context: how many times each name is assigned (a name
# assigned more than once is Nushell `mut`, everything else `let`) and which
# names have been *declared* so far — a later assignment to a declared name is
# a mutation (`$name = …`) rather than a second `let`, which would shadow.
_ASSIGN_COUNTS: dict = {}
_DECLARED: set = set()
# Variables that hold *strings* at this point in the rendering: a `read`
# loop's variables.  Bash arithmetic parses them as numbers, Nu would
# reject the type mix, so arithmetic holes coerce these references.
_STR_VARS: set = set()


def _has_assign(body: list) -> bool:
    """True when a statement list (recursively) re-assigns a variable."""
    for st in body:
        if isinstance(st, Stmt):
            if st.st_type == "assign":
                return True
            if st.body and any(_has_assign(sub) for sub in st.body):
                return True
        elif isinstance(st, Pipeline):
            for op in st.ops:
                if op.op_type == "while_read" and _has_assign(
                        op.params.get("body") or []):
                    return True
    return False


def _count_assigns(body: list) -> None:
    for st in body:
        if isinstance(st, Pipeline):
            for op in st.ops:
                if op.op_type == "while_read":
                    _count_assigns(op.params.get("body") or [])
            continue
        if not isinstance(st, Stmt):
            continue
        if st.st_type == "assign":
            name = st.params.get("name")
            _ASSIGN_COUNTS[name] = _ASSIGN_COUNTS.get(name, 0) + 1
        if st.body:
            if st.st_type == "if":
                for sub in st.body:
                    _count_assigns(sub or [])
            else:
                _count_assigns(st.body)


def _q(s: str) -> str:
    return '"' + s.replace('"', '\\"') + '"'


def _q_regex(s: str) -> str:
    """Encode a regex as a Nu string without consuming regex backslashes."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _qtext(s: str) -> str:
    """A literal text line as one Nu double-quoted literal.

    Unlike ``_q`` (which carries paths and regexes, where a backslash is
    meaningful data for the command) this escapes the backslash too: the text
    here is *output*, so ``echo 'a\\tb'`` must print a backslash and a ``t``,
    not a tab.  Nu's ``$"…"`` interpolated form is not used: a plain quoted
    literal leaves ``$`` as data, which is exactly what a literal line means.
    """
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _echo_body(parts: list) -> str:
    """The inside of a Nu ``$"…"`` string for interpolated echo/assign text.

    Nu interpolates ``( … )`` only, so a literal parenthesis has to be written
    ``\\(`` — without that, ``echo "(done) $x"`` was delivered as
    ``$"(done) ($x)"``, which Nu reads as a *command* named ``done``.  A literal
    ``$`` is left alone (Nu does not interpolate bare ``$name`` inside
    ``$"…"``).  An arithmetic part is a native Nu expression in its own parens:
    ``$"total: (($a + $b))"``.
    """
    out = []
    for kind, value in parts:
        if kind == "ref":
            out.append(f"(${value})")
            continue
        if kind == "arith":
            out.append(f"({_arith_nu(value)})")
            continue
        out.append(value.replace("\\", "\\\\").replace('"', '\\"')
                   .replace("(", "\\(").replace(")", "\\)"))
    return "".join(out)


def _print_expr(text: str) -> str:
    """``print``/``print -n`` of one echo text (see ``text_refs``)."""
    parts = text_refs(text)
    if any(kind in ("ref", "arith") for kind, _ in parts):
        return '$"' + _echo_body(parts) + '"'
    return _qtext("".join(value for _, value in parts))


def _qsq(s: str) -> str:
    """Single-quoted Nu string — literal, no backslash interpolation.  Regex
    patterns/REPLs carrying a quote can't be rendered safely this way."""
    if "'" in s:
        raise ConversionError(
            f"cannot render string containing a quote in single-quoted Nu "
            f"literal: {s!r}")
    return "'" + s + "'"


def _val(v: str) -> str:
    """Render a bash literal as a Nu literal (unquoted if it is a number)."""
    v = v.strip()
    # A quoted numeric token is still a string in AWK (`$2 < "80"` differs
    # from `$2 < 80`). Preserve that distinction for filter constants.
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return _q(v[1:-1])
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", v):
        return v
    return _q(v)


def _nu_text(s: str) -> str:
    """Plain text encoded for the *inside* of a Nu double-quoted literal.

    No interpolation is introduced: a `$` in the text stays a literal `$`, since
    only `(...)` holes are interpolated.  Tab and newline become their Nu
    escapes, so a `find -printf '%s\\t%p\\n'` separator survives as the tab it
    means rather than as a two-character string.
    """
    return (s.replace("\\", "\\\\").replace('"', '\\"')
             .replace("\t", "\\t").replace("\n", "\\n"))


def _is_num(v: str) -> bool:
    return bool(re.fullmatch(
        r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", v.strip()))


class _Builder:
    """Stream-type tracking while building a pipeline's Nu text."""

    def __init__(self):
        self.kind = None        # tsv | csv | json | log | text | files
        self.stream = None      # lines | rows | vals | value
        self.positional = False  # rows use column{i} names
        self.table = False       # positional rows came from a tsv/csv *table*
        self.colnames = []      # explicit record field names
        self.ncols = 0          # column count for positional rows
        self.print_order = []   # render order override (e.g. group print order)
        self.uniq_count_format = False  # GNU uniq -c pads the count to seven columns
        self.sep = " "          # field separator the *text* uses between fields
        self.chunks: list[str] = []
        self.count_filename: str | None = None

    def add(self, frag: str):
        self.chunks.append(frag)

    def piped(self) -> str:
        return " | ".join(self.chunks)

    def rows_name(self, names: list[str]):
        self.stream = "rows"
        self.positional = False
        self.colnames = list(names)
        self.ncols = len(names)
        self.print_order = []
        self.uniq_count_format = False
        # A new row shape is a new rendering of the line, so the separator the
        # old shape's text used does not carry over (an awk re-print joins its
        # fields with a space, whatever the source file used).
        self.sep = " "

    def rows_positional(self, n: int, sep: str = " "):
        self.stream = "rows"
        self.positional = True
        self.colnames = []
        self.ncols = n
        self.print_order = []
        self.uniq_count_format = False
        # A positional row is a *line* of the source table, so the separator is
        # the file's own (tab for a .tsv, comma for a .csv) unless a later step
        # re-prints the fields (awk, group-by, uniq -c), which all join with a
        # space — those call the default.
        self.sep = sep

    def col(self, index: int) -> str:
        """Emission name of the positional record field ``index`` (0-based)."""
        if self.positional:
            return f"column{index}"
        return self.colnames[index]

    def render_columns(self) -> list:
        """Field names in the order a bash reader sees them on the rendered
        line: the print-order override when one is set (group/bucket/uniq -c),
        else the natural record order."""
        if self.print_order:
            return list(self.print_order)
        if self.positional:
            return [f"column{i}" for i in range(self.ncols)]
        return list(self.colnames)

    def rcol(self, index: int) -> str:
        """Name of the ``index``-th field as read off the *rendered* line."""
        if self.positional:
            # positional rows expose column{i} for *every* bash field; ncols is
            # only a lower bound for the render fallback.
            if index >= self.ncols:
                self.ncols = index + 1
            return f"column{index}"
        ro = list(self.print_order or self.colnames)
        return ro[index]

    def natural_sort_col(self) -> str:
        """The render column a bare `sort -n/-r` keys on (bash sorts the first
        printed field)."""
        if self.print_order:
            return self.print_order[0]
        if self.positional:
            if self.ncols == 0:
                self.ncols = 1
            return "column0"
        return self.colnames[0]


_SIDE_EFFECT = {"mkdir", "cp", "mv", "rm", "touch", "truncate"}


# =====================================================================
# sort rendering (shared by the generator and the recogniser)
#
# GNU sort's key model, spelled out in Nushell:
#   * GNU's `-k N` key is the **literal substring** of the line from the start of
#     the blank run that precedes field N through the end of the line (`-k N,M`
#     ends at the end of field M).  It is *not* a re-joined field list: the
#     length of a blank run is part of the compared bytes (space 0x20 sorts
#     below digits), so `a   2 z` and `b 1 y` compare as "   2 z" vs " 1 y".
#     Matching that literally is why the key is extracted with a regex capture
#     instead of `split words`/`str join` — the latter collapsed every blank run
#     to one space and silently reordered column-aligned tables.
#   * a line with fewer fields than N has an empty key (all such lines tie);
#   * `-n` compares the **numeric prefix** of the key (so a line `10 x` sorts as
#     10), a non-numeric key being 0.  The platform's GNU sort (coreutils 8.32)
#     does NOT accept a leading '+' as a sign (`+3` is 0), so the prefix regex
#     only accepts '-';
#   * the key's own `r` (e.g. `-k2,2nr`) reverses only that comparison, while a
#     standalone `-r` is global and also reverses the last-resort whole-line
#     comparison — hence the flag is either a negated numeric key or the ` -r`
#     on the step, never both;
#   * equal keys fall back to the whole line.
# ``sort_segment`` is the single writer, and ``nu_to_ir`` re-derives an op by
# synthesising the candidates and comparing text, so the two legs cannot drift.
# =====================================================================

_NUM_PREFIX_RE = r"^(?:\s*)(?P<n>-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)).*$"


def _lit(text: str, canonical: bool = False) -> str:
    """A string literal in the emitted Nu, or in canonical form for matching.

    Regexes must be *single*-quoted Nu literals: Nu's double-quoted strings
    reject unknown escapes like ``\\s``.  The recogniser, on the other hand,
    compares against ``_ser``'s canonical spelling, which re-quotes a literal
    without escape-processing — so the writer can emit either form and the two
    legs still meet exactly.
    """
    if canonical:
        return '"' + text + '"'
    if "'" in text:
        raise ConversionError(
            f"a sort key literal containing a quote has no Nushell spelling: "
            f"{text!r}")
    return "'" + text + "'"


def _num_key(expr: str, canonical: bool = False) -> str:
    """GNU numeric coercion: the key's numeric prefix, or 0 when there is none.

    The coercion is an explicit regex capture rather than "try ``into float`` on
    the text": Nu's ``into float`` accepts a leading '+' (and other spellings
    this platform's GNU sort does not), so a fallback parse would silently turn
    a ``+3`` key into 3 where GNU sees 0.  A key with no numeric prefix becomes
    an empty parse, which the ``try``/``catch`` maps to 0.
    """
    return (f"(try {{({expr} | parse -r {_lit(_NUM_PREFIX_RE, canonical)} | "
            f"get n.0 | into float)}} catch {{0}})")


def _flat_field_key(col: int, to_end: bool, ignore_blanks: bool,
                    canonical: bool = False) -> str:
    """GNU's literal key substring for field ``col`` (0-based) of a text line.

    ``-k N``: from the blanks preceding field N to the end of the line.
    ``-k N,N``: from those blanks through the end of field N.  With ``-b`` the
    preceding blanks are excluded (the key starts at the field's first
    non-blank).  A line without N fields has an empty key, so such lines all
    compare equal (GNU ties them).
    """
    n = col + 1
    lead = r"\s*" if ignore_blanks else None
    if n == 1:
        if to_end:
            if not ignore_blanks:
                return "$x"
            pat = r"^\s*(?P<k>\S.*)$"
        else:
            pat = r"^\s*(?P<k>\S+)" if ignore_blanks else r"^(?P<k>\s*\S+)"
    elif to_end:
        if ignore_blanks:
            pat = r"^\s*\S+(?:\s+\S+){%d}\s+(?P<k>\S.*)$" % (n - 2)
        else:
            pat = r"^\s*\S+(?:\s+\S+){%d}(?P<k>\s+\S.*)$" % (n - 2)
    else:
        if ignore_blanks:
            pat = r"^\s*\S+(?:\s+\S+){%d}\s+(?P<k>\S+)" % (n - 2)
        else:
            pat = r"^\s*\S+(?:\s+\S+){%d}(?P<k>\s+\S+)" % (n - 2)
    return (f"(try {{($x | parse -r {_lit(pat, canonical)} | get k.0)}} "
            f"catch {{{_lit('', canonical)}}})")


def _row_line_expr(b: _Builder) -> str:
    """The expression for one record's rendered *line* (fields in print order)."""
    names = b.print_order or b.render_columns()
    if not names:
        return f'($r | values | str join "{_nu_text(b.sep)}")'
    cells = " ".join(f"$r.{n}" for n in names)
    return f'([{cells}] | str join "{_nu_text(b.sep)}")'


def _arith_nu(canon: str) -> str:
    """An arithmetic hole as a Nu expression (with the string coercions)."""
    return arith.to_nu(arith.canonical(canon), frozenset(_STR_VARS))


def _tie_key(b: _Builder) -> str:
    """GNU's last-resort whole-line comparison, as a `sort-by` closure.

    GNU compares the entire line as a last resort with a *byte* comparison even
    under `-n`/`-f`/`-b` (verified against this coreutils 8.32: `-k2 -n` ties on
    whole-line text, not numeric value; `-f` ties on raw case), so this stays a
    raw whole-line key.  A *global* `-r` reverses it (it is the ` -r` on the
    step); a key-local `r` does not (the key is negated instead).
    """
    if b.stream in ("vals", "lines"):
        return "{|x| $x}"
    return f"{{|r| {_row_line_expr(b)}}}"


def sort_key_expr(b: _Builder, params: dict, canonical: bool = False) -> str:
    """The comparison-key value for one sort op, as a Nushell expression.

    This is GNU's key *and* its comparison fold: numeric prefix coercion for
    `-n`, case folding for `-f` (never applied to a numeric key — GNU compares
    numbers there), and leading-blank stripping for `-b`.  The same expression
    is used for ordering, for the last-resort distinction and (via
    ``group-by``) for `-u` deduplication, so all three agree on equality.
    """
    numeric = bool(params.get("numeric"))
    fold = bool(params.get("fold_case"))
    blanks = bool(params.get("ignore_leading_blanks"))
    col = params.get("col")
    if b.stream in ("vals", "lines"):
        base = "$x" if col is None else _flat_field_key(
            col, "key_end" not in params, blanks, canonical)
        if numeric:
            return _num_key(base, canonical)
        if blanks and col is None:
            base = f"({base} | str trim --left)"
        if fold:
            base = f"({base} | str lowercase)"
        return base
    if b.stream != "rows":
        raise ConversionError(f"sort on {b.stream} not supported")
    if col is None:
        if numeric:
            cname = b.natural_sort_col()
            return _num_key(f"($r.{cname} | into string)", canonical)
        base = _row_line_expr(b)
        if blanks:
            base = f"({base} | str trim --left)"
        if fold:
            base = f"({base} | str lowercase)"
        return base
    rcols = b.render_columns()
    to_end = "key_end" not in params
    if to_end:
        if b.positional and b.table and not rcols:
            cell = (f'(($r | values | skip {col}) | str join '
                    f'"{_nu_text(b.sep)}")')
        else:
            cells = rcols[col:]
            if not cells:
                raise ConversionError("sort key is past the last rendered field")
            cell = ("([" + " ".join(f"$r.{n}" for n in cells)
                    + f'] | str join "{_nu_text(b.sep)}")')
    else:
        cname = rcols[col] if col < len(rcols) else b.rcol(col)
        cell = f"$r.{cname}"
    if numeric:
        return _num_key(cell if cell.startswith("(") else f"({cell} | into string)",
                        canonical)
    if blanks:
        cell = f"({cell} | str trim --left)"
    if fold:
        cell = f"({cell} | str lowercase)"
    return cell


def sort_steps(b: _Builder, params: dict, canonical: bool = False) -> list:
    """The Nu step text for one sort op (a list: `-u` needs a pipeline).

    ``params`` are the op's params: ``numeric``, ``reverse``, ``col`` (None for
    a whole-line sort), optional ``key_end`` (present only for an explicit
    ``-k N,N``), ``global_reverse``, ``fold_case``, ``ignore_leading_blanks``,
    ``stable`` and ``unique``.  ``key_reverse`` is derived: a reverse that is not
    global belongs to the key (and only a numeric key has a spelling for it).
    Raises ``ConversionError`` for a key shape with no Nushell spelling.
    """
    numeric = bool(params.get("numeric"))
    col = params.get("col")
    global_reverse = bool(params.get("global_reverse"))
    key_reverse = bool(params.get("reverse")) and not global_reverse
    stable = bool(params.get("stable"))
    unique = bool(params.get("unique"))
    if key_reverse and not numeric:
        raise ConversionError(
            "a key-local lexical `r` has no Nushell spelling")
    key = sort_key_expr(b, params, canonical)
    if b.stream in ("vals", "lines"):
        payload, keyed = "$x", "l"
        var = "x"
    elif b.stream == "rows":
        payload, keyed = "$r", "r"
        var = "r"
    else:
        raise ConversionError(f"sort on {b.stream} not supported")
    if unique:
        # GNU `-u` on sorted input keeps one representative per group of EQUAL
        # KEYS (first row in input order).  The stream is sorted by the key
        # *value* first — so numeric keys keep numeric order — and the dedup is
        # then a by-key uniq over that already-ordered stream; it must never
        # re-sort afterwards (a group-by would stringify the keys and text-sort
        # them, ordering "10" before "2").
        #
        # Descending output is built by sorting ASCENDING and reversing the
        # deduped result: sorting `-r` directly would reverse the order of rows
        # with equal keys, so the representative kept would be the *last* input
        # row instead of GNU's first.
        if key_reverse:
            # key-local numeric r: order by the negated key (ties stay in input
            # order under the stable sort) and still dedupe on the original key
            order = "sort-by {|r| (0 - $r.k)}"
            tail: list = []
        else:
            order = "sort-by k"
            tail = ["reverse"] if global_reverse else []
        return [
            f"each {{|{var}| {{k: {key}, {keyed}: {payload}}}}}",
            order,
            "uniq-by k",
            f"get {keyed}",
            *tail,
        ]
    if key_reverse:
        key = f"(0 - {key})"
    tie = "" if stable else f" {_tie_key(b)}"
    rev = " -r" if global_reverse else ""
    return [f"sort-by {{|{var}| {key}}}{tie}{rev}"]


def builder_copy(b: _Builder) -> _Builder:
    """A copy of the stream-tracking builder, for candidate synthesis."""
    clone = _Builder()
    clone.__dict__.update(b.__dict__)
    return clone


class _NuGen:
    # =====================================================================
    # pipeline entry
    # =====================================================================
    def pipeline(self, pl: Pipeline, for_capture: bool = False,
                 display: bool = True, fail_soft: bool = False) -> str:
        """``display`` = this pipeline may rely on Nushell showing its value.

        Nushell displays the value of the script's last expression and discards
        every earlier one, so a text pipeline anywhere but the end has to say
        `print` itself.  Only `ir_to_nu`'s statement loop knows the position, so
        it passes the answer in; nested calls (a `for` body, an assignment
        capture) keep the default.
        """
        b = _Builder()
        ops = pl.ops if isinstance(pl.ops, list) else [pl.ops]
        if (len(ops) == 3 and ops[0].op_type == 'read'
                and ops[1].op_type == 'count' and ops[2].op_type == 'render'
                and not ops[0].params.get('skip_header')
                and set(ops[1].params) <= {'filename'}
                and not ops[2].params):
            # wc -l counts newline bytes, not records: an unterminated last
            # line must not be counted. Count newline characters directly;
            # split row drops trailing empty fields for streamed file input.
            raw = f'open --raw {_q(ops[0].params["path"])} | str replace --all --regex "[^\\n]" "" | str length'
            filename = ops[1].params.get('filename')
            if filename is not None:
                counted = (f'(({raw} | into string) + " " + '
                           f'{_qtext(filename)})')
                return counted if for_capture else f'print {counted}'
            return raw if for_capture else f'print ({raw})'
        if (not for_capture and len(ops) == 2 and ops[0].op_type == 'read'
                and ops[1].op_type == 'render' and not ops[1].params
                and not ops[0].params.get('skip_header')):
            # A bare cat copies bytes as-is, including a missing final newline.
            raw = f'open --raw {_q(ops[0].params["path"])}'
            return raw if display else f'print -n ({raw})'
        for index, op in enumerate(ops):
            if op.op_type in ("uniq", "uniq_c") and not op.params.get("global_dedup"):
                if index == 0 or ops[index - 1].op_type != "sort":
                    raise ConversionError("Adjacent uniq requires a preceding sort in this adapter")
            if op.op_type == "render":
                if fail_soft and not for_capture and index > 0 \
                        and ops[index - 1].op_type == 'grep' \
                        and op.params.get('path') is None:
                    prev = ops[index - 1]
                    if prev.params.get('count'):
                        # grep -c prints 0 and exits 1 on no match; inside an
                        # `&&` chain the failure must be *catchable*, so it is a
                        # Nu error instead of an `exit`.
                        return ('do { let rosetta_grep_count = (' + b.piped() +
                                '); print $rosetta_grep_count; '
                                'if $rosetta_grep_count == 0 '
                                '{ error make {msg: "grep found nothing"} } }')
                    return ('do { let rosetta_grep_matches = (' + b.piped() +
                            '); if ($rosetta_grep_matches | is-empty) '
                            '{ error make {msg: "grep found nothing"} }; '
                            'print -n ($rosetta_grep_matches | each {|x| '
                            '$"($x)(char nl)"} | str join "") }')
                if not for_capture:
                    if (display and index > 0 and ops[index - 1].op_type == 'grep'
                            and ops[index - 1].params.get('count')
                            and op.params.get('path') is None and b.stream == 'value'):
                        # grep -c prints 0 and still exits 1 on no matching lines.
                        return ('do { let rosetta_grep_count = (' + b.piped() +
                                '); print $rosetta_grep_count; '
                                'if $rosetta_grep_count == 0 { exit 1 } }')
                    if (display and index > 0 and ops[index - 1].op_type == 'grep'
                            and not ops[index - 1].params.get('count')
                            and op.params.get('path') is None and b.stream == 'lines'):
                        # A final grep determines the script's exit status. Nu's
                        # `where` otherwise succeeds on an empty result. Materialize
                        # once so no-match returns 1 without rereading the input.
                        return ('do { let rosetta_grep_matches = (' + b.piped() +
                                '); if ($rosetta_grep_matches | is-empty) { exit 1 }; '
                                '$rosetta_grep_matches | each {|x| $"($x)(char nl)"} | str join "" }')
                    return self._render(b, op, display)
                return self._expr_join(b)
            m = getattr(self, "_op_" + op.op_type, None)
            if m is None:
                raise ConversionError(f"unknown op {op.op_type}")
            m(b, op)
        # side-effect-only pipelines (mkdir/cp/mv/rm/touch) print nothing on
        # stdout — the same as Bash — so they render as bare command lines.
        if ops and all(op.op_type in _SIDE_EFFECT for op in ops):
            return "\n".join(b.chunks)
        # a line loop is a terminal stage too: its body prints for itself
        if ops and ops[-1].op_type == "while_read":
            return b.chunks[0]
        raise ConversionError("pipeline without a render step")

    # -- side-effect file ops -------------------------------------------
    def _op_mkdir(self, b: _Builder, op: Op):
        b.add(f"mkdir {_q(op.params['path'])}")

    def _op_cp(self, b: _Builder, op: Op):
        b.add(f"cp {_q(op.params['src'])} {_q(op.params['dst'])}")

    def _op_mv(self, b: _Builder, op: Op):
        b.add(f"mv {_q(op.params['src'])} {_q(op.params['dst'])}")

    def _op_rm(self, b: _Builder, op: Op):
        flags = []
        if op.params.get("rec"):
            flags.append("-r")
        if op.params.get("force"):
            flags.append("-f")
        prefix = (" " + " ".join(flags)) if flags else ""
        b.add(f"rm{prefix} {_q(op.params['path'])}")

    def _op_touch(self, b: _Builder, op: Op):
        b.add(f"touch {_q(op.params['path'])}")

    def _op_truncate(self, b: _Builder, op: Op):
        # bash `: > file` — empty the file in place.
        b.add(f"'' | save -f {_q(op.params['path'])}")

    # -- message: pipeline has internal prints only when for_capture False ----
    def _expr_join(self, b: _Builder) -> str:
        """An assignment-capture expression: value (scalar) or joined text."""
        if b.stream == "value":
            return b.piped()
        if b.stream in ("rows", "vals", "lines"):
            return f"{b.piped()} | str join \"\\n\""
        raise ConversionError(f"cannot capture stream {b.stream}")

    # =====================================================================
    # source ops
    # =====================================================================
    def _op_read(self, b: _Builder, op: Op):
        kind, path = op.params["kind"], op.params["path"]
        skip = op.params.get("skip_header", 0)
        b.kind = kind
        if kind in ("tsv", "csv"):
            # Skip the header on the LINE stream *before* parse so `from tsv -n`
            # infers column types from pure data rows (a header string would
            # degrade a numeric column to oneof<string, float>).
            parse = "from tsv -n" if kind == "tsv" else "from csv --noheaders"
            head = f"open --raw {_q(path)} | lines"
            if skip:
                head += f" | skip {skip}"
            b.add(f"{head} | str join (char nl) | {parse}")
            b.rows_positional(0, sep=("\t" if kind == "tsv" else ","))
            b.table = True
        elif kind == "json":
            b.add(f"open {_q(path)}")
            b.rows_name([])
        elif kind in ("log", "text"):
            # `lines` removes CR from CRLF input, whereas Bash line tools keep
            # it as data. Split on LF while retaining CR and avoid inventing an
            # extra empty line after the file's final delimiter.
            head = (f'open --raw {_q(path)} | if $in == "" {{ [] }} else {{ '
                    '$in | str replace --regex "\\n$" "" | split row (char nl) }')
            if skip:
                head += f" | skip {skip}"
            b.add(head)
            b.stream = "lines"
        else:
            raise ConversionError(f"unknown source kind {kind}")

    # =====================================================================
    # awk stages
    # =====================================================================
    @staticmethod
    def _awk_split_line(line: str, sep: str | None) -> str:
        """Split one line with AWK's field separator.

        On Windows, Git Bash's text-mode awk treats CRLF as a record ending
        and removes the CR before field processing. Nushell reads raw bytes;
        mirror that host behavior only when generating on Windows.
        """
        if os.name == "nt":
            cr_suffix = _q(r"\r$")
            line = f"({line} | str replace --regex {cr_suffix} {_q('')})"
        delimiter = _q(sep) if sep is not None else "' '"
        return f"{line} | split row {delimiter}"

    def _materialize_log(self, b: _Builder, indices: list[int],
                         sep: str | None = None) -> dict:
        """Convert a ``lines`` stream to named fields using its AWK separator."""
        if b.stream != "lines":
            raise ConversionError("materialize_log on non-lines stream")
        fnames = [f"f{i}" for i in indices]
        subs = ", ".join(
            f'{n}: ($p | get --optional {i} | default "")'
            for n, i in zip(fnames, indices))
        splitter = self._awk_split_line("$l", sep)
        b.add(f"each {{|l| let p = ({splitter}); {{{subs}}}}}")
        b.rows_name(fnames)
        return dict(zip(indices, fnames))

    def _op_awk_get(self, b: _Builder, op: Op):
        cols = op.params["cols"]
        if b.stream == "lines":
            sep = op.params.get("fs")
            if len(cols) == 1:
                splitter = self._awk_split_line("$l", sep)
                b.add(f'each {{|l| let p = ({splitter}); '
                      f'($p | get --optional {cols[0]} | default "") }}')
                b.stream = "vals"
            else:
                self._materialize_log(b, cols, sep)
            return
        if b.stream == "rows":
            if len(cols) == 1:
                b.add(f"get {b.rcol(cols[0])}")
                b.stream = "vals"
            else:
                names = [b.rcol(i) for i in cols]
                b.add("select " + " ".join(names))
                b.rows_name(names)
            return
        raise ConversionError(f"awk_get on {b.stream} not supported")

    def _op_filter(self, b: _Builder, op: Op):
        col, o, v = op.params["col"], op.params["op"], op.params["val"]
        if b.stream == "rows":
            if b.kind == "csv":
                field = b.rcol(col)
                raw = f"($r.{field} | into string)"
                if o == "~":
                    b.add(f"where {{|r| {raw} =~ {_qsq(v)}}}")
                elif _is_num(v):
                    # AWK compares a numeric-looking CSV field numerically,
                    # but compares a nonnumeric string (e.g. a header row) as
                    # text. `from csv` may infer some columns as numeric and
                    # leave others as strings, so normalize to text first and
                    # then branch on whether it parses as a number.
                    b.add(
                        f'where {{|r| let rosetta_awk_raw = {raw}; '
                        'let rosetta_awk_num = (try {$rosetta_awk_raw | into float} '
                        f'catch {{null}}); if $rosetta_awk_num == null '
                        f'{{ $rosetta_awk_raw {o} {_q(v)} }} '
                        f'else {{ $rosetta_awk_num {o} {_val(v)} }} }}'
                    )
                else:
                    # Quoted AWK string constants compare as strings, even if
                    # the CSV reader inferred this particular field as numeric.
                    b.add(f"where {{|r| {raw} {o} {_val(v)} }}")
            elif o == "~":
                # awk `$col ~ /re/` → Nu regex match on the record field.
                b.add(f"where {{|r| ($r.{b.rcol(col)}) =~ {_qsq(v)}}}")
            else:
                b.add(f"where {b.rcol(col)} {o} {_val(v)}")
            return
        raise ConversionError(f"filter on {b.stream} not supported")

    def _op_awk_fget(self, b: _Builder, op: Op):
        fcol, o, v = op.params["fcol"], op.params["op"], op.params["val"]
        cols = op.params["cols"]
        if b.stream == "lines":
            needed = sorted(set(cols + [fcol]))
            names = self._materialize_log(b, needed, op.params.get("fs"))
            lhs = names[fcol]
            if o == "~":
                b.add(f"where {{|r| ($r.{lhs}) =~ {_qsq(v)}}}")
            elif _is_num(v):
                b.add(
                    f'where {{|r| let rosetta_awk_raw = ($r.{lhs} | into string); '
                    'let rosetta_awk_num = (try {$rosetta_awk_raw | into float} '
                    f'catch {{null}}); if $rosetta_awk_num == null '
                    f'{{ $rosetta_awk_raw {o} {_q(v)} }} '
                    f'else {{ $rosetta_awk_num {o} {_val(v)} }} }}'
                )
            else:
                b.add(f"where {{|r| ($r.{lhs} | into string) {o} {_val(v)} }}")
            sel = [names[caddr] for caddr in cols]
            if len(sel) == 1:
                b.add(f"get {sel[0]}")
                b.stream = "vals"
            else:
                b.rows_name(sel)
            return
        if b.stream == "rows":
            fname = b.rcol(fcol)
            if o == "~":
                b.add(f"where {{|r| ($r.{fname}) =~ {_qsq(v)}}}")
            else:
                b.add(f"where {fname} {o} {_val(v)}")
            sel = [b.rcol(c) for c in cols]
            if len(sel) == 1:
                b.add(f"get {sel[0]}")
                b.stream = "vals"
            else:
                b.add("select " + " ".join(sel))
                b.rows_name(sel)
            return
        raise ConversionError("awk_fget on unsupported stream")

    def _op_agg(self, b: _Builder, op: Op):
        """Scalar awk aggregates: `sum`, conditional `avg`, conditional `count`."""
        mode = op.params["mode"]
        if mode == "sum":
            i = op.params["sumcol"]
            # awk converts each field with its own numeric-prefix rule, so a
            # non-numeric cell (a `salary` header row, say) contributes 0 rather
            # than failing the whole sum.  `math sum` over a mixed-type column
            # raises instead, which made a plain `awk '{s+=$3} END {print s}'`
            # a runtime error on any table that has a header line.  The integer
            # attempt comes first so a whole-number sum still prints `450`,
            # exactly as awk does, rather than `450.0`.
            coerce = ("each {|v| try {$v | into int} catch "
                      "{try {$v | into float} catch {0}}}")
            if b.stream == "rows":
                b.add(f"get column{i} | {coerce} | math sum")
            elif b.stream == "lines":
                fs = op.params.get("fs")
                splitter = self._awk_split_line("$l", fs)
                b.add(f"each {{|l| ({splitter} | get {i} | "
                      f"into float)}} | math sum")
            else:
                raise ConversionError(f"agg sum over {b.stream} not supported")
            b.stream = "value"
            return
        if mode == "avg":
            fcol, val, sumcol = op.params["fcol"], op.params["val"], \
                op.params["sumcol"]
            rounder = "into int" if op.params.get("rint") == "int" \
                else "math round"
            if b.stream == "rows":
                b.add(f"where column{fcol} == {_val(val)}")
                b.add(f"get column{sumcol} | into float | math avg | {rounder}")
            elif b.stream == "lines":
                names = self._materialize_log(
                    b, sorted({fcol, sumcol}), op.params.get("fs"))
                b.add(f"where {names[fcol]} == {_val(val)}")
                b.add(
                    f"get {names[sumcol]} | into float | math avg | {rounder}")
            else:
                raise ConversionError(f"agg avg over {b.stream} not supported")
            b.stream = "value"
            return
        if mode == "count":
            fcol, val = op.params["fcol"], op.params["val"]
            if b.stream == "rows":
                b.add(f"where column{fcol} == {_val(val)}")
                b.add("length")
            elif b.stream == "lines":
                names = self._materialize_log(b, [fcol], op.params.get("fs"))
                b.add(f"where {names[fcol]} == {_val(val)}")
                b.add("length")
            else:
                raise ConversionError(f"agg count over {b.stream} not supported")
            b.stream = "value"
            return
        raise ConversionError(f"unknown agg mode {mode}")

    def _group(self, b: _Builder, op: Op, which: str):
        key0 = op.params["key"]
        val0 = op.params["val"] if which == "sum" else None
        if b.stream == "lines":
            need = [key0] + ([val0] if val0 is not None else [])
            names = self._materialize_log(b, need, op.params.get("fs"))
            keyname = names[key0]
            valname = names[val0] if val0 is not None else None
        elif b.stream == "rows":
            keyname = b.col(key0)
            valname = b.col(val0) if val0 is not None else None
        else:
            raise ConversionError("group-by must follow a rows source")
        frag = [f"group-by {keyname}"]
        if which == "count":
            frag.append("items {|k,v| {key: $k, count: ($v | length)}}")
            tok = _order_tokens(op.params.get("print"), "count")
            b.rows_name(list(dict.fromkeys(tok)))
            b.print_order = tok
        else:
            frag.append(
                f"items {{|k,v| let s = ($v | get {valname} | into float | "
                f"math sum); {{key: $k, sum: $s}}}}")
            tok = _order_tokens(op.params.get("print"), "sum")
            b.rows_name(["key", "sum"])
            b.print_order = tok
        b.add(" | ".join(frag))

    def _op_group_count(self, b: _Builder, op: Op):
        self._group(b, op, "count")

    def _op_group_sum(self, b: _Builder, op: Op):
        self._group(b, op, "sum")

    def _op_awk_program(self, b: _Builder, op: Op):
        """General restricted-awk classifier output (relative fields $NF-1,
        split()/lets, guarded group/scalar aggregates with printf formats)."""
        spec = op.params["spec"]
        # awk sees the current record as a line regardless of the source stream:
        # rows materialize back to lines via `values | str join`, vals already
        # are lines.  Only a scalar stream has no record structure.
        if b.stream == "rows":
            stream = "rows"
            rcol = b.rcol
        elif b.stream in ("lines", "vals"):
            stream = "lines"
            rcol = None
        else:
            raise ConversionError(f"awk_program on {b.stream} not supported")
        frag = render_spec(spec, stream, spec.fs, rcol)
        b.add(frag)
        if spec.family == "select":
            b.stream = "vals"
        elif spec.family in ("scalar_sum", "scalar_avg"):
            b.stream = "value"
        elif spec.family in ("group_count", "group_sum"):
            if spec.family == "group_count":
                b.rows_name(["key", "count"])
            else:
                b.rows_name(["key", "sum"])
            b.print_order = [tok for tok, _ in spec.gprint]
        else:
            raise ConversionError(f"unknown spec family {spec.family}")

    def _op_bucket(self, b: _Builder, op: Op):
        col = op.params["col"]
        prefix = op.params["prefix"]
        yes = op.params.get("yes", "yes")
        no = op.params.get("no", "other")
        if b.stream == "lines":
            fs = op.params.get("fs")
            splitter = self._awk_split_line("$l", fs)
            colpath = f"({splitter} | get {col})"
        elif b.stream == "rows":
            colpath = b.col(col)
        else:
            raise ConversionError(f"bucket on {b.stream} not supported")
        b.add(f"each {{|r| if ({colpath} | str starts-with {_q(prefix)}) "
              f"{{{_q(yes)}}} else {{{_q(no)}}}}}")
        b.stream = "vals"
        b.add("group-by {|x| $x}")
        b.add("items {|k,v| {key: $k, count: ($v | length)}}")
        b.rows_name(["key", "count"])

    def _op_uniq(self, b: _Builder, op: Op):
        """Whole-line/whole-record dedup: bare `uniq` or `!seen[$0]++`.

        Adjacent and global deduplication coincide after whole-line sorting.
        An awk `!seen[$0]++` stage is global by definition."""
        if b.stream not in ("vals", "lines", "rows"):
            raise ConversionError(f"uniq on {b.stream} not supported")
        b.add("uniq")

    def _op_uniq_c(self, b: _Builder, op: Op):
        """`uniq -c`: [count, line] table. Nu has no uniq -c, so build it from a
        group-by; positional column0=count, column1=line (bash field order)."""
        if b.stream not in ("vals", "lines", "rows"):
            raise ConversionError(f"uniq -c on {b.stream} not supported")
        b.add("group-by {|x| $x}")
        b.add("items {|k,v| {column0: ($v | length), column1: $k}}")
        b.rows_positional(2)
        b.print_order = ["column0", "column1"]
        b.uniq_count_format = True

    def _op_uniq_reorder(self, b: _Builder, op: Op):
        """Trailing ``awk '$1>N {print $2,$1}'`` after uniq -c: operates on the
        positional [count,line] table in place."""
        cols = op.params.get("cols", [])
        filt = op.params.get("filter")
        if filt:
            fi, o, v = filt
            b.add(f"where column{fi} {o} {_val(v)}")
        if not b.positional:
            raise ConversionError("uniq_reorder requires positional rows")
        # cols is already 0-based into [count, line]: column0=count, column1=line
        b.print_order = [f"column{c}" for c in cols]
        b.uniq_count_format = False  # awk prints its selected fields afresh

    # =====================================================================
    # sort / slice / count
    # =====================================================================
    def _op_sort(self, b: _Builder, op: Op):
        steps = sort_steps(b, op.params)
        for step in steps:
            b.add(step)
        if op.params.get("unique"):
            # the dedup construction ends in a payload projection: values for a
            # line/value stream, the original records for a table stream
            if b.stream in ("vals", "lines"):
                b.stream = "vals"

    def _op_head(self, b: _Builder, op: Op):
        b.add(f"first {op.params['n']}")

    def _op_skip(self, b: _Builder, op: Op):
        b.add(f"skip {op.params['n']}")

    def _op_tail(self, b: _Builder, op: Op):
        b.add(f"last {op.params['n']}")

    def _op_count(self, b: _Builder, op: Op):
        b.add("length")
        b.stream = "value"
        b.count_filename = op.params.get("filename")

    # =====================================================================
    # text filters
    # =====================================================================
    def _op_grep(self, b: _Builder, op: Op):
        pat = op.params["pat"]
        fixed = op.params.get("fixed")
        ignore_case = op.params.get("ignore_case")
        if ignore_case and not fixed:
            # `grep -i` — the Rust regex engine takes the inline flag, so the
            # pattern means the same thing it did in grep.  Ignoring the flag
            # was silently wrong (a case-insensitive search delivered as a
            # case-sensitive one).
            pat = "(?i)" + pat
        case_option = "--ignore-case " if ignore_case else ""
        inv = "not " if op.params.get("invert") else ""
        if fixed:
            # A fixed string is not a regex. Use Nu's substring operation so
            # literal punctuation and backslashes never enter regex parsing.
            pred_line = f"($l | str contains {case_option}{_qtext(pat)})"
            pred_row = ("($r | values | str join \" \" | str contains "
                        f"{case_option}{_qtext(pat)})")
        else:
            pred_line = f"($l =~ {_q_regex(pat)})"
            pred_row = (f"(($r | values | str join \" \") =~ "
                        f"{_q_regex(pat)})")
        if op.params.get("count"):
            # `grep -c` prints the number of matching lines (one per line, not
            # per match) — where|length over the same filter.
            if b.stream in ("lines", "vals"):
                b.add(f"where {{|l| {inv}{pred_line} }}")
                b.add("length")
            elif b.stream == "rows":
                b.add(f"where {{|r| {inv}{pred_row} }}")
                b.add("length")
            else:
                raise ConversionError(f"grep -c on {b.stream} not supported")
            b.stream = "value"
            return
        if b.stream in ("lines", "vals"):
            b.add(f"where {{|l| {inv}{pred_line} }}")
        elif b.stream == "rows":
            # bash `grep` searches the whole line; values-join recovers it for
            # both positional and named rows without needing column names.
            b.add(f"where {{|r| {inv}{pred_row} }}")
        else:
            raise ConversionError(f"grep on {b.stream} not supported")

    def _op_sed(self, b: _Builder, op: Op):
        pat, rep = op.params["pat"], op.params["rep"]
        if op.params.get("ignore_case"):
            # sed `s///i`: the Rust regex engine's inline case-insensitive flag
            pat = "(?i)" + pat
        all_flag = "--all " if op.params.get("replace_all") else ""
        if b.stream in ("lines", "vals"):
            flag = "--regex " if op.params.get("regex") else ""
            frags = []
            # sed -n 's/pat/rep/p' prints only lines where the pattern matched
            # (with the substitution applied); without -n every line is printed.
            if op.params.get("keep_matched"):
                frags.append(f"where {{|r| $r =~ {_qsq(pat)} }}")
            frags.append(
                f"each {{|r| $r | str replace {all_flag}{flag}{_qsq(pat)} "
                f"{_qsq(rep)}}}")
            b.add(" | ".join(frags))
            b.stream = "vals"
        else:
            raise ConversionError(f"sed on {b.stream} not supported")

    def _op_tr(self, b: _Builder, op: Op):
        if b.stream in ("lines", "vals"):
            w = "uppercase" if op.params["mode"] == "upper" else "lowercase"
            b.add(f"each {{|r| $r | str {w}}}")
            b.stream = "vals"
        else:
            raise ConversionError(f"tr on {b.stream} not supported")

    def _op_cut(self, b: _Builder, op: Op):
        col = op.params['col']
        if b.stream == "lines":
            delim_ref = op.params.get("delim_ref")
            delim_expr = f"${delim_ref}" if delim_ref else _q(op.params["delim"])
            b.add(f'each {{|l| $l | split row {delim_expr} | '
                  f'get --optional {col} | default "" }}')
            b.stream = "vals"
        elif b.stream == "rows":
            # tsv/csv rows already expose the field as a named column; cut just
            # projects it (fields is later narrowed, so downstream sort/uniq see
            # a single value stream).
            b.add(f"get {b.rcol(col)}")
            b.stream = "vals"
        else:
            raise ConversionError(f"cut on {b.stream} not supported")

    # =====================================================================
    # jq
    # =====================================================================
    def _jq_operand(self, c: dict) -> str:
        """Record-field operand for a jq cond: ``$r.f`` with an optional
        `default N` (jq ``// N`` for null fields) and `into float` cast (jq
        ``| tonumber`` for JSON string numbers)."""
        e = f"$r.{c['field']}"
        if c.get("default"):
            e = f"({e} | default {c['default']})"
        if c.get("cast"):
            e = f"({e} | into float)"
        return e

    def _op_jq_where(self, b: _Builder, op: Op):
        conds = op.params["conds"]
        fields = op.params.get("fields") or [conds[0]["field"]]
        # nu's paren cell-path shorthand `where (mem > 85)` treats `mem` as a
        # command; the closure form resolves record fields as variables.
        def _jq_val(v):
            return "null" if v == "null" else _val(v)
        cond_parts = " and ".join(
            f"{self._jq_operand(c)} {c['op']} {_jq_val(c['val'])}"
            for c in conds)
        b.add(f"where {{|r| {cond_parts} }}")
        if op.params.get("first"):
            b.add(f"first {op.params['first']}")
        if len(fields) == 1:
            b.add(f"get {fields[0]}")
            b.stream = "vals"
        else:
            b.add("select " + " ".join(fields))
            b.rows_name(list(fields))

    def _op_jq_group(self, b: _Builder, op: Op):
        field = op.params["field"]
        template = op.params["template"]
        m = re.search(r"\\\(\s*\[\s*\[\.\]\.(\w+)\s*\]\s*\|\s*add\s*\)", template)
        if not m:
            raise ConversionError(
                f"unsupported jq group template {template[:40]}")
        val = m.group(1)
        b.add(f"group-by {field}")
        b.add(f"items {{|k,v| {{key: $k, s: ($v | get {val} | into float | math sum)}}}}")
        b.rows_name(["key", "s"])
        # jq template prints group key first then the summed value
        b.print_order = ["key", "s"]

    # =====================================================================
    # find
    # =====================================================================
    def _op_source_find(self, b: _Builder, op: Op):
        # glob must stay unquoted: a quoted `ls "dir/**/*"` is treated as a
        # literal filename by nu and fails with "No matches found".
        path = op.params["path"].rstrip("/") + "/**/*"
        b.add(f"ls {path}")
        b.stream = "rows"
        b.kind = "files"

    def _op_f_filter_file(self, b: _Builder, op: Op):
        b.add("where type == file")

    def _find_rows(self, b: _Builder, op: Op):
        """thin {name, sz} rows from `ls` file rows; print order comes from
        the bash find's -printf/%s %p variants."""
        b.add("each {|f| {name: $f.name, sz: ($f.size | into int)}}")
        b.rows_name(["name", "sz"])
        b.print_order = op.params.get("print_order") or ["name"]
        b.sep = op.params.get("sep", " ")

    def _op_f_gt_size(self, b: _Builder, op: Op):
        self._find_rows(b, op)
        b.add(f"where sz > {op.params['size']}")

    def _op_f_size(self, b: _Builder, op: Op):
        self._find_rows(b, op)

    def _op_f_list(self, b: _Builder, op: Op):
        self._find_rows(b, op)

    # =====================================================================
    # tee: the stream continues, and a copy of the text goes to a file
    # =====================================================================
    def _op_tee(self, b: _Builder, op: Op):
        """`cmd | tee FILE` — Nu's `tee` takes a closure and hands it the same
        input, so the closure renders this point's lines through `$in` and saves
        them, exactly the bytes bash would have written."""
        inner = self._save(self._lines_expr(b, head="$in", nl=True), op)
        b.add(f"tee {{ {inner} }}")

    # =====================================================================
    # `while IFS= read -r VARS; do BODY; done`
    # =====================================================================
    def _op_while_read(self, b: _Builder, op: Op):
        """The line loop: `each` over the source's lines, body included.

        A `print` in the body writes to stdout on its own, and `each` collects
        the body's (null) return values, so a trailing `| ignore` drops that
        list — the same shape `_for_to_nu` emits for a `for` loop.
        """
        path = op.params.get("path")
        if path is not None:
            lines = f"open --raw {_q(path)} | lines"
        elif b.chunks:
            lines = self._lines_expr(b)
        else:
            raise ConversionError("a while loop with neither a file nor a "
                                  "pipeline feeding it")
        global _STR_VARS
        var = op.params["var"]
        body_stmts = op.params["body"]
        if _has_assign(body_stmts):
            # A body that re-assigns a variable needs the loop to write the
            # *caller's* binding, and a Nu closure (the `each` form below)
            # cannot.  A native `for` loop can — so the accumulating loop is
            # lowered to `for` over the same lines, which is faithful because
            # the accepted `while read` shape has no break/continue and reads
            # exactly these lines.
            if "l" in var:
                raise ConversionError(
                    "a `while read` loop whose variable is named `l` cannot be "
                    "carried through the `for` lowering (the loop name is "
                    "reserved); rename the variable")
            saved = _STR_VARS
            _STR_VARS = saved | set(var)
            try:
                body = self._read_bindings(op) + _body_to_nu(body_stmts)
            finally:
                _STR_VARS = saved
            out = [f"for l in ({lines}) {{"]
            out += ["  " + ln for ln in body]
            out.append("}")
            b.chunks = ["\n".join(out)]
            return
        saved = _STR_VARS
        _STR_VARS = saved | set(var)
        try:
            body = self._read_bindings(op) + _body_to_nu(body_stmts)
        finally:
            _STR_VARS = saved
        out = [f"{lines} | each {{|l|"]
        out += ["  " + ln for ln in body]
        out.append("}")
        out.append("| ignore")
        b.chunks = ["\n".join(out)]

    def _read_bindings(self, op: Op) -> list:
        """The `let` lines that bind the loop's variables to the line's fields."""
        variables = list(op.params["var"])
        ifs = op.params.get("ifs")
        if len(variables) == 1 and ifs == "":
            return [f"let {variables[0]} = $l"]
        if len(variables) == 1 and ifs is None:
            # bash strips the IFS whitespace off both ends of the line it reads
            return [f"let {variables[0]} = ($l | str trim)"]
        if ifs != "\t":
            raise ConversionError(
                f"a `read` splitting on {ifs!r} has no Nushell rendering; the "
                f"subset splits on a tab")
        sep = "(char tab)"
        out = []
        for k, name in enumerate(variables):
            if k < len(variables) - 1:
                out.append(f"let {name} = ($l | split row {sep} | get {k})")
            else:
                # bash gives the last variable the rest of the line, separators
                # included
                out.append(f"let {name} = ($l | split row {sep} | skip {k} "
                           f"| str join {sep})")
        return out

    # =====================================================================
    # render
    # =====================================================================
    def _lines_expr(self, b: _Builder, head: str | None = None,
                    nl: bool = False) -> str:
        """A Nu expression for the pipeline's output *lines*, as a list of
        strings — one element per line bash would have printed.

        ``head`` replaces the reconstructed pipeline prefix inside a `tee`
        closure, where the lines arrive as `$in` rather than as a re-run of the
        whole chain.  ``nl`` appends the newline bash ends every line with,
        which is what a redirect or a `tee` writes (see ``_save``).
        """
        src = b.piped() if head is None else head
        tail = "(char nl)" if nl else ""
        if b.stream == "lines":
            if not nl:
                return src
            return f'{src} | each {{|x| $"($x){tail}"}}'
        if b.stream == "vals":
            return f'{src} | each {{|x| $"($x){tail}"}}'
        if b.stream == "rows":
            names = b.print_order or [b.col(i) for i in range(b.ncols)]
            if b.table and b.positional and not b.print_order:
                # A tsv/csv read that never named a column (a bare pass-through:
                # `tail -n +2 data.tsv | head -2`) prints the record's own
                # fields, joined by the file's separator and *all* of them —
                # naming a subset would drop the rest, and naming none used to
                # print a run of blank lines.
                joined = (f'$r | values | str join "{_nu_text(b.sep)}"')
                if nl:
                    return f"{src} | each {{|r| ({joined}) + (char nl)}}"
                return f"{src} | each {{|r| {joined}}}"
            return f"{src} | each {{|r| {self._row_tpl(names, b.sep, nl, b.uniq_count_format)}}}"
        if b.stream == "value":
            # one scalar, so one line — but still a *list*, so the save below
            # writes it with the same trailing newline bash does
            return f"[{src}]"
        raise ConversionError(f"cannot render stream {b.stream}")

    def _save(self, lines: str, op: Op) -> str:
        """`<lines> | save ... FILE` — the bytes bash writes for `> FILE` / `tee`.

        bash writes each line *followed by* a newline, and writes a genuinely
        empty file for an empty stream.  `save` on a list of strings agrees for
        a non-empty list but writes a bare newline for an empty one, so the
        newline is built into each line (``nl=True``) and the pieces are joined
        here — which is right in both cases.
        """
        append = "-a" if op.params.get("append") else "-f"
        return (f"{lines} | str join \"\" | save {append} "
                f"{_q(op.params['path'])}")

    def _render(self, b: _Builder, op: Op | None = None,
                display: bool = True) -> str:
        path = op.params.get("path") if op is not None else None
        if path is not None:
            return self._save(self._lines_expr(b, nl=True), op)
        if b.stream == "value":
            if b.count_filename is not None:
                return (f'print (({b.piped()} | into string) + " " + '
                        f'{_qtext(b.count_filename)})')
            return f"print ({b.piped()})"
        # Each Bash output line ends in a newline. Build it per item so an
        # empty stream produces no bytes, including for mid-script pipelines.
        rendered = f'{self._lines_expr(b, nl=True)} | str join ""'
        return rendered if display else f'print -n ({rendered})'

    def _row_tpl(self, names: list[str], sep: str = " ",
                 nl: bool = False, uniq_count_format: bool = False) -> str:
        """The `$"(...)"` template for one row.

        ``sep`` is the *real* character between the fields (a `find -printf`
        with a tab keeps printing tabs all the way down the pipeline), encoded
        here as the Nushell source escape for it.  ``nl`` appends the line's
        newline, for the redirect/`tee` write.
        """
        parts = [f"($r.{n})" for n in names]
        if uniq_count_format and names == ["column0", "column1"]:
            parts[0] = '($r.column0 | fill -a right -w 7)'
        return '$"' + _nu_text(sep).join(parts) + ("(char nl)" if nl else "") + '"'


def _order_tokens(tokens: list | None, which: str) -> list[str]:
    if not tokens:
        return ["key", "sum"] if which == "sum" else ["key", "count"]
    return [{"key": "key", "sum": "sum", "count": "count"}[t] for t in tokens]


# =====================================================================
# statements (assign / echo / if / for)
# =====================================================================

def _var_interp(value: str) -> str:
    """The Nu expression for an assignment's right-hand side.

    ``$name`` (and ``${name}``) in the value are live references, everything
    else is literal — the IR's one text spelling (``ir.text_refs``).  A value
    that is nothing but a reference is that variable; a mixed one is one
    interpolated string.  The old code fell through to ``_val`` for both, so
    ``x=$y`` was delivered as the literal string ``"$y"`` and printed the
    dollar sign instead of y's value.
    """
    value = value.strip()
    if value.startswith("$(") and value.endswith(")"):
        inner = value[2:-1]
        return nu_expr(inner)
    parts = text_refs(value)
    refs = [v for kind, v in parts if kind == "ref"]
    ariths = [v for kind, v in parts if kind == "arith"]
    if not refs and not ariths:
        literal = "".join(v for _, v in parts).strip("'\"")
        if _is_num(literal):
            return literal
        return _qtext(literal)
    if len(parts) == 1 and refs:
        return "$" + refs[0]
    if len(parts) == 1 and ariths:
        return f"({_arith_nu(ariths[0])})"
    return '$"' + _echo_body(parts) + '"'


def nu_expr(bash_cmd: str) -> str:
    """Translate a bash pipeline into a Nu *capture expression* for $()."""
    from .bash_to_ir import bash_to_ir
    script = bash_to_ir(bash_cmd)
    if len(script.stmts) != 1 or not isinstance(script.stmts[0], Pipeline):
        raise ConversionError("capture RHS must be a single pipeline")
    return _NuGen().pipeline(script.stmts[0], for_capture=True)


def _chain_elem_nu(st, fail_soft: bool = False) -> str:
    """One `&&` element's Nu text (left elements fail through a caught error)."""
    if isinstance(st, Pipeline):
        return _NuGen().pipeline(st, display=False, fail_soft=fail_soft)
    if isinstance(st, Stmt):
        return stmt_to_nu(st)
    raise ConversionError(f"unknown && element type {type(st).__name__}")


def _and_to_nu(st: Stmt, last: bool = False) -> str:
    """`A && B` → `if (try { A; true } catch { false }) { B }`.

    `try`/`catch` is the short-circuit: the right-hand side runs only when the
    left succeeded (a Nu `do {...}` would run it regardless).  When the chain is
    the last statement, a failed left must leave the same non-zero status Bash
    leaves (`false && echo x` exits 1), so a final `else { exit 1 }` restores it.
    """
    elems = st.body
    if not elems:
        raise ConversionError("an empty && chain")
    left, rest = elems[0], elems[1:]
    out = ["if (try {"]
    for elem in left:
        for ln in _chain_elem_nu(elem, fail_soft=True).splitlines():
            out.append("  " + ln)
    out.append("  true")
    out.extend(["} catch {", "  false", "}) {"])
    if len(rest) == 1:
        right = "\n".join(_chain_elem_nu(e, fail_soft=False) for e in rest[0])
    else:
        nested = Stmt("and_chain", {}, body=rest)
        right = _and_to_nu(nested, last)
    for ln in right.splitlines():
        out.append("  " + ln)
    out.append("}")
    if last:
        out[-1] = "} else {"
        out.extend(["  exit 1", "}"])
    return "\n".join(out)


def stmt_to_nu(st: Stmt, last: bool = False) -> str:
    t = st.st_type
    if t == "assign":
        name = st.params["name"]
        value = st.params["value"]
        if isinstance(value, dict) and "arith" in value:
            expr = _arith_nu(value["arith"])
        else:
            expr = _var_interp(value)
        if name in _DECLARED:
            # a second assignment to a name *mutates* it in Bash; Nu needs the
            # binding declared `mut` and the assignment spelled `$name = …`
            return f"${name} = ({expr})"
        _DECLARED.add(name)
        keyword = "mut" if _ASSIGN_COUNTS.get(name, 0) > 1 else "let"
        return f"{keyword} {name} = ({expr})"
    if t == "echo":
        text = st.params["text"]
        nl = st.params.get("nl", True)
        flag = "" if nl else "-n "
        if not text:
            return f'print {flag}""'
        return f"print {flag}{_print_expr(text)}"
    if t == "if":
        return _if_to_nu(st)
    if t == "and_chain":
        return _and_to_nu(st, last)
    if t == "while":
        return _while_to_nu(st)
    if t == "for":
        return _for_to_nu(st)
    if t == "for_glob":
        return _for_to_nu(st)
    if t == "block":
        # `command -v X` tool-availability guard unwrapped: only the then-branch
        # (the fallback is dead in the compat environment where X is installed).
        return "\n".join(_body_to_nu(st.body[0]))
    if t == "nop":
        # dropped robustness guard (`if [ ! -f x ]; then ... exit; fi`) — dead
        # on the correct workspace; renders to nothing.
        return ""
    if t == "write":
        return _write_to_nu(st)
    if t == "passthrough":
        # Nu the recogniser could not classify, kept as text (see
        # ``nu_to_ir``).  Its Nu image is itself: this leg renders Nu, so there
        # is nothing to spell -- only ``ir_to_bash`` needs markers, because
        # Bash has no room for raw Nu.  Reading it back is a no-op, which is
        # what makes ``ir_to_nu(nu_to_ir(x)) == x`` hold through an opaque
        # region as well as a translated one.
        text = st.params.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ConversionError("malformed passthrough statement")
        return text
    if t == "funcdef":
        name = st.params["name"]
        arity = st.params["params"]
        if not re.fullmatch(r"[A-Za-z_]\w*", name or ""):
            raise ConversionError(f"function name {name!r} is not an identifier")
        slot = ", ".join(f'{arith.arg_name(k)}: string = ""'
                         for k in range(1, arity + 1))
        global _STR_VARS
        saved = _STR_VARS
        _STR_VARS = saved | {arith.arg_name(k) for k in range(1, arity + 1)}
        try:
            body_lines = _body_to_nu(st.body)
        finally:
            _STR_VARS = saved
        out = [f"def {name} [{slot}] {{"]
        for ln in body_lines:
            out.append("  " + ln)
        out.append("}")
        return "\n".join(out)
    if t == "funcall":
        name = st.params["name"]
        args = st.params["args"]
        words = " ".join(_print_expr(a) for a in args)
        return f"{name} {words}" if words else name
    raise ConversionError(f"unknown statement {t}")


def _text_to_nu(text: str) -> str:
    """Bash text with ``$var`` references → the body of a Nu ``$"…"`` literal.

    A literal parenthesis is escaped: Nu interpolates ``( … )`` inside
    ``$"…"``, so an unescaped one would be read as a subexpression (a `write`
    line such as ``(done)`` would try to run a command named `done`).
    """
    body = _nu_text(text).replace("(", "\\(").replace(")", "\\)")
    return re.sub(r"\$(\w+)", r"($\1)", body)


def _write_to_nu(st: Stmt) -> str:
    """`write` — bash text (a formatted printf line) saved to a file.

    `save` writes a string verbatim, so the line's newline stays in the string
    and the file gets exactly the bytes bash would have written.
    """
    append = "-a" if st.params.get("append") else "-f"
    return (f'$"{_text_to_nu(st.params["text"])}" | save {append} '
            f'{_q(st.params["path"])}')


_NUMERIC_TEST_OPS = {"-gt": ">", "-lt": "<", "-ge": ">=", "-le": "<=",
                     "-eq": "==", "-ne": "!="}
_STRING_TEST_OPS = {"=": "==", "==": "==", "!=": "!="}
_UNARY_FILE_TESTS = ("-f", "-e", "-d")


def _if_to_nu(st: Stmt) -> str:
    negate = "not (" if st.params.get("negate") else ""
    close = ")" if st.params.get("negate") else ""
    cond = _cond_to_nu(st.params["cond"])
    out = [f"if {negate}{cond}{close} {{"]
    for ln in _body_to_nu(st.body[0]):
        out.append("  " + ln)
    if len(st.body) > 1 and st.body[1]:
        out.append("} else {")
        for ln in _body_to_nu(st.body[1]):
            out.append("  " + ln)
    out.append("}")
    return "\n".join(out)


def _while_to_nu(st: Stmt) -> str:
    out = [f"while {_cond_to_nu(st.params['cond'])} {{"]
    for ln in _body_to_nu(st.body):
        out.append("  " + ln)
    out.append("}")
    return "\n".join(out)


def _cond_to_nu(cond) -> str:
    """The Nushell condition text for an IR test tuple."""
    a, op, b = cond
    if op in _NUMERIC_TEST_OPS:
        # Bash's numeric tests coerce both operands to integers (and the value
        # may be a quoted string, e.g. `n="$count"`); Nu will not compare a
        # string with an int, so the coercion is spelled out.  Without it,
        # `if [ "$n" -gt 3 ]` was delivered as `if n > 3` — Nu read `n` as the
        # *literal* string "n", i.e. the condition answered a different
        # question, or refused the script at run time.
        return (f"{_operand(a, numeric=True)} {_NUMERIC_TEST_OPS[op]} "
                f"{_operand(b, numeric=True)}")
    if op in _STRING_TEST_OPS:
        # Bash's `=`/`!=` are *string* comparisons even when both sides look
        # numeric (`[ "$x" = "1" ]` is true for x="1"); Nu's `==` between an int
        # and a string is simply false, so the sides are coerced to strings.
        # Without the coercion a numeric-looking operand silently answered
        # "no" (and a numeric `case` pattern compared against an int).
        return (f"{_string_operand(a)} {_STRING_TEST_OPS[op]} "
                f"{_string_operand(b)}")
    if op in _UNARY_FILE_TESTS:
        return _file_test(op, a)
    raise ConversionError(f"unsupported if operator {op}")


def _string_operand(s: str) -> str:
    """A test operand forced to the string Bash's `=` compares."""
    s = s.strip()
    ref = re.fullmatch(r"\$\{?(\w+)\}?", s)
    if ref:
        return f"(${ref.group(1)} | into string)"
    return _qtext(s.strip("'\""))


def _file_test(op: str, path: str) -> str:
    """``[ -f X ]`` / ``[ -e X ]`` / ``[ -d X ]`` → a Nu path test."""
    path = path.strip()
    if re.fullmatch(r"\$?\{?\w+\}?", path) and path.startswith("$"):
        name = re.fullmatch(r"\$\{?(\w+)\}?", path).group(1)
        target = "$" + name
    else:
        target = _val(path)
    if op in ("-f", "-e"):
        return f"({target} | path exists)"
    return f'(({target} | path type) == "dir")'


def _operand(s: str, numeric: bool = False) -> str:
    """A test operand: `$x` → Nu variable reference; numeric → quoted bare.

    The ``$`` must survive: Nu reads a bare word in a condition as a *string
    literal* (`if ans == "yes"` compares "ans"), so dropping it — as this used
    to — made every variable condition answer a different question.
    """
    s = s.strip()
    ref = re.fullmatch(r"\$\{?(\w+)\}?", s)
    if ref:
        if numeric:
            return f"(${ref.group(1)} | into int)"
        return f"${ref.group(1)}"
    return _val(s)


def _body_to_nu(body: list) -> list[str]:
    out = []
    for st in body:
        if isinstance(st, Pipeline):
            out.append(_NuGen().pipeline(st))
        elif isinstance(st, Stmt):
            out.append(stmt_to_nu(st))
    return out


def _glob_expr(pattern: str) -> str:
    """Nu expression for Bash's pathname expansion of ``pattern``.

    Nu's ``glob`` yields *absolute* paths, in filesystem order, and includes
    dot-files; Bash expands to the paths as written (so ``logs/*.log`` keeps its
    ``logs/`` prefix), in sorted order, and a ``*`` never matches a leading dot
    unless the pattern's own component starts with one.  The rendered expression
    reproduces all three — relative spelling, sort, and the dot-file rule — and
    falls back to the literal pattern when nothing matches, which is Bash's
    no-match iteration.  Absolute and ``~`` patterns are refused by the parser.
    """
    # With Bash's default `globstar` setting, repeated `*` characters do not
    # recurse: `**/*.txt` means one directory level, just like `*/*.txt`.
    # Nushell's glob treats `**` as recursive, so collapse runs of stars before
    # handing the pattern to it.
    nu_pattern = re.sub(r"\*+", "*", pattern)
    pattern_parts = [part for part in pattern.split("/") if part not in ("", ".")]
    relative = '($p | path relative-to (pwd) | path split | str join "/")'
    body = f"glob {_q(nu_pattern)}"
    # Nu includes dot-files in glob results. Bash only includes a dot-prefixed
    # path component when the corresponding pattern component begins with a
    # literal dot (unless dotglob is enabled, which this subset does not model).
    hidden_filters = [
        f"not (((($p | path relative-to (pwd) | path split) | get {index}) "
        f"| str starts-with \".\"))"
        for index, part in enumerate(pattern_parts)
        if not part.startswith(".")
    ]
    if hidden_filters:
        body += " | where {|p| " + " and ".join(hidden_filters) + "}"
    if pattern.startswith("./"):
        body += f' | each {{|p| ("./" + {relative})}}'
    else:
        body += f' | each {{|p| {relative}}}'
    inner = body + " | sort"
    return f'(if (({inner}) | is-empty) {{ [{_q(pattern)}] }} else {{ {inner} }})'


def _for_body_under(b: list, var: str) -> list:
    """Render a loop body with the loop variable marked as a *string*.

    Both Bash `for` forms iterate words, so `$i` is text even for `1 2 3`;
    arithmetic on it has to coerce, exactly as for a `read` variable.
    """
    global _STR_VARS
    saved = _STR_VARS
    _STR_VARS = saved | {var}
    try:
        return _body_to_nu(b)
    finally:
        _STR_VARS = saved


def _for_to_nu(st: Stmt) -> str:
    var = st.params["var"]
    if st.st_type == "for_glob":
        expr = _glob_expr(st.params["pattern"])
        out = [f"for {var} in {expr} {{"]
        for ln in _for_body_under(st.body, var):
            out.append("  " + ln)
        out.append("}")
        return "\n".join(out)
    # Bash `for ... in` words are strings even when they look numeric: `01`
    # must not become Nu's integer 1.
    items = " ".join(_q(x) for x in st.params["items"])
    out = [f"[{items}] | each {{|{var}|"]
    for ln in _for_body_under(st.body, var):
        out.append("  " + ln)
    out.append("}")
    # `each` collects the body's return values (null for every `print`); a
    # trailing `| ignore` drops that list so nu doesn't render an empty table.
    out.append("| ignore")
    return "\n".join(out)


# =====================================================================
# top-level API
# =====================================================================

def _ir_to_nu_unlocked(script: Script) -> str:
    """Render a full Bash script IR to Nu."""
    global _ASSIGN_COUNTS, _DECLARED, _STR_VARS
    _ASSIGN_COUNTS = {}
    _DECLARED = set()
    _STR_VARS = set()
    _count_assigns(script.stmts)
    lines = []
    stmts = script.stmts
    for i, st in enumerate(stmts):
        last = i == len(stmts) - 1
        if isinstance(st, Pipeline):
            lines.append(_NuGen().pipeline(st, display=last))
        elif isinstance(st, Stmt):
            lines.append(stmt_to_nu(st, last=last))
        else:
            raise ConversionError(f"unknown statement type {type(st).__name__}")
    return "\n".join(lines)


def ir_to_nu(script: Script) -> str:
    """Render IR with isolated per-call module state."""
    with CONVERSION_STATE_LOCK:
        return _ir_to_nu_unlocked(script)
