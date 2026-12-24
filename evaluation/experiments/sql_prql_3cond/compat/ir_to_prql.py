"""Relational IR → PRQL text.

Pipeline shape emitted (matching SQL semantics stage by stage):
  from -> [join] -> [filter (where)] -> [group (aggregate) | aggregate |
  plain select] -> [filter (having)] -> [select (explicit projection)] ->
  [group (aggregate {})  -- SELECT DISTINCT] -> [sort] -> [take (limit)].

When an aggregate that is referenced only by HAVING/ORDER BY is not in the
SELECT projection (e.g. ``GROUP BY breed ORDER BY count(*) LIMIT 1``), it is
added to the aggregate{} block under a synthetic IR reference and the SELECT
projection is deferred until after sort/take, so it never leaks a column.
"""
from __future__ import annotations

import re

from compat.ir import Relation

_PLAIN_COL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


def render(rel: Relation) -> str:
    lines = [f"from {rel.from_table}"]
    for j in rel.joins:
        lines.append(f"join {j.table} ({j.condition})")
    for w in rel.where:
        lines.append(f"filter {w}")

    has_agg = any(isagg for _, _, isagg in rel.project)
    grouped = bool(rel.group_by)
    aggs = [(e, a) for e, a, isagg in rel.project if isagg]
    plain = [(e, a) for e, a, isagg in rel.project if not isagg and e != "*"]

    # References for projection aggregates: real alias, else synthetic naming
    # shared with sql_to_ir's agg_subst (``_agg_{project index}``).
    agg_ref: dict[int, str] = {}
    agg_pairs: list[tuple[str, str]] = []
    for i, (e, a, isagg) in enumerate(rel.project):
        if isagg:
            ref = a or f"_agg_{i}"
            agg_ref[i] = ref
            agg_pairs.append((ref, e))

    select_items: list[str] = []
    for i, (e, a, isagg) in enumerate(rel.project):
        if isagg:
            select_items.append(agg_ref[i])
        elif e == "*":
            select_items.append("*")
        elif a:
            select_items.append(f"{a} = {e}")
        elif _PLAIN_COL_RE.match(e):
            select_items.append(e)
        else:
            select_items.append(f"_e_{i} = {e}")  # anonymous derived column

    extra_refs = [r for r, _ in rel.extra_agg]
    sort_texts = [e for e, _ in rel.order_by]
    defer_select = grouped and any(r in extra_refs for r in sort_texts)

    if grouped:
        keys = ", ".join(rel.group_by)
        agg_all = agg_pairs + rel.extra_agg
        agg_items = ", ".join(f"{r} = {e}" for r, e in agg_all)
        lines.append(f"group {{{keys}}} (aggregate {{{agg_items}}})")
        for h in rel.having:
            lines.append(f"filter {h}")
        if not defer_select:
            lines.append(f"select {{{', '.join(select_items)}}}")
    elif has_agg:
        agg_items = ", ".join(f"{r} = {e}" for r, e in agg_pairs)
        lines.append(f"aggregate {{{agg_items}}}")
        for h in rel.having:
            lines.append(f"filter {h}")
    else:
        if select_items and any(s != "*" for s in select_items):
            lines.append(f"select {{{', '.join(select_items)}}}")
        cols = [a or e for e, a in plain]
        if rel.distinct and cols:
            lines.append(f"group {{{', '.join(cols)}}} (aggregate {{}})")

    if rel.order_by:
        refs = _resolve_sort_keys(rel)
        parts = [f"-{r}" if d else r
                 for r, d in zip(refs, [d for _, d in rel.order_by])]
        lines.append(f"sort {{{', '.join(parts)}}}")

    if rel.limit is not None:
        if rel.offset is not None:
            start = rel.offset + 1
            end = rel.offset + rel.limit
            lines.append(f"take {start}..{end}")
        else:
            lines.append(f"take {rel.limit}")
    elif rel.offset is not None:
        lines.append(f"take {rel.offset + 1}..")

    if grouped and defer_select:
        lines.append(f"select {{{', '.join(select_items)}}}")

    return "\n".join(lines)


def _resolve_sort_keys(rel: Relation) -> list[str]:
    """Map ORDER BY keys onto the SELECT output names.

    sort runs *after* the projection, so a key that matches an aliased select
    item (e.g. ``ORDER BY p.price * p.stock`` with ``SELECT ... AS value``)
    must target the alias, otherwise the pre-projection column no longer
    exists.  Pure columns, aggregate aliases and synthetic IR refs resolve
    as-is.
    """
    expr_to_ref: dict[str, str] = {}
    for i, (e, a, isagg) in enumerate(rel.project):
        if isagg:
            ref = a or f"_agg_{i}"
            if a:
                expr_to_ref[e] = ref
        elif a:
            expr_to_ref[e] = a
    out = []
    for e, _ in rel.order_by:
        out.append(expr_to_ref.get(e, e))
    return out