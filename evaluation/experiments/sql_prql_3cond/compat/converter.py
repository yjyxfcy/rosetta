"""SQL → PRQL → SQL pipeline — the deterministic compatibility layer.

The layer has no LLM anywhere: it parses the agent's SQL with sqlglot, normal-
izes it onto the Relational IR (compat/sql_to_ir.py), renders PRQL
(compat/ir_to_prql.py), and compiles the PRQL back to SQL with prqlc.  A task
whose SQL is outside the supported subset raises CompatError (or its inner
ConversionError) so it is *recorded* as unsupported rather than mistranslated.
"""
from __future__ import annotations

import prqlc

from compat.sql_to_ir import ConversionError, convert as sql_to_ir
from compat.ir_to_prql import render as ir_to_prql


class CompatError(Exception):
    """The input SQL cannot be converted by the compat layer."""


def convert_sql_to_prql(sql: str) -> str:
    """SQL text -> PRQL text (deterministic, no LLM)."""
    rel = sql_to_ir(sql)
    return ir_to_prql(rel)


def convert_sql_to_sql(sql: str) -> str:
    """SQL text -> equivalent SQL text via SQL -> PRQL -> sqlite-agnostic SQL."""
    prql = convert_sql_to_prql(sql)
    try:
        return prqlc.compile(prql)
    except Exception as e:
        raise CompatError(
            f"prqlc rejected the converted query ({sql!r}): {e}") from e


__all__ = ["convert_sql_to_prql", "convert_sql_to_sql",
           "ConversionError", "CompatError"]