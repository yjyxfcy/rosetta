"""PRQL — SQL compatibility adapter.

The user-facing artifact is PRQL and the agent-facing view is SQL.
Projection compiles PRQL to SQL with prqlc; delivery parses the edited SQL
with sqlglot, constructs PRQL, and validates a compiled SQL round trip.
The structural check is intentionally scoped: unsupported query shapes are
refused rather than returned as an unchecked PRQL artifact.

The scoped comparison tolerates exactly these differences between the original
SQL and the compiled round trip:

* a projection alias only one side spells out, because PRQL always names its
  columns while SQL may leave ``COUNT(*)`` unnamed;
* ORDER BY applied before rather than after a narrowing projection, which prqlc
  implements by wrapping the pipeline in an identity CTE;
* ``LIKE pattern`` versus the ``CONCAT`` shape prqlc emits for
  ``text.starts_with``/``ends_with``/``contains``, constant-folded on both sides;
* ``x NOT LIKE p``, which sqlglot parses as ``Like(negate=True)`` in one tree and
  ``NOT Like`` in the other.

Subqueries are supported by carrying the subquery SQL verbatim inside a PRQL
s-string, which prqlc copies into the compiled SQL unchanged. This covers a
scalar subquery in a comparison or in the SELECT list, ``IN``/``NOT IN
(SELECT ...)``, correlated subqueries (the correlated reference is resolved to
the real table name, never left as a view alias), ``EXISTS``/``NOT EXISTS``, and
a derived table, which prqlc requires to be written as a table s-string starting
with ``SELECT `` and wraps in an identity CTE. The comparison then also walks a
subquery's scope on its own, so the compiled tree must still contain exactly the
same subquery; a derived table and the identity CTE are both reduced to one
SELECT before comparing, and a shape that cannot be reduced exactly is refused.

Two different reasons a query is refused, said apart because they are apart:

* No faithful PRQL rendering exists. A derived table that only reduces exactly
  for a plain ungrouped SELECT (so a grouped/ordered/limited inner query, a star
  projection over it, or a UNION branch stays refused), and aggregate wrappers
  that could only be written by embedding a raw SQL s-string inside a larger
  PRQL expression.
* A rendering exists but this check cannot certify it. Query scopes whose
  derived-table reduction does not resolve every column, and CTE shapes outside
  the exact-tree path, stay refused rather than compared loosely.

A few shapes have no PRQL *operator* but do have exact SQL: ``COUNT(column)``
(counts non-NULL values, where PRQL's count counts rows), a bare ``SUM``
(PRQL's sum is ``COALESCE(SUM(x), 0)``, so an all-NULL group differs), and LIKE
patterns that are not plain prefix/suffix/contains (a `_` wildcard, mixed
positions). PRQL has no operator for any of them, so they are carried verbatim
in an s-string, which prqlc emits into the compiled SQL unchanged -- verified
against SQLite for a global aggregate, under WHERE, and under GROUP BY. That is
preferable to refusing a one-line homework query, and it stays honest: the SQL
that will run is printed in the artifact, and the round-trip check still has to
agree with it.

sqlglot parses common functions into dedicated nodes rather than
``exp.Anonymous``, so UPPER/TRIM/ABS/COALESCE never reached the function table
and were delivered as ``s"UPPER(name)"`` — valid, but SQL hidden inside the PRQL
artifact. They now map to native std calls (``text.upper``, ``math.abs``,
``a ?? b``) that compile back to the same SQL tree; a function with no exact
std spelling stays an s-string so the artifact still states plainly which SQL
will run. Inline SQL window expressions (for example, ``ROW_NUMBER() OVER``
and framed running aggregates) are likewise kept visible in s-strings rather
than being mistaken for PRQL's row-reducing aggregate stage.
"""

from __future__ import annotations

import re
from pathlib import Path
import prqlc
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.simplify import simplify

from ..interface import ToolAdapter, TranslationResult


def _sql_comment_texts(source: str) -> list[str]:
    """Collect SQLite comments without mistaking quoted text for comments."""
    comments: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(source):
        char = source[index]
        if quote is not None:
            if quote == "]":
                if char == "]":
                    if index + 1 < len(source) and source[index + 1] == "]":
                        index += 2
                        continue
                    quote = None
            elif char == quote:
                if index + 1 < len(source) and source[index + 1] == quote:
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if source.startswith("--", index):
            end = source.find("\n", index + 2)
            if end < 0:
                end = len(source)
            comments.append(source[index + 2:end].rstrip("\r"))
            index = end
            continue
        if source.startswith("/*", index):
            end = source.find("*/", index + 2)
            if end < 0:
                raise ValueError("Unterminated SQL block comment")
            body = source[index + 2:end]
            if body.startswith(("+", "!")):
                raise ValueError(
                    "SQL optimizer and conditional comments cannot be moved "
                    "without changing their execution behavior")
            comments.extend(body.splitlines() or [""])
            index = end + 2
            continue
        if char in ("'", '"', "`"):
            quote = char
        elif char == "[":
            quote = "]"
        index += 1
    return comments


def _prql_comment_texts(source: str) -> list[str]:
    """Collect PRQL line comments, ignoring hashes inside quoted strings."""
    comments: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(source):
        char = source[index]
        if quote is not None:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
            index += 1
            continue
        if char == "#":
            end = source.find("\n", index + 1)
            if end < 0:
                end = len(source)
            comments.append(source[index + 1:end].rstrip("\r"))
            index = end
            continue
        if char in ("'", '"'):
            quote = char
        index += 1
    return comments


def _prefix_comments(source: str, comments: list[str], marker: str) -> str:
    if not comments:
        return source
    prefix = "\n".join(f"{marker}{comment}" for comment in comments)
    return prefix + "\n" + source


# ---------------------------------------------------------------------------
# PRQL Adapter
# ---------------------------------------------------------------------------


