"""Relational IR for the SQL→PRQL compat layer.

A Relation is a canonical relational-algebra pipeline:
  from(table) → [joins] → [filter(where)] → [group→aggregate] → [having]
  → [select(project)] → [sort] → [take(limit, offset)]

This is a *semantic* intermediate representation built from a SQL AST
(sqlglot), not a string/regular-expression transform. The IR is rendered
to PRQL by compat/ir_to_prql.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Join:
    table: str
    # PRQL-flavoured boolean condition over the joined table and the current
    # relation (e.g. "orders.customer_id == customers.customer_id").
    condition: str
    kind: str = "inner"  # only inner supported by the benchmark subset


@dataclass
class Relation:
    from_table: str
    joins: list[Join] = field(default_factory=list)
    where: list[str] = field(default_factory=list)        # PRQL filter exprs (AND-ed)
    group_by: list[str] = field(default_factory=list)     # group key columns
    having: list[str] = field(default_factory=list)       # post-aggregation filters (AND-ed)
    project: list[tuple[str, str | None, bool]] = field(default_factory=list)
    # project[i] = (prql_expr, alias_or_None, is_aggregate)
    distinct: bool = False
    order_by: list[tuple[str, bool]] = field(default_factory=list)  # (expr, desc)
    limit: int | None = None
    offset: int | None = None
    extra_agg: list[tuple[str, str]] = field(default_factory=list)
    # (ref, prql_agg_expr) aggregates referenced by HAVING / ORDER BY but absent
    # from the SELECT projection; ir_to_prql adds them to the aggregate{} block
    # and the projection stays as written (they never leak into the output).