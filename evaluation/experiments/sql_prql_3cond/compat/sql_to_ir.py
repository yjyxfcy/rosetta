"""SQL AST → Relational IR (via sqlglot).

Only the relational subset used by the benchmark is expanded; anything else
raises a ConversionError so the task is *recorded* as unsupported instead of
being silently mistranslated. Coverage (per the paper):
  SELECT / FROM / WHERE / INNER JOIN / GROUP BY / HAVING / ORDER BY / LIMIT /
  OFFSET / COUNT / SUM / AVG / MIN / MAX / arithmetic expressions / aliases /
  table aliases / DISTINCT / IN (value list) / BETWEEN.

Deliberately excluded, because PRQL 0.13 has no semantic equivalent (the na-
ive rendering compiles to REGEXP, which changes semantics):
  LIKE / NOT LIKE.

Table aliases (``FROM orders o``) are resolved back to real table names in
the rendered PRQL, because PRQL has no alias concept and references relations
by table name.
"""
from __future__ import annotations

import sqlglot
from sqlglot import exp

from compat.ir import Join, Relation


class ConversionError(Exception):
    """The SQL construct is outside the compat layer's supported subset."""


# SQL → PRQL operator mapping for binary expressions.
_BIN_OPS = {
    exp.EQ: "==", exp.NEQ: "!=",
    exp.GT: ">", exp.GTE: ">=", exp.LT: "<", exp.LTE: "<=",
    exp.And: "&&", exp.Or: "||",
    exp.Add: "+", exp.Sub: "-", exp.Mul: "*", exp.Div: "/", exp.Mod: "%",
}
_AGG_OUT = {exp.Count: "count", exp.Sum: "sum", exp.Avg: "average",
            exp.Min: "min", exp.Max: "max"}

# SQL datatype -> PRQL cast type.  PRQL 0.13 renders a cast via the pipeline
# form ``x | as <type>`` (infix ``x as type`` is not accepted), and the type
# names map to SQL ``CAST`` in prqlc's output, which SQLite executes natively.
_CAST_TYPES = {
    exp.DataType.Type.FLOAT: "float",
    exp.DataType.Type.DOUBLE: "float",
    exp.DataType.Type.INT: "int",
    exp.DataType.Type.BIGINT: "int",
    exp.DataType.Type.SMALLINT: "int",
    exp.DataType.Type.TINYINT: "int",
    exp.DataType.Type.TEXT: "text",
    exp.DataType.Type.VARCHAR: "text",
    exp.DataType.Type.CHAR: "text",
    exp.DataType.Type.BOOLEAN: "bool",
    exp.DataType.Type.DATE: "date",
    exp.DataType.Type.TIMESTAMP: "datetime",
    exp.DataType.Type.DATETIME: "datetime",
}