class PRQLAdapter(ToolAdapter):
    """PRQL ↔ SQL adapter.

    PRQL compiles to SQL deterministically, so new_to_old (PRQL→SQL) is
    executable SQL. old_to_new (SQL→PRQL) uses sqlglot for parsing and
    rule-based translation, with conservative structural round-trip checks.
    """

    tool_name = "PRQL"
    old_tool_name = "SQL"
    old_extension = ".sql"
    new_extension = ".prql"

    # ------------------------------------------------------------------
    # new_to_old: PRQL → SQL (deterministic)
    # ------------------------------------------------------------------

    def new_to_old(self, content: str, filepath: str = "") -> TranslationResult:
        """Translate PRQL to SQL using prqlc.

        This is the "easy direction" — PRQL was designed to compile to SQL.
        """
        try:
            comments = _prql_comment_texts(content)
            # prqlc.compile can take either PRQL source or options
            sql = prqlc.compile(content)

            # Strip the PRQL compiler version comment
            sql = self._strip_prql_comment(sql)
            sql = _prefix_comments(sql, comments, "--")

            return TranslationResult.ok(
                sql.strip() + ";",
                method="prqlc", version=prqlc.__version__,
                warnings=(
                    ["PRQL comments were moved to the start of the SQL view."]
                    if comments else []
                ),
            )
        except Exception as e:
            error_msg = str(e)
            # Try to extract a useful error message from prqlc
            return TranslationResult.fail(
                [f"PRQL compilation failed: {error_msg}"],
                warnings=[error_msg],
            )

    # ------------------------------------------------------------------
    # old_to_new: SQL → PRQL (checked rule-based subset)
    # ------------------------------------------------------------------

    def old_to_new(self, content: str, filepath: str = "") -> TranslationResult:
        """Translate SQL to PRQL.

        Strategy:
        1. Parse SQL with sqlglot into AST
        2. Generate PRQL from the supported AST subset
        3. Compile generated PRQL back to SQL and compare supported AST shapes
        4. Refuse shapes outside the conservative equivalence rules
        """
        sql = content.strip().rstrip(";")

        # Try rule-based translation first
        result = self._sqlglot_to_prql(sql)
        if result.success:
            # Validate by round-tripping
            roundtrip = self._validate_roundtrip(result.content, sql)
            if roundtrip.success:
                result.metadata["method"] = "sqlglot"
                result.metadata["validated"] = True
                result.metadata["validation"] = roundtrip.metadata.get("validation", "scoped_sql_ast")
                result.warnings.extend(roundtrip.warnings)
                return result
            return TranslationResult.fail(roundtrip.errors, warnings=roundtrip.warnings)

        # Unsupported SQL must fail explicitly, without an unchecked LLM fallback.
        return result

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate_new(self, content: str) -> bool:
        """Validate PRQL: try compiling to SQL."""
        try:
            prqlc.compile(content)
            return True
        except Exception:
            return False

    def validate_old(self, content: str) -> bool:
        """Validate SQL: try parsing with sqlglot."""
        try:
            for statement in sqlglot.parse(content, dialect="sqlite"):
                pass  # Just checking parseability
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # SQL → PRQL: Rule-based translation via sqlglot AST
    # ------------------------------------------------------------------

    def _sqlglot_to_prql(self, sql: str) -> TranslationResult:
        """Convert SQL to PRQL using sqlglot AST walking."""
        self._alias_map = {}  # Reset alias map for each translation
        try:
            comments = _sql_comment_texts(sql)
            parsed = sqlglot.parse(sql, dialect="sqlite")
            if not parsed:
                return TranslationResult.fail(["sqlglot returned empty AST"])
            if len(parsed) != 1 or not isinstance(parsed[0], (exp.Select, exp.Union)):
                raise ValueError("Only a single SELECT or UNION is supported")
            results = []
            for statement in parsed:
                if statement is None:
                    continue
                prql = self._translate_statement(statement)
                results.append(prql)

            output = "\n\n".join(results)
            if isinstance(parsed[0], exp.Union) or next(parsed[0].find_all(exp.Union), None) is not None:
                # This adapter parses and checks SQLite SQL. Generic PRQL emits
                # `UNION DISTINCT`, which SQLite rejects; target SQLite explicitly.
                output = "prql target:sql.sqlite\n" + output
            output = _prefix_comments(output, comments, "#")
            warnings = []
            if comments:
                warnings.append(
                    "SQL comments were moved to the start of the PRQL view "
                    "and rendered as PRQL line comments.")
            if next(parsed[0].find_all(exp.Window), None) is not None:
                warnings.append(
                    "SQL window expressions are retained in visible PRQL "
                    "s-strings; edit those expressions using SQL syntax.")
            return TranslationResult.ok(
                output,
                warnings=warnings,
            )
        except Exception as e:
            return TranslationResult.fail([f"sqlglot translation failed: {e}"])

    def _translate_statement(self, stmt: exp.Expression) -> str:
        """Translate a single SQL statement to PRQL."""
        # Handle CTE (WITH clause) — sqlglot key is 'with_' not 'with'
        ctes = stmt.args.get("with_") or stmt.args.get("with")
        cte_parts: list[str] = []
        if ctes:
            for cte in ctes.expressions if hasattr(ctes, 'expressions') else []:
                alias = cte.alias
                inner = self._translate_statement(cte.this)
                cte_parts.append(f"let {alias} = (\n{self._indent(inner)}\n)")
                self._alias_map[alias] = alias  # CTE name is its own table

        if isinstance(stmt, exp.Union):
            if not isinstance(stmt.this, (exp.Select, exp.Union)) or not isinstance(stmt.expression, exp.Select):
                raise ValueError("UNION requires SELECT branches")
            left = self._translate_statement(stmt.this)
            right = self._translate_select(stmt.expression)
            main = left + "\nappend (\n" + self._indent(right) + "\n)"
            if stmt.args.get("distinct"):
                first = stmt.this
                while isinstance(first, exp.Union):
                    first = first.this
                cols = first.expressions
                if not cols or not all(isinstance(c, exp.Column) for c in cols):
                    raise ValueError("UNION DISTINCT requires simple columns")
                names = [c.name for c in cols]
                if len(names) != len(set(names)):
                    raise ValueError("UNION DISTINCT requires unambiguous column names")
                keys = names[0] if len(names) == 1 else "{" + ", ".join(names) + "}"
                main += f"\ngroup {keys} (take 1)"
            if stmt.args.get("order"):
                main += "\n" + self._translate_order_by(stmt.args["order"])
            if stmt.args.get("limit"):
                limit = stmt.args["limit"].expression
                offset = stmt.args.get("offset")
                if offset:
                    off_expr = offset.expression
                    if (not isinstance(limit, exp.Literal) or not isinstance(off_expr, exp.Literal)
                            or not limit.is_int or not off_expr.is_int
                            or int(limit.this) <= 0 or int(off_expr.this) < 0):
                        raise ValueError("UNION OFFSET requires positive integer LIMIT and nonnegative integer OFFSET")
                    start = int(off_expr.this) + 1
                    main += f"\ntake {start}..{int(off_expr.this) + int(limit.this)}"
                else:
                    main += "\ntake " + self._translate_expression(limit)
        elif isinstance(stmt, exp.Select):
            main = self._translate_select(stmt)
        elif isinstance(stmt, exp.Create):
            main = f"# (SQL DDL: {stmt.sql(dialect='sqlite')})"
        else:
            main = f'# (untranslated SQL)\ns"{{{stmt.sql(dialect="sqlite")}}}"'

        if cte_parts:
            return "\n".join(cte_parts) + "\n\n" + main
        return main

    def _translate_select(self, sel: exp.Select) -> str:
        """Translate a SELECT statement to PRQL pipeline."""
        parts: list[str] = []
        defined: set[str] = set()  # column names already supplied by a prior stage
        aggregate_aliases: dict[str, str] = {}  # aggregate expression SQL -> column name

        # --- FROM clause (sqlglot key is 'from_', not 'from') ---
        from_expr = sel.args.get("from_")
        if from_expr:
            from_str = self._translate_from(from_expr)
            if from_str:
                parts.append(from_str)

        # --- JOINs ---
        joins = sel.args.get("joins")
        if joins:
            for join in joins:
                parts.append(self._translate_join(join))

        # --- WHERE clause ---
        where = sel.args.get("where")
        if where:
            cond = where.this if hasattr(where, "this") else where
            parts.append(f"filter {self._translate_expression(cond)}")

        columns = sel.args.get("expressions") or []
        group = sel.args.get("group")

        # --- GROUP BY, or a bare aggregate stage ---
        if group:
            group_to_translate = group
            pre_group_projection = self._computed_group_projection(group, sel)
            if pre_group_projection is not None:
                projection, group_alias = pre_group_projection
                parts.append(projection)
                # PRQL narrows the frame at `select`. Name a computed grouping
                # key before `group`, so the aggregate stage can retain it
                # without re-evaluating the source expression after grouping.
                group_to_translate = group.copy()
                group_to_translate.set("expressions", [exp.column(group_alias)])
            gb_part, gb_defined, gb_aliases = self._translate_group_by(
                group_to_translate, sel)
            parts.append(gb_part)
            defined.update(gb_defined)
            aggregate_aliases.update(gb_aliases)
        else:
            agg_part, agg_defined, agg_aliases = self._translate_aggregate_stage(columns)
            if agg_part:
                parts.append(agg_part)
                defined.update(agg_defined)
                aggregate_aliases.update(agg_aliases)

        # --- HAVING ---
        having = sel.args.get("having")
        if having:
            cond = having.this if hasattr(having, "this") else having
            # Only aggregates of THIS scope are replaced by their selected
            # alias: an aggregate inside a HAVING subquery belongs to that
            # subquery (replacing it would rewrite the carried SQL).
            cond = self._replace_in_scope(
                cond,
                lambda node: exp.column(aggregate_aliases[node.sql(dialect="sqlite")])
                if node.sql(dialect="sqlite") in aggregate_aliases else node,
            )
            if self._scope_has_aggregate(cond):
                raise ValueError("HAVING aggregates must match a selected aggregate alias")
            parts.append(f"filter {self._translate_expression(cond)}")

        # PRQL `select` narrows the frame later stages see, but SQL permits
        # ordering by source columns omitted from the output. Preserve those
        # sort columns in an intermediate projection, sort, then restore the
        # requested output projection. Sorting the entire query before `select`
        # is incorrect when an ORDER BY key is also a computed output alias:
        # that alias does not exist yet at the earlier stage.
        out_names, synthetic = (None, {}) if self._is_star_select(columns) else (
            self._projection_names(columns))
        order = sel.args.get("order")
        if order is not None and aggregate_aliases:
            # ORDER BY COUNT(*) after a grouped projection must sort by the
            # aggregate stage's column, not by a second aggregate expression.
            order = self._replace_in_scope(
                order.copy(),
                lambda node: exp.column(aggregate_aliases[node.sql(dialect="sqlite")])
                if node.sql(dialect="sqlite") in aggregate_aliases else node)
        deferred_order = self._translate_order_by(order) if order else None
        sort_source_columns: list[exp.Column] = []
        if (deferred_order and not group and not defined and out_names is not None
                and not sel.args.get("distinct")):
            sort_source_columns = self._order_source_columns(
                order, out_names)

        # DISTINCT has different projection semantics: keep its established
        # pre-projection ordering path rather than allowing hidden sort columns
        # to participate in deduplication.
        if (deferred_order and not group and not defined and out_names is not None
                and sel.args.get("distinct")
                and self._order_source_columns(order, out_names)):
            parts.append(deferred_order)
            deferred_order = None

        # Establish selected names before sorting; SQL permits ORDER BY aliases.
        if columns and not self._is_star_select(columns):
            projection_columns = list(columns)
            if sort_source_columns:
                projection_columns.extend(sort_source_columns)
            sel_part = self._translate_select_columns(
                projection_columns, sel, defined, aggregate_aliases, synthetic)
            if sel_part:
                parts.append(sel_part)

        if sort_source_columns:
            parts.append(deferred_order)
            # The intermediate projection carries source columns solely to
            # support ORDER BY. Remove them before DISTINCT/LIMIT and delivery.
            if len(out_names) == 1:
                parts.append(f"select {out_names[0]}")
            else:
                parts.append("select {" + ", ".join(out_names) + "}")
            deferred_order = None

        if sel.args.get("distinct"):
            # Distinct applies after projection and before ordering/limit. PRQL
            # compiles this grouping idiom to SELECT DISTINCT. More complex
            # forms remain guarded by the normal round-trip validator rather
            # than dropping DISTINCT.
            if group or not columns or out_names is None:
                raise ValueError("DISTINCT requires nameable projection columns")
            if len(out_names) != len(set(out_names)):
                raise ValueError("DISTINCT requires unambiguous column names")
            keys = out_names[0] if len(out_names) == 1 else "{" + ", ".join(out_names) + "}"
            parts.append(f"group {keys} (take 1)")

        # --- ORDER BY ---
        if deferred_order:
            parts.append(deferred_order)

        # --- LIMIT ---
        limit = sel.args.get("limit")
        if limit:
            if isinstance(limit, exp.Limit):
                limit_val = self._translate_expression(limit.expression)
            else:
                limit_val = self._translate_expression(limit)
            parts.append(f"take {limit_val}")

        if not parts:
            return f'# (empty SELECT)\ns"{{{sel.sql(dialect="sqlite")}}}"'

        return "\n".join(parts)

    def _computed_group_projection(
        self, group: exp.Expression, sel: exp.Select
    ) -> tuple[str, str] | None:
        """Pre-project one aliased computed GROUP BY key for PRQL.

        PRQL's `group <expression>` followed by a projection of that same
        expression may compile through an identity CTE that no longer has the
        source columns. For a single-table query, project the computed key and
        aggregate inputs first, then group by its alias. Keep the scope narrow:
        joins, multiple computed keys, and unaliased keys still use the normal
        path and must pass the round-trip validator.
        """
        if (not isinstance(group, exp.Group) or len(group.expressions) != 1
                or sel.args.get("joins")):
            return None
        key = group.expressions[0]
        if isinstance(key, exp.Column):
            return None

        alias = next((column.alias for column in (sel.args.get("expressions") or [])
                      if isinstance(column, exp.Alias)
                      and column.this.sql(dialect="sqlite") == key.sql(dialect="sqlite")),
                     None)
        if not alias:
            return None

        projected: list[str] = [f"{alias} = {self._translate_expression(key)}"]
        seen = {alias.casefold()}
        # Aggregates execute after this projection, so retain their source
        # columns. This also supports common date-bucket + SUM/AVG queries.
        expressions = list(sel.args.get("expressions") or [])
        having = sel.args.get("having")
        if having is not None:
            expressions.append(having)
        for expression in expressions:
            for aggregate in expression.find_all(exp.AggFunc):
                for column in aggregate.find_all(exp.Column):
                    name = self._translate_expression(column)
                    if name.casefold() not in seen:
                        projected.append(name)
                        seen.add(name.casefold())
        return "select {" + ", ".join(projected) + "}", alias

    def __init__(self):
        """Initialize with empty alias mapping."""
        super().__init__()
        self._alias_map: dict[str, str] = {}  # alias → real_table_name
        # Nesting depth inside an aggregate expression: PRQL needs an aggregate
        # function parenthesised as soon as it is an operand, not a whole stage.
        self._aggregate_span = 0

    def _translate_from(self, from_expr: exp.Expression) -> str:
        """Translate FROM clause. sqlglot wraps tables in exp.From."""
        if isinstance(from_expr, exp.From):
            inner = from_expr.this
            return self._translate_from(inner)

        if isinstance(from_expr, exp.Table):
            name = from_expr.name  # real table name
            alias = from_expr.alias_or_name  # alias if specified, else same as name
            # Always use the real table name (not alias) for PRQL readability
            self._alias_map[alias] = name
            return f"from {name}"

        if isinstance(from_expr, exp.Subquery):
            # PRQL has no derived-table expression, but prqlc accepts a table
            # s-string that starts with `SELECT ` and wraps it in an identity
            # CTE: `from s"SELECT ..."` compiles to
            # `WITH table_0 AS (SELECT ...) SELECT ... FROM table_0`.
            inner = from_expr.this
            if not isinstance(inner, exp.Select) or inner.args.get("with_"):
                raise ValueError(
                    "A derived table must contain one plain SELECT to be carried "
                    "in a PRQL s-string")
            copied = inner.copy()
            self._resolve_verbatim_aliases(copied)
            sql = copied.sql(dialect="sqlite")
            if not sql.startswith("SELECT "):
                raise ValueError(
                    "prqlc requires a table s-string to start with `SELECT `")
            alias = from_expr.alias
            if alias:
                # The delivered pipeline has no table name for the derived
                # table, so outer references to the view's alias are unqualified.
                self._alias_map[alias] = None
            return f'from {self._s_string(sql, "derived table")}'

        return f"from {from_expr.sql(dialect='sqlite')}"

    def _translate_join(self, join: exp.Join) -> str:
        """Translate JOIN clause."""
        # sqlglot records LEFT/RIGHT/FULL in `side`, not `kind` (which is
        # commonly empty or OUTER). Reading only `kind` silently turns an
        # outer join into an inner join before the round-trip guard catches it.
        join_kind = join.args.get("side") or join.args.get("kind") or "inner"
        if isinstance(join_kind, str):
            join_type = join_kind.lower()
        else:
            join_type = "inner"

        join_table = join.this
        if isinstance(join_table, exp.Table):
            name = join_table.name  # real table name
            alias = join_table.alias_or_name
            self._alias_map[alias] = name
            table_ref = name
            # For cross joins, skip if kind is cross
            if join_type == "cross":
                table_ref = name
        else:
            table_ref = f"({join_table.sql(dialect='sqlite')})"

        # Map join type to PRQL side:
        # PRQL uses: join side:left table (cond), no cross needed
        prql_side = {"inner": "inner", "left": "left", "right": "right", "full": "full"}
        if join_type == "cross":
            # PRQL cross join: just join without side:
            on_cond = join.args.get("on")
            if on_cond:
                return f"join {table_ref} ({self._translate_join_on(on_cond)})"
            return f"join {table_ref} (true)"

        side = prql_side.get(join_type, "inner")
        on_cond = join.args.get("on")
        if on_cond:
            cond_str = self._translate_join_on(on_cond)
            return f"join side:{side} {table_ref} ({cond_str})"
        else:
            return f"join side:{side} {table_ref} (true)"

    def _translate_join_on(self, expr: exp.Expression) -> str:
        """Translate JOIN ON condition to PRQL join criteria."""
        if isinstance(expr, exp.EQ):
            left = self._translate_expression(expr.left)
            right = self._translate_expression(expr.right)
            # If both reference the same column name (==id pattern)
            if left == right:
                return f"=={left.split('.')[-1]}"
            return f"{left} == {right}"
        if isinstance(expr, exp.And):
            left = self._translate_join_on(expr.left)
            right = self._translate_join_on(expr.right)
            return f"{left} && {right}"
        return self._translate_expression(expr)

    def _translate_group_by(
        self, group: exp.Expression, sel: exp.Select | None
    ) -> tuple[str, set[str], dict[str, str]]:
        """Translate GROUP BY + aggregates to PRQL group.

        Returns:
            (prql_string, set_of_defined_names, aggregate_expression_aliases)
        """
        if not isinstance(group, exp.Group):
            return f"# GROUP BY: {group.sql(dialect='sqlite')}", set(), {}

        keys = group.expressions
        agg_part, agg_defined, agg_aliases = self._translate_aggregate_stage(
            sel.args.get("expressions") if sel else [], allow_mixed=True)

        defined = set(agg_defined)
        # Track group key columns as defined
        for k in keys:
            defined.add(k.alias_or_name if hasattr(k, "alias_or_name")
                        else self._translate_expression(k))

        key_strs = [self._translate_expression(k) for k in keys]
        if len(key_strs) == 1:
            key_part = key_strs[0]
        else:
            key_part = "{" + ", ".join(key_strs) + "}"

        if agg_part:
            return f"group {key_part} (\n  {agg_part}\n)", defined, agg_aliases
        # Group without aggregates: just group by keys
        return f"group {key_part} (take 1)", defined, agg_aliases

    def _translate_aggregate_stage(
        self, columns: list[exp.Expression], *, allow_mixed: bool = False
    ) -> tuple[str | None, set[str], dict[str, str]]:
        """Build the PRQL ``aggregate`` stage for a projection's aggregates.

        PRQL has no way to select a bare aggregate: aggregates live in an
        ``aggregate`` stage and every one of them becomes a named column. SQL
        only requires that name for grouped queries, so unnamed aggregates get
        a deterministic synthetic name here.

        Returns:
            (stage_string_or_None, set_of_names_added, aggregate_expression_aliases)
        """
        aggregate_columns = []
        for column in columns:
            # A whole aggregate, or an expression over aggregates such as
            # MAX(x) - MIN(x): both belong in the aggregate stage.
            if (self._is_aggregate(column)
                    or self._scope_has_aggregate(column)):
                aggregate_columns.append(column)
        if not aggregate_columns:
            return None, set(), {}
        if not allow_mixed and len(aggregate_columns) != len(columns):
            raise ValueError("Aggregates cannot be selected together with plain columns without GROUP BY")

        used = {c.alias for c in columns if isinstance(c, exp.Alias)}
        names: set[str] = set()
        aliases: dict[str, str] = {}
        parts: list[str] = []
        for column in aggregate_columns:
            expr = column.this if isinstance(column, exp.Alias) else column
            if isinstance(column, exp.Alias):
                alias = column.alias
            else:
                alias = self._synthetic_alias(expr, used)
            used.add(alias)
            names.add(alias)
            aliases[expr.sql(dialect="sqlite")] = alias
            if self._is_aggregate(expr):
                parts.append(self._translate_aggregate(expr, alias))
            else:
                # Wrappers such as SUM(x) + 1, COALESCE(SUM(x), 7), and
                # SUM(x) FILTER (WHERE ...) can differ subtly from PRQL's
                # native aggregate semantics (notably for NULL groups). Keep
                # the whole SQL expression visible in one s-string. Delivery
                # remains gated by the compiled-SQL structural round-trip
                # check, so unsupported syntax or a changed expression fails
                # closed instead of being approximated.
                sql = self._verbatim_expression_sql(expr)
                parts.append(
                    f"{alias} = {self._s_string(sql, 'SQL aggregate expression')}"
                )
        return "aggregate {" + ", ".join(parts) + "}", names, aliases

    def _translate_aggregate_expression(self, expr: exp.Expression) -> str:
        """Translate an expression built from aggregates, e.g. MAX(x) - MIN(x)."""
        self._aggregate_span += 1
        try:
            return self._translate_expression(expr)
        finally:
            self._aggregate_span -= 1

    def _parenthesize_aggregate(self, text: str) -> str:
        """Parenthesise an aggregate that is an operand of a bigger expression."""
        return f"({text})" if self._aggregate_span else text

    @staticmethod
    def _synthetic_alias(expr: exp.Expression, used: set[str]) -> str:
        """Name an aggregate the SQL did not alias.

        PRQL treats bare function names such as ``count`` as std functions, so
        the generated names carry a leading underscore.
        """
        if isinstance(expr, exp.Count):
            argument = expr.args.get("this")
            base = "_count_distinct" if isinstance(argument, exp.Distinct) else "_count"
        elif isinstance(expr, exp.Sum):
            base = "_sum"
        elif isinstance(expr, exp.Avg):
            base = "_average"
        elif isinstance(expr, exp.Max):
            base = "_max"
        elif isinstance(expr, exp.Min):
            base = "_min"
        else:
            base = "_aggregate"
        alias = base
        suffix = 2
        while alias in used:
            alias = f"{base}{suffix}"
            suffix += 1
        return alias

    def _is_aggregate(self, expr: exp.Expression) -> bool:
        """Check if an expression is an aggregate function."""
        if isinstance(expr, (exp.Count, exp.Sum, exp.Avg, exp.Max, exp.Min)):
            return True
        if isinstance(expr, exp.Alias):
            return self._is_aggregate(expr.this)
        if isinstance(expr, exp.Coalesce):
            return (
                isinstance(expr.this, exp.Sum)
                and len(expr.expressions) == 1
                and isinstance(expr.expressions[0], exp.Literal)
                and not expr.expressions[0].is_string
                and expr.expressions[0].this == "0"
            )
        return False

    def _translate_aggregate(self, expr: exp.Expression, alias: str) -> str:
        """Translate an aggregate function to PRQL syntax."""
        if isinstance(expr, exp.Alias):
            expr = expr.this
        coalesced = False
        if isinstance(expr, exp.Coalesce) and self._is_aggregate(expr):
            # PRQL sum compiles to COALESCE(SUM(column), 0), including all-null groups.
            expr = expr.this
            coalesced = True

        func_name = ""
        if isinstance(expr, exp.Count):
            func_name = "count"
            arg = expr.args.get("this")
            if isinstance(arg, exp.Distinct):
                if len(arg.expressions) != 1:
                    raise ValueError("COUNT DISTINCT requires exactly one expression")
                func_name = "count_distinct"
                arg = arg.expressions[0]
        elif isinstance(expr, exp.Sum):
            func_name = "sum"
            arg = expr.args.get("this")
        elif isinstance(expr, exp.Avg):
            func_name = "average"
            arg = expr.args.get("this")
        elif isinstance(expr, exp.Max):
            func_name = "max"
            arg = expr.args.get("this")
        elif isinstance(expr, exp.Min):
            func_name = "min"
            arg = expr.args.get("this")
        else:
            return f"# aggregate: {expr.sql(dialect='sqlite')}"

        if arg is None or isinstance(arg, exp.Star):
            arg_str = "this"
        else:
            arg_str = self._translate_expression(arg)

        # Two aggregates have no native PRQL spelling that means what SQL says:
        # COUNT(column) counts only non-NULL values while PRQL's count counts
        # rows, and PRQL's sum is COALESCE(SUM(x), 0) where SQL SUM of an
        # all-NULL group is NULL. Rather than refuse them, emit the SQL
        # verbatim inside an s-string -- the same fallback this adapter uses
        # for functions -- because prqlc compiles `s"COUNT(x)"` back to exactly
        # `COUNT(x)`, in a global aggregate, under WHERE and under GROUP BY
        # (each was checked against SQLite before this path was added). The
        # artifact stays honest: the SQL that will run is printed in it.
        verbatim = self._verbatim_aggregate(expr, func_name, arg_str, coalesced)
        if verbatim is not None:
            return f"{alias} = {verbatim}"

        return f"{alias} = {func_name} {arg_str}"

    @staticmethod
    def _verbatim_aggregate(expr: exp.Expression, func_name: str, arg_str: str,
                            coalesced: bool) -> str | None:
        """An s-string carrying COUNT(column) or a bare SUM, when it is exact.

        Returning None means the native PRQL spelling is faithful and should be
        used instead. Only a plain column argument is taken over: anything more
        complex (a nested aggregate, an expression) is left to the native path
        so the round-trip check can refuse it outright.

        The text is rebuilt from ``arg_str`` rather than from ``expr.sql()``:
        the view may address the column through a table alias (`COUNT(s.name)`
        over `FROM students AS s`), and the delivered pipeline is `from
        students` with no `s` in scope, so the alias has to be resolved the way
        every other column reference in this adapter resolves it.
        """
        argument = expr.args.get("this")
        if not isinstance(argument, exp.Column):
            return None
        if func_name == "count":
            pass
        elif func_name == "sum" and not coalesced:
            pass
        else:
            return None
        sql = f"{func_name.upper()}({arg_str})"
        if '"' in sql or "\\" in sql:
            return None
        return f's"{sql}"'

    def _translate_order_by(self, order: exp.Expression) -> str:
        """Translate ORDER BY to PRQL sort."""
        if isinstance(order, exp.Order):
            items = []
            for expr in order.expressions:
                if isinstance(expr, exp.Ordered):
                    col = self._translate_expression(expr.this)
                    desc = expr.args.get("desc", False)
                    nulls_first = expr.args.get("nulls_first")
                    # SQLite's defaults (also used by this adapter's parser)
                    # are NULLS FIRST for ASC and NULLS LAST for DESC. PRQL
                    # has no null-placement modifier, so add a boolean key only
                    # when the SQL requests the opposite ordering.
                    default_nulls_first = not bool(desc)
                    if (nulls_first is not None
                            and bool(nulls_first) != default_nulls_first):
                        null_key = (f"({col} != null)" if nulls_first
                                    else f"({col} == null)")
                        items.append(null_key)
                    if desc:
                        # Parenthesize compound keys so the descending sign
                        # applies to the entire expression. Without this,
                        # `credits * 2 DESC` becomes `-credits * 2`, which
                        # prqlc treats as an ascending sort on a different
                        # expression (and then correctly fails round-trip
                        # validation).
                        key = (col if isinstance(expr.this, exp.Column)
                               else f"({col})")
                        items.append(f"-{key}")
                    else:
                        items.append(col)           # PRQL: sort col (no + prefix!)
            if len(items) == 1:
                # For single descending sort, use tuple syntax
                item = items[0]
                if item.startswith("-"):
                    return f"sort {{{item}}}"
                return f"sort {item}"
            # Multiple sort keys
            formatted = []
            for item in items:
                if item.startswith("("):
                    formatted.append(item)  # explicit NULLS FIRST/LAST key
                elif item.startswith("-"):
                    formatted.append(item)  # Keep the - prefix
                else:
                    formatted.append(f"+{item}")
            return f"sort {{{', '.join(formatted)}}}"
        return f"# ORDER BY: {order.sql(dialect='sqlite')}"

    def _translate_select_columns(
        self, columns: list[exp.Expression], sel: exp.Select, defined: set[str] | None = None,
        aggregate_aliases: dict[str, str] | None = None,
        synthetic: dict[str, str] | None = None,
    ) -> str:
        """Translate SELECT column list to PRQL select.

        Args:
            columns: The SELECT expressions from the AST.
            sel: The full Select statement (for context).
            defined: Set of column names already supplied by a prior stage
                     (e.g. a GROUP BY aggregate). These are emitted by name.
            aggregate_aliases: Aggregate expression SQL -> column name, so an
                     aggregate already materialised by an earlier stage is
                     selected by its name instead of being re-expressed.
            synthetic: Expression SQL -> generated name, for projections SQL
                     leaves unnamed but PRQL must name.
        """
        defined = defined or set()
        aggregate_aliases = aggregate_aliases or {}
        synthetic = synthetic or {}
        col_strs = []
        for c in columns:
            key = c.sql(dialect="sqlite")
            if isinstance(c, exp.Alias):
                alias = c.alias
                if alias in defined:
                    # Column was already defined by a prior clause
                    col_strs.append(alias)
                    continue
                expr_str = self._translate_expression(c.this)
                if expr_str != alias:
                    col_strs.append(f"{alias} = {expr_str}")
                else:
                    col_strs.append(expr_str)
            elif isinstance(c, exp.Star):
                continue  # Don't need explicit select * in PRQL
            elif key in aggregate_aliases and aggregate_aliases[key] in defined:
                col_strs.append(aggregate_aliases[key])
            elif key in synthetic:
                expr_str = self._translate_expression(c)
                # No wrapping parentheses: the aliased branch below emits
                # `alias = expr` bare, and an unnamed expression gets the same
                # shape when the view is re-delivered after a projection. Wrapping
                # here made `SELECT x + 1` drift text on every round trip
                # (`_expr_0 = (x + 1)` -> `_expr_0 = x + 1`), which is exactly the
                # edit cycle this adapter promises not to produce.
                col_strs.append(f"{synthetic[key]} = {expr_str}")
            else:
                expr_str = self._translate_expression(c)
                col_strs.append(expr_str)

        if not col_strs:
            return ""

        if len(col_strs) == 1:
            return f"select {col_strs[0]}"
        return "select {" + ", ".join(col_strs) + "}"

    def _projection_names(
        self, columns: list[exp.Expression]
    ) -> tuple[list[str] | None, dict[str, str]]:
        """Return the names the projection exposes, plus generated names.

        ``None`` means at least one column has no name PRQL could select by (an
        aggregate, a star, or an aggregate wrapper). Expression columns SQL
        leaves unnamed are named here, because PRQL selects are name based.
        """
        names: list[str] = []
        synthetic: dict[str, str] = {}
        for index, column in enumerate(columns):
            if isinstance(column, exp.Alias):
                names.append(column.alias)
            elif isinstance(column, exp.Column):
                names.append(column.name)
            elif isinstance(column, exp.Star) or self._is_aggregate(column):
                return None, synthetic
            elif self._scope_has_aggregate(column):
                return None, synthetic
            else:
                alias = f"_expr_{index}"
                synthetic[column.sql(dialect="sqlite")] = alias
                names.append(alias)
        return names, synthetic

    @staticmethod
    def _order_source_columns(
        order: exp.Expression, out_names: list[str]
    ) -> list[exp.Column]:
        """Return unique source columns needed after a narrowing projection."""
        if order is None or not isinstance(order, exp.Order):
            return []
        available = {name.casefold() for name in out_names}
        missing: list[exp.Column] = []
        seen: set[str] = set()
        for item in order.expressions:
            target = item.this if isinstance(item, exp.Ordered) else item
            for column in target.find_all(exp.Column):
                key = column.name.casefold()
                if key not in available and key not in seen:
                    missing.append(column.copy())
                    seen.add(key)
        return missing

    @staticmethod
    def _is_star_select(columns: list[exp.Expression]) -> bool:
        """Check if this is a SELECT * or SELECT table.*"""
        if len(columns) == 1 and isinstance(columns[0], exp.Star):
            return True
        return False

    # ------------------------------------------------------------------
    # Expression translation
    # ------------------------------------------------------------------

    def _translate_expression(self, expr: exp.Expression) -> str:
        """Translate a SQL expression to PRQL syntax."""
        if expr is None:
            return "null"

        # --- Unwrap wrappers first ---
        # Many sqlglot types (Where, Having, From, Limit, etc.) are wrappers
        # whose real content is in .this or .expression.
        if isinstance(expr, (exp.Where, exp.Having, exp.From)):
            return self._translate_expression(expr.this)

        if isinstance(expr, exp.Limit):
            return self._translate_expression(expr.expression)

        if isinstance(expr, exp.Order):
            return self._translate_order_by(expr)

        # --- Leaf types ---

        if isinstance(expr, exp.Literal):
            return self._translate_literal(expr)

        if isinstance(expr, exp.Column):
            col = expr.name
            table = expr.table
            if table:
                # Replace SQL alias with real table name. A derived table has no
                # name in the delivered PRQL pipeline, so its alias is dropped
                # instead of leaking a qualifier that does not resolve.
                real_table = self._alias_map.get(table, table)
                if real_table is None:
                    return col
                return f"{real_table}.{col}"
            return col

        if isinstance(expr, exp.Star):
            return "*"

        # --- Compound types ---

        if isinstance(expr, exp.Alias):
            inner = self._translate_expression(expr.this)
            # If inner is a complex expression, wrap in parens for alias
            return f"{expr.alias} = {inner}"

        # Boolean
        if isinstance(expr, exp.And):
            return f"({self._translate_expression(expr.left)} && {self._translate_expression(expr.right)})"
        if isinstance(expr, exp.Or):
            return f"({self._translate_expression(expr.left)} || {self._translate_expression(expr.right)})"
        if isinstance(expr, exp.Not):
            # `x IS NOT NULL` is NOT(IS(x, NULL)); emit the inequality so it
            # compiles back to IS NOT NULL instead of negating x.
            if isinstance(expr.this, exp.Is) and isinstance(expr.this.expression, exp.Null):
                return f"{self._translate_expression(expr.this.this)} != null"
            # A negated subquery predicate stays one verbatim s-string: PRQL's
            # `!s"..."` would add the NOT, but `x NOT IN (...)` and
            # `NOT EXISTS (...)` have exact SQL spellings and comparing the
            # compiled tree to the original is strictest when the text is.
            if isinstance(expr.this, exp.In) and isinstance(
                    expr.this.args.get("query"), exp.Subquery):
                return self._verbatim_in_subquery(expr.this, negate=True)
            if isinstance(expr.this, exp.Exists):
                inner = self._verbatim_expression_sql(expr.this)
                return self._s_string(f"NOT {inner}", "NOT EXISTS predicate")
            return f"!({self._translate_expression(expr.this)})"

        # Comparisons
        if isinstance(expr, exp.EQ):
            return f"{self._translate_expression(expr.left)} == {self._translate_expression(expr.right)}"
        if isinstance(expr, exp.NEQ):
            return f"{self._translate_expression(expr.left)} != {self._translate_expression(expr.right)}"
        if isinstance(expr, exp.GT):
            return f"{self._translate_expression(expr.left)} > {self._translate_expression(expr.right)}"
        if isinstance(expr, exp.GTE):
            return f"{self._translate_expression(expr.left)} >= {self._translate_expression(expr.right)}"
        if isinstance(expr, exp.LT):
            return f"{self._translate_expression(expr.left)} < {self._translate_expression(expr.right)}"
        if isinstance(expr, exp.LTE):
            return f"{self._translate_expression(expr.left)} <= {self._translate_expression(expr.right)}"

        # Arithmetic
        if isinstance(expr, exp.Add):
            return f"{self._translate_expression(expr.left)} + {self._translate_expression(expr.right)}"
        if isinstance(expr, exp.Sub):
            return f"{self._translate_expression(expr.left)} - {self._translate_expression(expr.right)}"
        if isinstance(expr, exp.Mul):
            return f"{self._translate_expression(expr.left)} * {self._translate_expression(expr.right)}"
        if isinstance(expr, exp.Div):
            # PRQL uses `/` for float division and `//` for integer
            return f"{self._translate_expression(expr.left)} / {self._translate_expression(expr.right)}"

        # IN
        if isinstance(expr, exp.In):
            query_expr = expr.args.get("query")
            if isinstance(query_expr, exp.Subquery):
                return self._verbatim_in_subquery(
                    expr, negate=bool(expr.args.get("negate")))
            col = self._translate_expression(expr.this)
            if query_expr:
                values = self._translate_expression(query_expr)
            else:
                values = ", ".join(
                    self._translate_expression(e) for e in (expr.expressions or [])
                )
            # PRQL needs the parentheses: `filter (col | in [...])`. Without
            # them the `|` applies to the whole filter stage.
            return f"({col} | in [{values}])"

        # BETWEEN
        if isinstance(expr, exp.Between):
            col = self._translate_expression(expr.this)
            lo = self._translate_expression(expr.args.get("low"))
            hi = self._translate_expression(expr.args.get("high"))
            return f"({col} | in {lo}..{hi})"

        # IS NULL / IS NOT NULL
        if isinstance(expr, exp.Is):
            inner = self._translate_expression(expr.this)
            if isinstance(expr.expression, exp.Null):
                return f"{inner} == null"
            elif isinstance(expr.expression, exp.Not):
                return f"{inner} != null"
            else:
                return f"{inner} == {self._translate_expression(expr.expression)}"

        # LIKE
        if isinstance(expr, exp.Like):
            return self._translate_like(expr)

        # DISTINCT
        if isinstance(expr, exp.Distinct):
            inner = self._translate_expression(expr.this)
            return f"distinct {inner}"

        # Window expressions preserve row cardinality, unlike PRQL's reducing
        # ``aggregate`` stage. Keep the full SQL expression visible inside a
        # PRQL s-string; the round-trip validator certifies its AST.
        if isinstance(expr, exp.Window):
            sql = self._verbatim_expression_sql(expr)
            return self._s_string(sql, "SQL window expression")

        # Aggregates
        if isinstance(expr, exp.Count):
            arg = expr.args.get("this")
            is_distinct = expr.args.get("distinct", False) or isinstance(arg, exp.Distinct)
            if is_distinct:
                if isinstance(arg, exp.Distinct):
                    if len(arg.expressions) != 1:
                        raise ValueError("COUNT DISTINCT requires exactly one expression")
                    arg = arg.expressions[0]
                if arg is None or isinstance(arg, exp.Star):
                    return self._parenthesize_aggregate("count_distinct this")
                return self._parenthesize_aggregate(
                    f"count_distinct {self._translate_expression(arg)}")
            if arg is None or isinstance(arg, exp.Star):
                return self._parenthesize_aggregate("count this")
            # A whole COUNT(column) is carried verbatim by
            # _translate_aggregate; reaching here means the count sits inside a
            # larger expression, where the verbatim form would be only part of
            # a wrapper this adapter does not model.
            raise ValueError(
                "COUNT(column) inside a larger expression is not supported; "
                "count a column directly, or count rows with COUNT(*)")
        if isinstance(expr, exp.Sum):
            arg = expr.args.get("this")
            text = f"sum {self._translate_expression(arg)}" if arg else "sum this"
            return self._parenthesize_aggregate(text)
        if isinstance(expr, exp.Avg):
            arg = expr.args.get("this")
            text = f"average {self._translate_expression(arg)}" if arg else "average this"
            return self._parenthesize_aggregate(text)
        if isinstance(expr, exp.Max):
            arg = expr.args.get("this")
            text = f"max {self._translate_expression(arg)}" if arg else "max this"
            return self._parenthesize_aggregate(text)
        if isinstance(expr, exp.Min):
            arg = expr.args.get("this")
            text = f"min {self._translate_expression(arg)}" if arg else "min this"
            return self._parenthesize_aggregate(text)

        # CASE WHEN
        if isinstance(expr, exp.Case):
            return self._translate_case(expr)

        # String concatenation
        if isinstance(expr, exp.Concat):
            left = self._translate_expression(expr.left)
            right = self._translate_expression(expr.right)
            return f"({left} + {right})"

        native = self._translate_native_function(expr)
        if native is not None:
            return native

        if isinstance(expr, exp.Coalesce):
            native_coalesce = self._translate_coalesce(expr)
            if native_coalesce is not None:
                return native_coalesce

        # Casts have no general PRQL operator. Keep the complete SQL
        # expression visible in an s-string instead of stripping the type
        # conversion or rejecting the whole query. The compiler round-trip
        # checker below still has to reproduce the same SQL AST.
        if isinstance(expr, exp.Cast):
            return self._s_string(
                self._verbatim_expression_sql(expr), "SQL CAST expression")

        # Parenthesized expression — unwrap
        if isinstance(expr, exp.Paren):
            return f"({self._translate_expression(expr.this)})"

        # Subquery in scalar position (comparison operand or SELECT column).
        # PRQL has no subquery expression, but prqlc carries an s-string into
        # the compiled SQL unchanged, so the subquery is printed verbatim from
        # translated parts (see _verbatim_subquery for the alias rule).
        if isinstance(expr, exp.Subquery):
            return self._verbatim_subquery(expr)

        # Tuple/value list
        if isinstance(expr, exp.Tuple):
            items = [self._translate_expression(e) for e in expr.expressions]
            return "{" + ", ".join(items) + "}"

        # Functions (Anonymous, SQL-specific)
        if isinstance(expr, exp.Anonymous):
            func_name = expr.name.lower() if expr.name else "unknown"
            args = [self._translate_expression(a) for a in (expr.expressions or [])]
            if func_name == "strftime":
                # strftime → PRQL s-string for date formatting
                return f's"strftime({", ".join(args)})"'
            elif func_name == "julianday":
                # julianday → s-string (SQL-specific date function)
                return f's"julianday({", ".join(args)})"'
            # Everything else keeps the SQL that will actually run. The old
            # name-by-name table produced `string.upper(name)` / `math.round(x)`
            # style calls: prqlc has no `string` module and those std functions
            # need pipeline argument syntax, so the artifact failed to compile
            # and a supported query was refused with a confusing compiler error.
            return self._translate_sql_function(expr)

        # Default: embed as PRQL s-string (literal SQL)
        return self._translate_sql_function(expr)

    def _translate_case(self, case: exp.Case) -> str:
        """Translate CASE WHEN to PRQL case expression."""
        ifs = case.args.get("ifs", [])
        default = case.args.get("default")
        parts = []
        for if_clause in ifs:
            cond = self._translate_expression(if_clause.this)
            true_val = self._translate_expression(if_clause.args.get("true"))
            parts.append(f"  {cond} => {true_val}")
        if default:
            default_val = self._translate_expression(default)
            parts.append(f"  true => {default_val}")
        return "case [\n" + ",\n".join(parts) + "\n]"

    # sqlglot parses ordinary SQL functions into dedicated node types, so they
    # never reach the exp.Anonymous table below. Without this map they fall
    # through to the raw-SQL s-string and the delivered PRQL artifact hides
    # `s"UPPER(name)"` — which compiles, but is not PRQL. Every entry here was
    # verified to compile back to the *same* SQL AST as the original.
    _NATIVE_PIPE_FUNCTIONS = {
        exp.Upper: "text.upper",
        exp.Lower: "text.lower",
        exp.Trim: "text.trim",
        exp.Abs: "math.abs",
    }

    def _translate_native_function(self, expr: exp.Expression) -> str | None:
        """A native PRQL std spelling for a SQL function, if one is exact.

        Returns None when the function is not covered or takes arguments the
        simple pipe form cannot carry, so the caller keeps the existing path.
        """
        std = self._NATIVE_PIPE_FUNCTIONS.get(type(expr))
        if std is None:
            return None
        argument = expr.args.get("this")
        if argument is None or self._scope_has_aggregate(argument):
            return None
        # TRIM(BOTH ' ' FROM x) and friends carry modifiers PRQL's one-argument
        # call does not model; leave those to the raw-SQL path rather than
        # silently changing what gets trimmed.
        if isinstance(expr, exp.Trim) and any(
                expr.args.get(key) for key in ("position", "chars")):
            return None
        return f"({self._translate_expression(argument)} | {std})"

    # ------------------------------------------------------------------
    # Verbatim SQL carried inside PRQL s-strings
    #
    # PRQL has no subquery expression, but prqlc copies an s-string into the
    # compiled SQL unchanged. Every verbatim text is therefore rebuilt from
    # resolved parts, never from ``node.sql()`` raw: a view may address a table
    # through an alias (``FROM students AS s ... s.score > (...)``) while the
    # delivered pipeline is ``from students`` with no ``s`` in scope, so the
    # alias has to be rewritten (or dropped) the way every other column
    # reference in this adapter is. Inside a subquery, aliases the subquery
    # itself declares stay untouched.
    # ------------------------------------------------------------------

    @staticmethod
    def _scope_children(node: exp.Expression):
        """Children of ``node`` that belong to the same query scope.

        A nested ``Select`` opens a new scope, so it is not descended into here;
        callers walk each scope separately.
        """
        for value in node.args.values():
            items = value if isinstance(value, list) else [value]
            for item in items:
                if isinstance(item, exp.Expression) and not isinstance(item, exp.Select):
                    yield item

    @classmethod
    def _scope_walk(cls, root: exp.Expression):
        stack = [root]
        while stack:
            node = stack.pop()
            yield node
            for child in cls._scope_children(node):
                stack.append(child)

    @classmethod
    def _scope_tables(cls, root: exp.Expression) -> list[exp.Table]:
        return [node for node in cls._scope_walk(root) if isinstance(node, exp.Table)]

    @classmethod
    def _scope_has_aggregate(cls, root: exp.Expression) -> bool:
        """Is there an aggregate function in this query scope?

        An aggregate inside a subquery belongs to the subquery's own scope (and
        so does not make the outer projection an aggregate stage). An aggregate
        below ``OVER (...)`` is also not a reducing aggregate: it belongs to a
        window expression and preserves input rows.
        """
        stack = [root]
        while stack:
            node = stack.pop()
            if isinstance(node, exp.Window):
                continue
            if isinstance(node, exp.AggFunc):
                return True
            stack.extend(cls._scope_children(node))
        return False

    @classmethod
    def _replace_in_scope(cls, root: exp.Expression, replacer):
        """Apply ``replacer`` to nodes of ``root``'s own scope only.

        Nested SELECT scopes are left byte-for-byte alone: replacing a matching
        node inside a subquery would rewrite the SQL that subquery will run.
        ``replacer`` returns the replacement or the node itself.
        """
        if root is None:
            return root
        for node in list(cls._scope_walk(root)):
            replacement = replacer(node)
            if replacement is None or replacement is node:
                continue
            if node is root:
                root = replacement
            else:
                node.replace(replacement)
        return root

    def _resolve_verbatim_aliases(self, root: exp.Expression) -> None:
        """Rewrite view aliases inside SQL that will be embedded verbatim.

        Each nested ``Select`` extends the set of aliases that are valid inside
        its own SQL text; a column whose table is not declared in any enclosing
        scope comes from the view's outer query, so it is resolved through
        ``_alias_map`` (and a derived-table alias, which has no name in the
        delivered pipeline, is dropped).
        """

        def walk(node: exp.Expression, visible: dict[str, str | None]) -> None:
            if isinstance(node, exp.Select):
                visible = dict(visible)
                for table in self._scope_tables(node):
                    visible[table.alias_or_name] = table.name
            if isinstance(node, exp.Column):
                table = node.table
                if table and table not in visible:
                    mapped = self._alias_map.get(table, table)
                    if mapped is None:
                        node.set("table", None)
                    elif mapped != table:
                        node.set("table", exp.to_identifier(mapped))
            for value in node.args.values():
                items = value if isinstance(value, list) else [value]
                for item in items:
                    if isinstance(item, exp.Expression):
                        walk(item, visible)

        walk(root, {})

    def _verbatim_expression_sql(self, expr: exp.Expression) -> str:
        """SQL text for an expression, with outer view aliases resolved."""
        copied = expr.copy()
        self._resolve_verbatim_aliases(copied)
        return copied.sql(dialect="sqlite")

    @staticmethod
    def _s_string(sql: str, what: str) -> str:
        """Embed SQL in a PRQL s-string, refusing characters it cannot carry."""
        if '"' in sql or "\\" in sql or "`" in sql:
            raise ValueError(
                f"{what} {sql!r} contains characters that cannot be embedded in "
                "a PRQL s-string; keep it in the SQL view")
        return f's"{sql}"'

    def _verbatim_subquery(self, subquery: exp.Subquery) -> str:
        """A scalar subquery as ``s"(SELECT ...)"``, aliases resolved."""
        inner = subquery.this
        if not isinstance(inner, exp.Select) or inner.args.get("with_"):
            raise ValueError(
                "Only a plain SELECT subquery can be carried in a PRQL s-string")
        copied = inner.copy()
        self._resolve_verbatim_aliases(copied)
        return self._s_string(f"({copied.sql(dialect='sqlite')})", "SQL subquery")

    def _verbatim_in_subquery(self, in_expr: exp.In, *, negate: bool) -> str:
        """``x IN (SELECT ...)`` / ``x NOT IN (...)`` as one verbatim predicate."""
        column = self._translate_expression(in_expr.this)
        subquery = in_expr.args.get("query")
        if not isinstance(subquery, exp.Subquery) or not isinstance(
                subquery.this, exp.Select) or subquery.this.args.get("with_"):
            raise ValueError(
                "Only a plain SELECT subquery can be carried in a PRQL s-string")
        copied = subquery.this.copy()
        self._resolve_verbatim_aliases(copied)
        operator = "NOT IN" if negate else "IN"
        sql = f"{column} {operator} ({copied.sql(dialect='sqlite')})"
        return self._s_string(sql, "IN subquery")

    def _translate_sql_function(self, expr: exp.Expression) -> str:
        """Keep an unsupported function as explicit SQL inside an s-string.

        The adapter used to translate unknown functions through a hand-written
        table into PRQL names like `string.upper` or `math.round`, but prqlc has
        no `string` module (`text` is correct) and `math.round` needs a pipeline
        argument — so the emitted artifact could not even compile, and delivery
        failed with a compiler error that looked like a bug in the user's SQL.
        Anything with no verified native spelling instead stays visible as raw
        SQL, where the round-trip validator can still prove the artifact is the
        query the view said it was.
        """
        sql = self._verbatim_expression_sql(expr)
        if '"' in sql or "\\" in sql or "`" in sql:
            raise ValueError(
                f"unsupported SQL function {sql!r} contains characters that "
                "cannot be embedded in a PRQL s-string; keep it in the SQL view")
        return f's"{sql}"'

    def _translate_coalesce(self, expr: exp.Coalesce) -> str | None:
        """`COALESCE(a, b)` is `a ?? b`; three or more args nest, so not exact.

        Aggregates inside are excluded: PRQL's `sum` already coalesces to 0, so
        `COALESCE(SUM(x), 7)` would become `COALESCE(COALESCE(SUM(x),0),7)` and
        silently return 0 for an all-NULL group.
        """
        operands = [expr.this, *(expr.expressions or [])]
        if len(operands) != 2 or any(o is None for o in operands):
            return None
        if any(self._scope_has_aggregate(o) for o in operands):
            return None
        left = self._translate_expression(operands[0])
        right = self._translate_expression(operands[1])
        return f"({left} ?? {right})"

    @staticmethod
    def _like_shape_is_native(text: str) -> bool:
        """Can `text` be expressed by the three PRQL text functions?

        Exactly: no wildcard (equality), `x%`, `%x`, `%x%`.  Two wildcards in
        other positions (`A%e`) or an inner one (`%a%b%`) have no one-call
        spelling, and `_` is a single-character wildcard the functions do not
        model at all.
        """
        if "_" in text or "\\" in text:
            return False
        count = text.count("%")
        if count == 0 or count == 1 and (text.startswith("%") or text.endswith("%")):
            return True
        return count == 2 and text.startswith("%") and text.endswith("%")

    def _translate_like(self, expr: exp.Like) -> str:
        """Translate a LIKE predicate to PRQL text functions.

        prqlc compiles ``text.starts_with``/``ends_with``/``contains`` back to
        ``LIKE CONCAT(...)``, which constant-folds to the original pattern, so
        those shapes stay native PRQL.
        """
        column = self._translate_expression(expr.this)
        pattern = expr.expression
        if not isinstance(pattern, exp.Literal) or not pattern.is_string:
            raise ValueError("LIKE requires a string literal pattern")
        text = pattern.this
        if not self._like_shape_is_native(text):
            # A `_` wildcard, an escape, or wildcards in positions that are
            # neither prefix, suffix nor contains.  PRQL has no LIKE operator,
            # but an s-string is carried into the compiled SQL verbatim, so the
            # predicate is emitted exactly as written rather than refused --
            # the same fallback this adapter uses for unsupported functions.
            # Built from the translated column so a view alias still resolves.
            if '"' in text or '"' in column:
                raise ValueError(
                    "a LIKE pattern containing a double quote has no faithful "
                    "PRQL spelling; keep this predicate in the SQL view")
            quoted = text.replace("'", "''")
            sql = f"{column} LIKE '{quoted}'"
            if expr.args.get("negate"):
                # `NOT x LIKE p` and sqlglot's `x NOT LIKE p` are the same
                # predicate; _comparison_ast folds both spellings together.
                return f'!s"{sql}"'
            return f's"{sql}"'
        if "%" not in text:
            predicate = f"({column} == {self._translate_literal(pattern)})"
        elif text.count("%") == 2 and text.startswith("%") and text.endswith("%"):
            predicate = (f"({column} | text.contains "
                         f"{self._translate_literal(exp.Literal.string(text[1:-1]))})")
        elif text.count("%") == 1 and text.startswith("%"):
            predicate = (f"({column} | text.ends_with "
                         f"{self._translate_literal(exp.Literal.string(text[1:]))})")
        elif text.count("%") == 1 and text.endswith("%"):
            predicate = (f"({column} | text.starts_with "
                         f"{self._translate_literal(exp.Literal.string(text[:-1]))})")
        else:
            raise ValueError(
                "LIKE patterns mixing wildcard positions cannot be expressed with "
                "PRQL text functions")
        if expr.args.get("negate"):
            return f"!{predicate}"
        return predicate

    @staticmethod
    def _translate_literal(lit: exp.Literal) -> str:
        """Translate a SQL literal to PRQL.

        sqlglot hands back the literal's VALUE, already unescaped, so anything
        special has to be re-escaped for PRQL: `'O''Brien'` arrives as `O'Brien`
        and must be emitted as `'O\'Brien'` (a bare `'` ends the string and the
        compiler then reports "unexpected end of input", and `\\` keeps a literal
        backslash). Double quotes need nothing inside a single-quoted PRQL
        string. Both spellings were checked to compile back to the identical
        SQL tree.
        """
        if lit.is_string:
            escaped = str(lit.this).replace("\\", "\\\\").replace("'", "\\'")
            return f"'{escaped}'"
        return str(lit.this)

    # ------------------------------------------------------------------
    # Round-trip validation
    # ------------------------------------------------------------------

    def _validate_roundtrip(self, prql: str, original_sql: str) -> TranslationResult:
        """Compile PRQL back to SQL and compare with original."""
        try:
            compiled = prqlc.compile(prql)
            compiled = self._strip_prql_comment(compiled).strip()
            original = original_sql.strip().rstrip(";")

            # Some CTEs are translated faithfully by sqlglot and prqlc. Accept
            # only when both parsers produce exactly the same full SQL tree;
            # unlike the single-SELECT rules below, perform no alias or clause
            # rewriting across query scopes.
            original_tree = self._exact_sql_ast(original)
            if (original_tree.args.get("with_") or isinstance(original_tree, exp.Union)) and original_tree == self._exact_sql_ast(compiled):
                return TranslationResult.ok(compiled, validation="exact_sql_ast")
            if isinstance(original_tree, exp.Union):
                flattened = self._unwrap_union_wrapper(compiled)
                if flattened is not None:
                    expected = original_tree.copy()
                    offset = expected.args.get("offset")
                    if offset and isinstance(offset.expression, exp.Literal) and offset.expression.is_int and int(offset.expression.this) == 0:
                        expected.set("offset", None)
                    if expected == self._exact_sql_ast(flattened):
                        return TranslationResult.ok(compiled, validation="exact_sql_ast")
            if original_tree.args.get("distinct"):
                flattened = self._unwrap_distinct_wrapper(compiled)
                if flattened is not None and self._comparable(flattened, original)[0]:
                    return TranslationResult.ok(compiled, validation="scoped_sql_ast")
            equivalent, reason = self._comparable(compiled, original)
            if equivalent:
                return TranslationResult.ok(compiled, validation="scoped_sql_ast")
            message = "Compiled SQL differs outside the supported equivalence rules; delivery refused"
            if reason:
                message += f" ({reason})"
            return TranslationResult.fail([message])
        except Exception as e:
            return TranslationResult.fail([f"Round-trip failed: {e}"])

    def _comparable(self, compiled: str, original: str) -> tuple[bool, str]:
        """Compare two single-scope SELECTs after the supported normalizations.

        Returns ``(equivalent, reason)``. A reason explains a query shape the
        scoped comparison cannot handle at all, so the refusal can say so
        instead of only reporting a mismatch.
        """
        try:
            expected = self._comparison_ast(original)
            actual = self._comparison_ast(compiled)
        except ValueError as exc:
            return False, str(exc)
        self._align_projection_aliases(expected, actual)
        return expected == actual, ""

    @staticmethod
    def _align_projection_aliases(expected: exp.Select, actual: exp.Select) -> None:
        """Ignore a column label that only one side spells out.

        PRQL always names its output columns, so a faithful delivery can carry
        ``COUNT(*) AS _count`` where the original SQL had no alias. The
        expression itself must still match position for position.
        """
        expected_columns = expected.expressions
        actual_columns = actual.expressions
        if len(expected_columns) != len(actual_columns):
            return
        aligned_expected: list[exp.Expression] = []
        aligned_actual: list[exp.Expression] = []
        for left, right in zip(expected_columns, actual_columns):
            if isinstance(left, exp.Alias) and not isinstance(right, exp.Alias) and left.this == right:
                left = left.this
            elif isinstance(right, exp.Alias) and not isinstance(left, exp.Alias) and right.this == left:
                right = right.this
            aligned_expected.append(left)
            aligned_actual.append(right)
        expected.set("expressions", aligned_expected)
        actual.set("expressions", aligned_actual)

    @staticmethod
    def _unwrap_union_wrapper(sql: str) -> str | None:
        """Recognize an identity CTE wrapping a simple UNION plus sort/limit."""
        tree = PRQLAdapter._exact_sql_ast(sql)
        if not isinstance(tree, exp.Select):
            return None
        allowed = {"expressions", "from_", "with_", "order", "limit", "offset"}
        if any(value for key, value in tree.args.items() if key not in allowed):
            return None
        if tree.args.get("offset") and not tree.args.get("limit"):
            return None
        with_ = tree.args.get("with_")
        if not with_ or len(with_.expressions) != 1 or with_.args.get("recursive"):
            return None
        cte = with_.expressions[0]
        union = cte.this
        from_ = tree.args.get("from_")
        if (not isinstance(union, exp.Union) or not isinstance(union.this, exp.Select)
                or not isinstance(union.expression, exp.Select) or not from_
                or not isinstance(from_.this, exp.Table) or from_.this.name != cte.alias_or_name
                or from_.this.alias or union.args.get("order") or union.args.get("limit")
                or union.args.get("with_") or union.args.get("offset")):
            return None
        left, right, outer = union.this.expressions, union.expression.expressions, tree.expressions
        if not left or not all(isinstance(c, exp.Column) for c in left + right + outer):
            return None
        names = [c.name for c in left]
        if names != [c.name for c in right] or names != [c.name for c in outer]:
            return None
        if any(c.table and c.table != cte.alias_or_name for c in outer):
            return None
        flattened = union.copy()
        for key in ("order", "limit", "offset"):
            if tree.args.get(key):
                flattened.set(key, tree.args[key].copy())
        return flattened.sql(dialect="sqlite")

    @staticmethod
    def _unwrap_distinct_wrapper(sql: str) -> str | None:
        """Flatten the compiler's identity CTE around a DISTINCT projection.

        Only a single table and unchanged simple columns are accepted. The
        outer query may add ordering and limit, but cannot filter, join, group,
        change the projection, or introduce another scope.
        """
        tree = PRQLAdapter._exact_sql_ast(sql)
        with_ = tree.args.get("with_")
        if not with_ or len(with_.expressions) != 1 or with_.args.get("recursive"):
            return None
        cte = with_.expressions[0]
        inner = cte.this
        if not isinstance(inner, exp.Select) or not inner.args.get("distinct"):
            return None
        allowed_outer = {"expressions", "from_", "with_", "order", "limit"}
        if any(value for key, value in tree.args.items() if key not in allowed_outer):
            return None
        if any(inner.args.get(key) for key in ("with_", "joins", "group", "having", "order", "limit", "offset")):
            return None
        from_ = tree.args.get("from_")
        inner_from = inner.args.get("from_")
        if (not from_ or not isinstance(from_.this, exp.Table) or from_.this.name != cte.alias_or_name
                or from_.this.alias or not inner_from or not isinstance(inner_from.this, exp.Table)):
            return None
        if len(list(inner.find_all(exp.Select))) != 1 or len(list(inner.find_all(exp.Table))) != 1:
            return None
        if not inner.expressions or not all(isinstance(c, exp.Column) for c in inner.expressions + tree.expressions):
            return None
        if [c.name for c in inner.expressions] != [c.name for c in tree.expressions]:
            return None
        if any(c.table and c.table != cte.alias_or_name for c in tree.expressions):
            return None
        flattened = inner.copy()
        for key in ("order", "limit"):
            if tree.args.get(key):
                flattened.set(key, tree.args[key].copy())
        return flattened.sql(dialect="sqlite")

    @staticmethod
    def _exact_sql_ast(sql: str) -> exp.Expression:
        statements = [s for s in sqlglot.parse(sql, dialect="sqlite") if s is not None]
        if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.Union)):
            raise ValueError("Equivalence checking requires one SELECT or UNION")
        tree = statements[0]
        for node in tree.walk():
            node.comments = None
        return tree

    @staticmethod
    def _fold_not_like(node: exp.Expression) -> exp.Expression:
        """Rewrite ``NOT x LIKE p`` as sqlglot's ``x NOT LIKE p`` form."""
        if (isinstance(node, exp.Not) and isinstance(node.this, exp.Like)
                and not node.this.args.get("negate")):
            node.this.set("negate", True)
            return node.this
        return node

    @classmethod
    def _flatten_identity_cte(cls, tree: exp.Expression) -> exp.Expression:
        """Flatten the single-CTE wrapper the PRQL compiler adds.

        prqlc wraps a pipeline whose sort precedes its projection in
        ``WITH table_0 AS (SELECT ... ORDER BY ...) SELECT ... FROM table_0
        ORDER BY ...``. That wrapper is an identity projection with a re-sort,
        so it can be flattened before comparing query trees. A table s-string
        (derived table) compiles to the same identity-CTE shape with the outer
        WHERE applied above the CTE, so an outer WHERE is folded into the
        flattened SELECT as well (only when every column it references resolves
        through the CTE projection and the CTE has no LIMIT/OFFSET, where moving
        the filter down would change which rows are kept). Every other shape is
        returned unchanged.
        """
        if not isinstance(tree, exp.Select):
            return tree
        with_ = tree.args.get("with_")
        if not with_ or len(with_.expressions) != 1 or with_.args.get("recursive"):
            return tree
        allowed_outer = {"expressions", "from_", "with_", "order", "limit",
                         "offset", "where"}
        if any(value for key, value in tree.args.items() if key not in allowed_outer):
            return tree
        cte = with_.expressions[0]
        inner = cte.this
        if not isinstance(inner, exp.Select) or inner.args.get("with_"):
            return tree
        from_ = tree.args.get("from_")
        if (not from_ or not isinstance(from_.this, exp.Table)
                or from_.this.name != cte.alias_or_name or from_.this.alias):
            return tree
        resolution = cls._cte_projection(inner)
        if resolution is None or not tree.expressions:
            return tree
        outer_columns: list[exp.Expression] = []
        for column in tree.expressions:
            if not isinstance(column, exp.Column):
                return tree
            if column.table and column.table != cte.alias_or_name:
                return tree
            resolved = resolution.get(column.name)
            if resolved is None:
                return tree
            outer_columns.append(resolved.copy())
        resolved_where = None
        outer_where = tree.args.get("where")
        if outer_where is not None:
            # An outer filter above a limited CTE cannot be pushed down.
            if inner.args.get("limit") is not None or inner.args.get("offset") is not None:
                return tree
            resolved_where = cls._replace_scope_columns(
                outer_where.this.copy(),
                lambda column: (
                    None if (column.table and column.table != cte.alias_or_name)
                    else (resolution.get(column.name).copy()
                          if resolution.get(column.name) is not None else None)),
            )
            if resolved_where is None:
                return tree

        inner_order = inner.args.get("order")
        outer_order = tree.args.get("order")
        resolved_outer_order = None
        if outer_order is not None:
            def resolve_order_column(column: exp.Column):
                if column.table and column.table != cte.alias_or_name:
                    return None
                resolved = resolution.get(column.name)
                if isinstance(resolved, exp.Alias):
                    return resolved.this.copy()
                return resolved.copy() if resolved is not None else None

            resolved_outer_order = cls._replace_scope_columns(
                outer_order.copy(),
                resolve_order_column,
            )
            if resolved_outer_order is None:
                return tree
        if inner.args.get("limit") is not None and inner.args.get("offset") is not None:
            return tree
        if inner.args.get("limit") is not None and outer_order is not None and outer_order != inner_order:
            # The inner LIMIT picks rows in the inner order, so a different outer
            # order cannot be flattened into it.
            return tree
        if outer_order is not None and inner.args.get("limit") is not None:
            chosen_order = resolved_outer_order
        else:
            chosen_order = (resolved_outer_order
                            if resolved_outer_order is not None else inner_order)
        if inner.args.get("offset") is not None and chosen_order != inner_order:
            return tree

        flattened = inner.copy()
        flattened.set("with_", None)
        flattened.set("expressions", outer_columns)
        flattened.set("order", chosen_order.copy() if chosen_order is not None else None)
        if resolved_where is not None:
            inner_where = flattened.args.get("where")
            condition = resolved_where
            if inner_where is not None:
                condition = exp.And(this=inner_where.this.copy(),
                                    expression=resolved_where)
            flattened.set("where", exp.Where(this=condition))
        for key in ("limit", "offset"):
            inner_value = inner.args.get(key)
            outer_value = tree.args.get(key)
            if inner_value is not None and outer_value is not None:
                return tree
            value = inner_value if inner_value is not None else outer_value
            flattened.set(key, value.copy() if value is not None else None)
        return flattened

    @staticmethod
    def _cte_projection(inner: exp.Select) -> dict[str, exp.Expression] | None:
        """Map the column names a CTE body exposes to their expressions."""
        resolution: dict[str, exp.Expression] = {}
        for column in inner.expressions:
            if isinstance(column, exp.Alias):
                name = column.alias
            elif isinstance(column, exp.Column):
                name = column.name
            else:
                return None
            if name in resolution:
                return None
            resolution[name] = column
        return resolution or None

    @classmethod
    def _scope_columns(cls, root: exp.Expression) -> list[exp.Column]:
        return [node for node in cls._scope_walk(root) if isinstance(node, exp.Column)]

    @classmethod
    def _replace_scope_columns(cls, expr: exp.Expression, resolver):
        """Replace columns of ``expr``'s own scope; nested scopes are untouched.

        ``resolver(column)`` returns the replacement expression, the column
        itself to keep it, or ``None`` when the reference cannot be resolved
        (the whole flattening attempt then fails and the comparison refuses).
        A root column has no parent to replace in place, so it is returned.
        """
        if isinstance(expr, exp.Column):
            return resolver(expr)
        for column in cls._scope_columns(expr):
            replacement = resolver(column)
            if replacement is None:
                return None
            if replacement is not column:
                column.replace(replacement)
        return expr

    @classmethod
    def _comparison_ast(cls, sql: str) -> exp.Expression:
        """Compare SELECTs with limited alias normalization, scope by scope.

        Subqueries are allowed: they are carried verbatim in an s-string, so the
        compiled tree must still contain exactly the same subquery subtrees.
        Each query scope is normalized independently -- aliases are stripped and
        unqualified columns are qualified *within their own SELECT only* -- so a
        correlated subquery and a subquery over a different table are compared
        structurally rather than flattened away. A derived table is reduced to a
        single SELECT on both sides (the original ``FROM (SELECT ...)`` and the
        identity CTE prqlc emits for it) only when every column resolves;
        anything that cannot be reduced that far is refused, never compared
        loosely.
        """
        statements = [s for s in sqlglot.parse(sql, dialect="sqlite") if s is not None]
        if len(statements) != 1 or not isinstance(statements[0], exp.Select):
            raise ValueError("Equivalence checking requires one SELECT")
        tree = cls._flatten_passthrough_cte_chain(statements[0])
        tree = cls._flatten_identity_cte(tree)
        if not isinstance(tree, exp.Select):
            raise ValueError("Equivalence checking requires one SELECT")
        # Constant folding turns the CONCAT shapes prqlc emits for its text
        # functions back into the plain LIKE patterns the SQL started from.
        tree = simplify(tree)
        tree = cls._flatten_identity_cte(tree)
        # sqlglot parses `x NOT LIKE p` into Like(negate=True) but the PRQL
        # compiler emits `NOT x LIKE p`; fold the wrapper so both compare equal.
        tree = tree.transform(cls._fold_not_like, copy=False)
        tree = cls._flatten_derived_tables(tree)
        if not isinstance(tree, exp.Select):
            raise ValueError("Equivalence checking requires one SELECT")
        if any(select.args.get("with_") for select in tree.find_all(exp.Select)):
            raise ValueError("Subqueries and CTE equivalence are unsupported")
        cls._normalize_null_ordering(tree)
        cls._normalize_query_scope(tree)
        for node in tree.walk():
            node.comments = None
        return tree

    @classmethod
    def _flatten_passthrough_cte_chain(cls, tree: exp.Select) -> exp.Select:
        """Inline only trailing CTEs that are pure column-for-column passes.

        prqlc may emit a let-bound CTE followed by a second identity CTE when a
        pipeline sorts by columns it later drops. On re-projection, that SQL is
        fed back through this adapter. Collapse the redundant pass-through
        layers before the existing single-identity-CTE comparison. Any computed
        CTE, filter, join, limit, or unresolved output name is left untouched
        and remains subject to the conservative CTE refusal path.
        """
        if not isinstance(tree, exp.Select):
            return tree
        with_clause = tree.args.get("with_")
        if not with_clause or len(with_clause.expressions) < 2:
            return tree
        outer_expressions = [tree.args.get(key) for key in (
            "expressions", "where", "having", "order", "qualify")]
        if (tree.args.get("joins")
                or any(next(item.find_all(exp.Select), None) is not None
                       for value in outer_expressions if value is not None
                       for item in (value if isinstance(value, list) else [value]))):
            return tree
        tree = tree.copy()
        while len(tree.args["with_"].expressions) > 1:
            with_clause = tree.args["with_"]
            cte = with_clause.expressions[-1]
            body = cte.this
            previous = with_clause.expressions[-2]
            if (not isinstance(body, exp.Select)
                    or any(body.args.get(key) for key in (
                        "with_", "where", "joins", "group", "having", "distinct",
                        "order", "limit", "offset", "qualify", "windows"))):
                break
            from_clause = body.args.get("from_")
            outer_from = tree.args.get("from_")
            if (not from_clause or not isinstance(from_clause.this, exp.Table)
                    or from_clause.this.name != previous.alias_or_name
                    or from_clause.this.alias
                    or not outer_from or not isinstance(outer_from.this, exp.Table)
                    or outer_from.this.name != cte.alias_or_name
                    or outer_from.this.alias
                    or body.args.get("joins")):
                break

            projection: dict[str, exp.Expression] = {}
            for item in body.expressions:
                if isinstance(item, exp.Column):
                    name, value = item.name, item
                elif isinstance(item, exp.Alias) and isinstance(item.this, exp.Column):
                    name, value = item.alias, item.this
                else:
                    projection = {}
                    break
                if name in projection:
                    projection = {}
                    break
                projection[name] = value
            if not projection:
                break

            def resolve(column: exp.Column):
                if column.table and column.table != cte.alias_or_name:
                    return None
                value = projection.get(column.name)
                return value.copy() if value is not None else None

            # Only flatten when every outer-scope reference names a projected
            # column. Nested scopes are excluded above, so this substitution is
            # local and cannot capture an inner column with the same name.
            references = cls._scope_columns(tree)
            if any(resolve(column) is None for column in references):
                break
            updates = {}
            for key in ("expressions", "where", "having", "order", "qualify"):
                value = tree.args.get(key)
                if value is None:
                    continue
                values = value if isinstance(value, list) else [value]
                replaced_values = [
                    cls._replace_scope_columns(item.copy(), resolve) for item in values]
                if any(item is None for item in replaced_values):
                    break
                updates[key] = (replaced_values if isinstance(value, list)
                                else replaced_values[0])
            else:
                # Apply to a fresh copy only after every clause resolves, so
                # a partially flattenable chain can never weaken comparison.
                candidate = tree.copy()
                for key, value in updates.items():
                    candidate.set(key, value)
                candidate.set("from_", from_clause.copy())
                candidate.args["with_"].expressions.pop()
                if not candidate.args["with_"].expressions:
                    candidate.set("with_", None)
                tree = candidate
                continue
            break
        return tree

    @classmethod
    def _normalize_null_ordering(cls, tree: exp.Expression) -> None:
        """Canonicalize explicit NULLS FIRST/LAST as an equivalent sort key.

        The PRQL compiler expresses non-default null placement as an ascending
        boolean key followed by the original value key. Normalize SQL's
        explicit modifier to that same representation before AST comparison.
        The value sort remains in place, so direction and tie ordering are
        still checked exactly.
        """
        for order in tree.find_all(exp.Order):
            normalized = []
            for ordered in order.expressions:
                if not isinstance(ordered, exp.Ordered):
                    normalized.append(ordered)
                    continue
                desc = bool(ordered.args.get("desc"))
                nulls_first = ordered.args.get("nulls_first")
                default_nulls_first = not desc
                if (nulls_first is not None
                        and bool(nulls_first) != default_nulls_first):
                    is_null = exp.Is(
                        this=ordered.this.copy(), expression=exp.Null())
                    null_key = (exp.Not(this=is_null) if nulls_first else is_null)
                    normalized.append(exp.Ordered(
                        this=null_key, desc=False,
                        nulls_first=True))
                    ordered.set("nulls_first", default_nulls_first)
                normalized.append(ordered)
            order.set("expressions", normalized)

    @classmethod
    def _normalize_query_scope(
        cls, select: exp.Select, outer_aliases: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Normalize aliases and qualifiers inside one SELECT scope.

        ``outer_aliases`` maps the aliases declared by enclosing scopes to their
        real table names; it is what lets a correlated subquery compare equal:
        the view may write ``s.id`` in the inner query while the delivered SQL
        says ``students.id``. Returns the alias map visible inside this scope so
        nested scopes can resolve through it.
        """
        outer = outer_aliases or {}
        tables = cls._scope_tables(select)
        names = [table.name for table in tables]
        if len(set(names)) != len(names):
            raise ValueError("Self-JOIN equivalence is unsupported")
        local_aliases = {table.alias_or_name: table.name for table in tables}
        visible = dict(outer)
        visible.update(local_aliases)
        selected_aliases = {
            column.alias: column.this
            for column in select.expressions if isinstance(column, exp.Alias)
        }
        for clause in (select.args.get("order"), select.args.get("having")):
            if clause is not None:
                clause.transform(
                    lambda node: selected_aliases[node.name].copy()
                    if isinstance(node, exp.Column) and not node.table
                    and node.name in selected_aliases else node,
                    copy=False,
                )
        for column in cls._scope_columns(select):
            if column.table:
                column.set("table", exp.to_identifier(
                    visible.get(column.table, column.table)))
            elif len(tables) == 1:
                column.set("table", exp.to_identifier(tables[0].name))
        for table in tables:
            table.set("alias", None)
        for node in cls._scope_walk(select):
            if isinstance(node, exp.Join) and node.args.get("kind") == "INNER":
                node.set("kind", None)
            if (isinstance(node, exp.Join) and node.args.get("kind") == "OUTER"
                    and node.args.get("side") in ("LEFT", "RIGHT", "FULL")):
                # LEFT JOIN and LEFT OUTER JOIN are equivalent; retain side so
                # the comparison still rejects INNER/RIGHT/FULL substitutions.
                node.set("kind", None)
            if isinstance(node, exp.Ordered) and not node.args.get("desc"):
                node.set("desc", False)
        # Recurse into every direct nested scope: a scalar/IN subquery wraps its
        # Select in exp.Subquery, while EXISTS and friends hold the Select
        # directly, so both shapes are collected here.
        for node in cls._scope_walk(select):
            for value in node.args.values():
                items = value if isinstance(value, list) else [value]
                for item in items:
                    if isinstance(item, exp.Select) and item is not select:
                        cls._normalize_query_scope(item, visible)
        return visible

    @classmethod
    def _flatten_derived_tables(cls, tree: exp.Expression) -> exp.Expression:
        """Reduce ``FROM (SELECT ...) [AS t]`` to the inner SELECT when exact."""
        for _ in range(8):
            changed = False
            for select in list(tree.find_all(exp.Select)):
                flattened = cls._flatten_one_derived_table(select)
                if flattened is not None:
                    if select.parent is None:
                        tree = flattened
                    else:
                        select.replace(flattened)
                    changed = True
                    break
            if not changed:
                break
        for select in tree.find_all(exp.Select):
            from_ = select.args.get("from_")
            if from_ is not None and isinstance(from_.this, exp.Subquery):
                raise ValueError(
                    "Derived table equivalence is unsupported for this shape; "
                    "only a derived table whose every outer column resolves to a "
                    "plain inner projection is modelled")
        return tree

    @classmethod
    def _flatten_one_derived_table(cls, select: exp.Select) -> exp.Select | None:
        """Flatten one derived table, or return None when that is not exact.

        The inner query must be a plain projection over one base table (no
        joins, grouping, ordering, limiting or DISTINCT), and every outer
        projection and WHERE reference must resolve to one of its columns.
        Outer ORDER/LIMIT are not modelled on top of a derived table.
        """
        from_ = select.args.get("from_")
        if from_ is None or not isinstance(from_, exp.From):
            return None
        subquery = from_.this
        if not isinstance(subquery, exp.Subquery):
            return None
        inner = subquery.this
        if not isinstance(inner, exp.Select):
            return None
        if inner.args.get("with_") or inner.args.get("joins") or any(
                inner.args.get(key) for key in
                ("group", "having", "order", "limit", "offset", "distinct")):
            return None
        inner_from = inner.args.get("from_")
        if inner_from is None or not isinstance(inner_from.this, exp.Table):
            return None
        if (select.args.get("joins") or select.args.get("group")
                or select.args.get("having") or select.args.get("with_")
                or select.args.get("order") or select.args.get("limit")
                or select.args.get("offset")):
            return None
        if any(next(expression.find_all(exp.Star), None) is not None
               for expression in select.expressions):
            return None
        resolution: dict[str, exp.Expression] = {}
        for column in inner.expressions:
            if isinstance(column, exp.Alias):
                name, value = column.alias, column.this
            elif isinstance(column, exp.Column):
                name, value = column.name, column
            else:
                return None
            if name in resolution:
                return None
            resolution[name] = value
        alias = subquery.alias

        def resolve(expression: exp.Expression) -> exp.Expression | None:
            def resolver(column: exp.Column):
                if column.table and column.table != alias:
                    return None
                value = resolution.get(column.name)
                return value.copy() if value is not None else None
            return cls._replace_scope_columns(expression.copy(), resolver)

        outer_expressions = []
        for expression in select.expressions:
            resolved = resolve(expression)
            if resolved is None:
                return None
            outer_expressions.append(resolved)
        resolved_where = None
        outer_where = select.args.get("where")
        if outer_where is not None:
            resolved_where = resolve(outer_where.this)
            if resolved_where is None:
                return None
        flattened = inner.copy()
        flattened.set("expressions", outer_expressions)
        flattened.set("with_", None)
        if resolved_where is not None:
            inner_where = flattened.args.get("where")
            condition = resolved_where
            if inner_where is not None:
                condition = exp.And(this=inner_where.this.copy(),
                                    expression=resolved_where)
            flattened.set("where", exp.Where(this=condition))
        return flattened

    @staticmethod
    def _normalize_sql(sql: str) -> str:
        """Normalize SQL for comparison."""
        # Try to parse and regenerate for canonical form
        try:
            parsed = sqlglot.parse(sql, dialect="sqlite")
            if parsed:
                normalized = " ".join(
                    p.sql(dialect="sqlite") for p in parsed if p is not None
                )
                return normalized.lower().strip()
        except Exception:
            pass
        # Fallback: manual normalization
        s = sql.lower().strip()
        s = re.sub(r"\s+", " ", s)
        s = re.sub(r"\s*,\s*", ", ", s)
        return s

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _strip_prql_comment(sql: str) -> str:
        """Remove the PRQL compiler version comment from SQL output."""
        return re.sub(r"-- Generated by PRQL compiler.*\n?", "", sql)

    @staticmethod
    def _indent(text: str, spaces: int = 4) -> str:
        """Indent each line of text."""
        prefix = " " * spaces
        return "\n".join(prefix + line for line in text.splitlines())