class _Renderer:
    """Renders sqlglot expression nodes into PRQL expression text.

    alias_map : alias -> real table name (resolved for unqualified renderings).
    agg_subst : rendered aggregate text -> alias (for HAVING to reference the
                aggregate's select alias instead of recomputing it).
    """

    def __init__(self, alias_map: dict[str, str] | None = None,
                 agg_subst: dict[str, str] | None = None):
        self.alias_map = alias_map or {}
        self.agg_subst = agg_subst or {}
        self.has_agg = False

    def render(self, node: exp.Expression) -> str:
        return self._r(node)

    def _r(self, node) -> str:
        if isinstance(node, exp.Column):
            if node.table:
                t = self.alias_map.get(node.table, node.table)
                return f"{t}.{node.name}"
            return node.name
        if isinstance(node, exp.Star):
            return "*"
        if isinstance(node, exp.Alias):
            return self._r(node.this)
        if isinstance(node, exp.Literal):
            return _literal(node)
        if isinstance(node, exp.Null):
            return "null"
        if isinstance(node, exp.Boolean):
            return "true" if node.this else "false"
        if isinstance(node, exp.Identifier):
            return node.name
        if isinstance(node, exp.Paren):
            return f"({self._r(node.this)})"
        if isinstance(node, exp.Not):
            return f"!({self._r(node.this)})"
        if isinstance(node, exp.Neg):
            return f"-({self._r(node.this)})"
        if isinstance(node, exp.Cast):
            arg = self._r(node.this)
            to = node.args.get("to")
            t = _CAST_TYPES.get(to.this) if isinstance(to, exp.DataType) else None
            if t is None:
                raise ConversionError(
                    f"CAST to {to.sql() if to else None} not supported")
            return f"({arg} | as {t})"

        if isinstance(node, exp.In):
            vals = node.args.get("expressions")
            if vals is None:
                raise ConversionError("IN (subquery) not supported")
            parts = [f"({self._r(node.this)} == {self._r(v)})" for v in vals]
            return "(" + " || ".join(parts) + ")"
        if isinstance(node, exp.Is):
            return f"{self._r(node.this)} == null"
        if isinstance(node, exp.Like):
            raise ConversionError("LIKE not supported (PRQL has no LIKE operator)")
        if isinstance(node, exp.Between):
            x = self._r(node.args["this"])
            lo = self._r(node.args["low"])
            hi = self._r(node.args["high"])
            return f"({x} >= {lo} && {x} <= {hi})"
        if isinstance(node, exp.Tuple):
            raise ConversionError("tuple outside IN(list) not supported")

        for cls, prql_name in _AGG_OUT.items():
            if isinstance(node, cls):
                self.has_agg = True
                arg = node.this
                is_star = arg is None or isinstance(arg, exp.Star)
                if isinstance(node, exp.Count):
                    if is_star:
                        txt = "count this"
                    elif isinstance(arg, exp.Distinct):
                        inner = arg.expressions[0] if arg.expressions else None
                        txt = f"count_distinct {self._r(inner)}"
                    else:
                        txt = f"count {self._r(arg)}"
                else:
                    if is_star:
                        txt = f"{prql_name} null"
                    else:
                        txt = f"{prql_name} {self._r(arg)}"
                return self.agg_subst.get(txt, txt)

        for cls, op in _BIN_OPS.items():
            if isinstance(node, cls):
                left = self._r(node.left)
                right = self._r(node.right)
                # An aggregate call nested as a binary operand needs its own
                # parens, else ``sum a + sum b`` parses as one fuzzy call.
                if _subtree_has_agg(node.left):
                    left = f"({left})"
                if _subtree_has_agg(node.right):
                    right = f"({right})"
                return f"({left} {op} {right})"

        if isinstance(node, exp.Anonymous):
            args = ", ".join(self._r(a) for a in node.expressions)
            return f"{node.name}({args})"

        raise ConversionError(
            f"unsupported expression node {type(node).__name__}: {node.sql()}")


def _literal(node: exp.Literal) -> str:
    if node.is_string:
        s = node.this
        return "'" + s.replace("'", "''") + "'"
    return str(node.this)


def _is_agg_call(node) -> bool:
    return any(isinstance(node, cls) for cls in _AGG_OUT)


def _subtree_has_agg(node) -> bool:
    """True if the expression subtree contains an aggregate call anywhere."""
    if _is_agg_call(node):
        return True
    for child in node.args.values():
        if isinstance(child, list):
            if any(isinstance(c, exp.Expression) and _subtree_has_agg(c)
                   for c in child):
                return True
        elif isinstance(child, exp.Expression) and _subtree_has_agg(child):
            return True
    return False


def _collect_agg_nodes(node, out: list) -> None:
    """Gather aggregate call nodes depth-first (never descend into an agg's
    own arguments — an aggregate's arguments are not aggregates)."""
    for cls in _AGG_OUT:
        if isinstance(node, cls):
            out.append(node)
            return
    for child in node.args.values():
        if isinstance(child, list):
            for c in child:
                if isinstance(c, exp.Expression):
                    _collect_agg_nodes(c, out)
        elif isinstance(child, exp.Expression):
            _collect_agg_nodes(child, out)


def _synthesize_agg_refs(text, node, alias_map, agg_subst, rel, prefix) -> str:
    """Replace un-substituted aggregate calls in ``text`` with synthetic IR
    aggregate references (``_<prefix>_k``) so HAVING / ORDER BY can name an
    aggregate that is not in the SELECT projection.  The pairs are appended to
    ``rel.extra_agg`` and rendered into the aggregate{} by ir_to_prql."""
    aggs: list = []
    _collect_agg_nodes(node, aggs)
    for a in aggs:
        pure = _Renderer(alias_map).render(a)
        if pure in agg_subst:
            continue  # already substituted to a select alias
        ref = next((r for r, p in rel.extra_agg if p == pure), None)
        if ref is None:
            ref = f"_{prefix}_{len(rel.extra_agg)}"
            rel.extra_agg.append((ref, pure))
        text = text.replace(pure, ref)
    return text


def convert(sql: str) -> Relation:
    """Parse a SELECT statement into a Relational IR Relation."""
    try:
        select = sqlglot.parse_one(sql, read="sqlite")
    except Exception as e:  # parse failure
        raise ConversionError(f"sqlglot parse failed: {e}") from e

    if not isinstance(select, exp.Select):
        raise ConversionError(f"not a SELECT statement: {type(select).__name__}")
    if select.args.get("with_"):
        raise ConversionError("WITH (CTE) not supported")

    # ---- FROM (single table for the subset) ----
    from_ = select.args.get("from_")
    if from_ is None or not isinstance(from_.this, exp.Table):
        raise ConversionError("missing or non-table FROM")
    rel = Relation(from_table=from_.this.name)
    alias_map: dict[str, str] = {}
    used_tables = {from_.this.name}
    if from_.this.alias:
        alias_map[from_.this.alias] = from_.this.name

    # ---- JOINs (inner only, with ON) ----
    for j in select.args.get("joins") or []:
        side = (j.args.get("side") or "INNER").upper()
        kind = (j.args.get("kind") or "INNER").upper()
        if side != "INNER" or kind != "INNER":
            raise ConversionError(
                f"join kind '{side or kind}' not supported (inner-only subset)")
        if not isinstance(j.this, exp.Table):
            raise ConversionError("non-table join target not supported")
        cond = j.args.get("on")
        if cond is None:
            raise ConversionError("join without ON not supported")
        jtable = j.this.name
        if jtable in used_tables:
            raise ConversionError(
                f"self-join (or repeated table) '{jtable}' not supported")
        used_tables.add(jtable)
        if j.this.alias:
            if j.this.alias in alias_map:
                raise ConversionError(
                    f"duplicate alias '{j.this.alias}' not supported")
            alias_map[j.this.alias] = jtable
        cond_text = _Renderer(alias_map).render(cond)
        rel.joins.append(Join(table=jtable, condition=cond_text, kind="inner"))

    # ---- WHERE ----
    if select.args.get("where"):
        rel.where.append(_Renderer(alias_map).render(select.args["where"].this))

    # ---- SELECT list (before HAVING, so aggregate aliases are known) ----
    distinct = bool(select.args.get("distinct", False))
    rel.distinct = distinct
    agg_subst: dict[str, str] = {}
    for i, e in enumerate(select.expressions):
        r = _Renderer(alias_map)
        txt = r.render(e)
        alias = e.alias if isinstance(e, exp.Alias) else None
        rel.project.append((txt, alias, r.has_agg))
        if r.has_agg:
            inner = e.this if isinstance(e, exp.Alias) else e
            if _is_agg_call(inner):
                # Unaliased SELECT aggregates keep the same ``_agg_{i}`` name
                # ir_to_prql assigns, so HAVING/ORDER BY can reference them.
                pure = _Renderer(alias_map).render(inner)
                agg_subst[pure] = alias or f"_agg_{i}"

    # ---- GROUP BY / HAVING ----
    if select.args.get("group"):
        rel.group_by = [_Renderer(alias_map).render(g)
                        for g in select.args["group"].expressions]
    if select.args.get("having"):
        hnode = select.args["having"].this
        htext = _Renderer(alias_map, agg_subst).render(hnode)
        htext = _synthesize_agg_refs(htext, hnode, alias_map, agg_subst,
                                     rel, "hagg")
        rel.having.append(htext)

    # ---- ORDER BY ----
    if select.args.get("order"):
        for o in select.args["order"].expressions:
            desc = bool(o.args.get("desc", False))
            key = o.this
            if isinstance(key, exp.Literal) and not key.is_string:
                idx = int(key.this) - 1  # ORDER BY 1 -> first projected column
                if 0 <= idx < len(rel.project):
                    expr_txt, alias, _ = rel.project[idx]
                    rel.order_by.append((alias or expr_txt, desc))
                else:
                    raise ConversionError(f"ORDER BY index {key.this} out of range")
            else:
                otext = _Renderer(alias_map, agg_subst).render(key)
                otext = _synthesize_agg_refs(otext, key, alias_map, agg_subst,
                                             rel, "sagg")
                rel.order_by.append((otext, desc))

    # ---- LIMIT / OFFSET ----
    lim = select.args.get("limit")
    if lim is not None and lim.expression is not None:
        rel.limit = int(lim.expression.to_py())
        if rel.limit < 0:
            rel.limit = None  # "LIMIT -1" == no limit (MySQL dialect)
    off = select.args.get("offset")
    if off is not None and off.expression is not None:
        rel.offset = int(off.expression.to_py())

    return rel