"""Course-shaped SQLite queries the SQL/PRQL pair must deliver faithfully.

Every case is a query a first database course would actually ask for. A delivery
is accepted only when the delivered PRQL compiles back to SQL that returns the
same rows as the original against the same database. Both sides are executed,
so this cannot be satisfied by a merely similar-looking query tree.
"""
import sqlite3
import unittest

import prqlc

from compat_layer.adapters.prql import PRQLAdapter
from rosetta_studio.core import _prql_pair


SCHEMA = """
CREATE TABLE students (id INTEGER, name TEXT, age INTEGER, department TEXT, email TEXT,
                       bonus INTEGER);
CREATE TABLE courses (id INTEGER, title TEXT, department TEXT, credits INTEGER,
                      student_id INTEGER);
CREATE TABLE exams (id INTEGER, student_id INTEGER, score INTEGER);
CREATE TABLE events (id INTEGER, created_at TEXT, amount INTEGER);
"""

DATA = """
INSERT INTO students VALUES
 (1,'Alice',20,'CS','alice@x.edu',NULL),
 (2,'Bob',22,'EE',NULL,NULL),
 (3,'Anna',19,'CS','anna@x.edu',NULL),
 (4,'Carl',25,'ME','carl@x.edu',NULL),
 (5,'Alan',18,'EE',NULL,NULL),
 (6,'Dora',21,'CS','dora@x.edu',NULL),
 (7,'A_b',23,'CS',NULL,NULL),
 (8,'Abb',24,'CS',NULL,NULL);
INSERT INTO courses VALUES
 (10,'Algorithms','CS',4,1),
 (11,'Circuits','EE',3,2),
 (12,'Algebra','ME',3,4),
 (13,'Databases','CS',4,3),
 (14,'Signals','EE',3,5);
INSERT INTO exams VALUES
 (100,1,88),(101,1,92),(102,2,75),(103,3,60),(104,4,95),(105,5,81),(106,1,70);
INSERT INTO events VALUES
 (1,'2026-01-03 09:00:00',12),(2,'2026-01-03 14:30:00',8),
 (3,'2026-01-04 08:15:00',5),(4,'2026-02-01 11:00:00',20);
"""

QUERIES = [
    # --- projection / filtering ---
    ("star", "SELECT * FROM students"),
    ("columns", "SELECT name, age FROM students"),
    ("where_gt", "SELECT name FROM students WHERE age > 20"),
    ("where_and", "SELECT name FROM students WHERE age >= 18 AND department = 'CS'"),
    ("where_or", "SELECT name FROM students WHERE age < 18 OR age > 24"),
    ("where_not_equal", "SELECT name FROM students WHERE age <> 20"),
    ("where_not", "SELECT name FROM students WHERE NOT age = 20"),
    ("is_null", "SELECT name FROM students WHERE email IS NULL"),
    ("is_not_null", "SELECT name FROM students WHERE email IS NOT NULL"),
    ("between", "SELECT score FROM exams WHERE score BETWEEN 80 AND 95"),
    ("in_list", "SELECT name FROM students WHERE department IN ('CS', 'EE')"),
    ("not_in_list", "SELECT name FROM students WHERE department NOT IN ('CS')"),
    ("like_prefix", "SELECT name FROM students WHERE name LIKE 'A%'"),
    ("like_suffix", "SELECT name FROM students WHERE name LIKE '%a'"),
    ("like_contains", "SELECT name FROM students WHERE name LIKE '%li%'"),
    ("not_like", "SELECT name FROM students WHERE name NOT LIKE 'A%'"),
    # --- ordering / limiting / distinct ---
    ("order_asc", "SELECT name FROM students ORDER BY name"),
    ("order_desc", "SELECT name FROM students ORDER BY age DESC"),
    ("order_two_keys", "SELECT name FROM students ORDER BY department, age DESC"),
    ("nulls_last", "SELECT name FROM students ORDER BY email NULLS LAST, age DESC"),
    ("nulls_first_desc", "SELECT name FROM students ORDER BY email DESC NULLS FIRST, name"),
    ("order_limit", "SELECT name FROM students ORDER BY age DESC LIMIT 3"),
    ("distinct", "SELECT DISTINCT department FROM students"),
    ("distinct_expression", "SELECT DISTINCT department, age > 20 FROM students"),
    # --- aggregates without GROUP BY ---
    ("count_star", "SELECT COUNT(*) FROM students"),
    ("count_star_alias", "SELECT COUNT(*) AS n FROM students"),
    ("count_distinct", "SELECT COUNT(DISTINCT department) FROM students"),
    ("avg", "SELECT AVG(score) FROM exams"),
    ("min_max", "SELECT MIN(score), MAX(score) FROM exams"),
    ("aggregate_where", "SELECT COUNT(*) FROM students WHERE age > 20"),
    ("avg_alias", "SELECT AVG(score) AS avg_score FROM exams"),
    # --- grouping ---
    ("group_count", "SELECT department, COUNT(*) AS n FROM students GROUP BY department"),
    ("group_count_no_alias", "SELECT department, COUNT(*) FROM students GROUP BY department"),
    ("group_avg", "SELECT department, AVG(age) AS avg_age FROM students GROUP BY department"),
    ("group_avg_no_alias", "SELECT department, AVG(age) FROM students GROUP BY department"),
    ("group_order", "SELECT department, COUNT(*) AS n FROM students "
                    "GROUP BY department ORDER BY n DESC"),
    ("filtered_aggregate",
     "SELECT student_id, SUM(score) FILTER (WHERE score >= 80) AS high_score_sum "
     "FROM exams GROUP BY student_id ORDER BY student_id"),
    ("group_having", "SELECT department, AVG(age) AS a FROM students GROUP BY department "
                     "HAVING AVG(age) > 20"),
    ("group_two_keys", "SELECT department, credits, COUNT(*) AS n FROM courses "
                       "GROUP BY department, credits"),
    # --- joins ---
    ("inner_join", "SELECT students.name, courses.title FROM students "
                   "JOIN courses ON students.id = courses.student_id"),
    ("left_join", "SELECT students.name, courses.title FROM students "
                  "LEFT JOIN courses ON students.id = courses.student_id"),
    ("join_where", "SELECT students.name FROM students "
                   "JOIN exams ON students.id = exams.student_id WHERE exams.score > 85"),
    ("join_aliases", "SELECT s.name, e.score FROM students AS s "
                     "JOIN exams AS e ON s.id = e.student_id"),
    # --- expressions / set operations ---
    ("arithmetic", "SELECT title, credits * 2 AS double FROM courses"),
    ("cast_text", "SELECT name, CAST(age AS TEXT) AS age_text FROM students"),
    ("cast_predicate", "SELECT name FROM students WHERE CAST(age AS TEXT) = '20'"),
    ("case_when", "SELECT name, CASE WHEN age >= 21 THEN 'adult' ELSE 'minor' END AS kind "
                  "FROM students"),
    ("union", "SELECT name FROM students UNION SELECT title FROM courses"),
    # --- second batch: shapes an examiner also writes ---
    ("aggregate_arithmetic", "SELECT MAX(score) - MIN(score) AS spread FROM exams"),
    ("group_having_bare_aggregate",
     "SELECT department, COUNT(*) AS n FROM students GROUP BY department HAVING COUNT(*) > 1"),
    ("upper_alias", "SELECT UPPER(name) AS n FROM students"),
    ("length_alias", "SELECT LENGTH(name) AS l FROM students"),
    ("length_unnamed", "SELECT LENGTH(name) FROM students"),
    ("group_count_only", "SELECT COUNT(*) FROM students GROUP BY department"),
    ("two_unnamed_aggregates", "SELECT COUNT(*), AVG(age) FROM students"),
    ("not_group", "SELECT name FROM students WHERE NOT (age > 20 AND department = 'CS')"),
    ("in_numbers", "SELECT name FROM students WHERE age IN (18, 19, 20)"),
    ("star_where_order", "SELECT * FROM students WHERE department = 'CS' ORDER BY name"),
    ("coalesce_projection",
     "SELECT name, COALESCE(email, 'none') AS contact FROM students"),
    ("alias_projection", "SELECT name AS student_name FROM students"),
    ("case_insensitive_like", "SELECT name FROM students WHERE name LIKE 'a%'"),
    ("group_coalesced_sum", "SELECT department, COALESCE(SUM(credits), 0) AS total "
                            "FROM courses GROUP BY department"),
    ("group_sum_wrapper_nulls",
     "SELECT department, SUM(bonus) + 1 AS shifted FROM students "
     "GROUP BY department ORDER BY department"),
    ("group_coalesce_nonzero_default",
     "SELECT department, COALESCE(SUM(bonus), 7) AS total FROM students "
     "GROUP BY department ORDER BY department"),
    ("order_by_selected_expression",
     "SELECT credits * 2 AS double FROM courses ORDER BY double DESC"),
    ("order_by_dropped_column", "SELECT title FROM courses ORDER BY credits DESC"),
    ("order_by_dropped_and_computed_alias",
     "SELECT title, credits * 2 AS double FROM courses "
     "ORDER BY department, double DESC"),
    ("order_by_dropped_and_function_alias",
     "SELECT UPPER(title) AS label, credits FROM courses "
     "ORDER BY id, label"),
    ("order_by_dropped_and_window_alias",
     "SELECT id, ROW_NUMBER() OVER (PARTITION BY amount "
     "ORDER BY created_at, id) AS rn FROM events "
     "ORDER BY created_at, rn"),
    ("window_dense_rank",
     "SELECT department, age, DENSE_RANK() OVER "
     "(PARTITION BY department ORDER BY age DESC) AS r FROM students"),
    ("window_running_sum",
     "SELECT id, amount, SUM(amount) OVER (ORDER BY created_at, id "
     "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS running FROM events"),
    ("window_count_partition",
     "SELECT id, COUNT(*) OVER (PARTITION BY department) AS department_size "
     "FROM students"),
    ("window_filtered_sum",
     "SELECT id, SUM(age) FILTER (WHERE age > 20) OVER "
     "(PARTITION BY department) AS older_sum FROM students"),
    ("multiple_window_functions",
     "SELECT id, ROW_NUMBER() OVER (ORDER BY age) AS rn, "
     "AVG(age) OVER (PARTITION BY department) AS department_avg FROM students"),
    ("window_lag_lead",
     "SELECT id, student_id, score, "
     "LAG(score) OVER (PARTITION BY student_id ORDER BY id) AS previous_score, "
     "LEAD(score) OVER (PARTITION BY student_id ORDER BY id) AS next_score "
     "FROM exams ORDER BY student_id, id"),
    ("window_frame_exclude_current_row",
     "SELECT id, SUM(amount) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING "
     "AND 1 FOLLOWING EXCLUDE CURRENT ROW) AS neighbors FROM events ORDER BY id"),
    ("window_inside_case",
     "SELECT id, CASE WHEN ROW_NUMBER() OVER (ORDER BY age DESC) = 1 "
     "THEN 'oldest' ELSE 'other' END AS label FROM students"),
    ("window_filtered_running_average",
     "SELECT id, AVG(score) FILTER (WHERE score >= 80) OVER "
     "(PARTITION BY student_id ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING "
     "AND CURRENT ROW) AS running_pass_avg FROM exams ORDER BY id"),
    ("order_by_compound_expression_desc",
     "SELECT title, credits FROM courses "
     "ORDER BY credits * 2 DESC, title LIMIT 3"),
    ("distinct_with_order", "SELECT DISTINCT department FROM students ORDER BY department DESC"),
    # --- combined shapes, the way an exam question tends to stack clauses ---
    ("join_group_having_order_limit",
     "SELECT s.department, COUNT(*) AS n, AVG(e.score) AS avg_score "
     "FROM students s JOIN exams e ON s.id = e.student_id "
     "GROUP BY s.department HAVING COUNT(*) > 1 ORDER BY avg_score DESC LIMIT 2"),
    ("order_by_aggregate", "SELECT department, COUNT(*) FROM students "
                           "GROUP BY department ORDER BY COUNT(*) DESC"),
    ("order_by_two_keys_limit", "SELECT name FROM students ORDER BY age DESC, name LIMIT 2"),
    # --- functions: native PRQL where an exact spelling exists ---
    ("upper", "SELECT UPPER(name) AS v FROM students"),
    ("lower", "SELECT LOWER(name) AS v FROM students"),
    ("trim", "SELECT TRIM(name) AS v FROM students"),
    ("abs", "SELECT ABS(age) AS v FROM students"),
    ("coalesce_two_args", "SELECT COALESCE(email, 'none') AS v FROM students"),
    ("nested_function", "SELECT UPPER(TRIM(name)) AS v FROM students"),
    ("length_fallback", "SELECT LENGTH(name) AS v FROM students"),
    # --- LIKE crossed with every mode it can meet: a feature tested alone passes
    #     and breaks in combination (this is what caught `sort -u` in the Nu pair) ---
    ("like_with_and", "SELECT name FROM students WHERE name LIKE 'A%' AND age > 19"),
    ("like_or", "SELECT name FROM students WHERE name LIKE 'A%' OR department = 'EE'"),
    ("like_qualified", "SELECT students.name FROM students "
                       "WHERE students.name LIKE 'A%'"),
    ("like_in_case", "SELECT CASE WHEN name LIKE 'A%' THEN 'starts-a' ELSE 'other' END AS k "
                     "FROM students"),
    ("two_likes", "SELECT name FROM students WHERE name LIKE 'A%' AND name LIKE '%a'"),
    ("like_with_in", "SELECT name FROM students WHERE name LIKE 'A%' "
                     "AND department IN ('CS', 'ME')"),
    ("like_only_pct", "SELECT name FROM students WHERE name LIKE '%'"),
    ("like_lower_case", "SELECT name FROM students WHERE name LIKE 'a%'"),
    ("not_like_contains", "SELECT name FROM students WHERE name NOT LIKE '%li%'"),
    # --- LIKE shapes with no text-function spelling, carried verbatim instead ---
    ("like_underscore", "SELECT name FROM students WHERE name LIKE 'A_b'"),
    ("like_mixed_wildcards", "SELECT name FROM students WHERE name LIKE 'A%e'"),
    ("like_inner_wildcards", "SELECT name FROM students WHERE name LIKE '%a%a%'"),
    ("not_like_mixed", "SELECT name FROM students WHERE name NOT LIKE 'A%e'"),
    # --- aggregates PRQL spells differently, carried verbatim instead ---
    ("count_column", "SELECT COUNT(email) FROM students"),
    ("count_column_grouped", "SELECT department, COUNT(email) AS n FROM students "
                             "GROUP BY department"),
    ("count_column_where", "SELECT COUNT(email) FROM students WHERE age > 19"),
    # `bonus` is NULL in every row: SQL SUM is NULL, PRQL's sum() would be 0, so
    # this is the only shape that tells the two apart. A fixture whose data has
    # no NULLs passes under either semantics and proves nothing.
    ("sum_all_null_column", "SELECT SUM(bonus) FROM students"),
    ("sum_all_null_grouped", "SELECT department, SUM(bonus) AS total FROM students "
                             "GROUP BY department"),
    ("count_column_alias", "SELECT COUNT(email) AS n FROM students"),
    # --- subqueries: scalar, IN/NOT IN, correlated, SELECT list, derived ---
    # PRQL has no subquery expression, but an s-string is copied into the
    # compiled SQL unchanged, so each of these is carried verbatim from
    # resolved parts. Every case below is executed: a wrong implementation
    # (dropped correlation, wrong inner table, flattened aggregate) prints a
    # different answer.
    ("subquery_scalar_gt",
     "SELECT name FROM students WHERE age > (SELECT AVG(age) FROM students)"),
    ("subquery_scalar_ge",
     "SELECT name FROM students WHERE age >= (SELECT AVG(age) FROM students)"),
    ("subquery_scalar_lt",
     "SELECT name FROM students WHERE age < (SELECT MAX(age) FROM students)"),
    ("subquery_scalar_eq",
     "SELECT name FROM students WHERE age = (SELECT MIN(age) FROM students)"),
    # The correlation is what a naive flatten breaks: the maximum age is
    # per-department, so only the oldest student of each department qualifies.
    ("subquery_scalar_correlated",
     "SELECT name FROM students WHERE age = "
     "(SELECT MAX(age) FROM students WHERE department = students.department)"),
    ("subquery_in",
     "SELECT name FROM students WHERE id IN "
     "(SELECT student_id FROM exams WHERE score > 85)"),
    ("subquery_not_in",
     "SELECT name FROM students WHERE id NOT IN (SELECT student_id FROM exams)"),
    # Inner table differs from the outer one: a translation that drops the
    # subquery's FROM would run against students and return other rows.
    ("subquery_in_inner_table_differs",
     "SELECT name FROM students WHERE id IN (SELECT id FROM courses)"),
    ("subquery_correlated_exists",
     "SELECT name FROM students s WHERE EXISTS "
     "(SELECT 1 FROM exams e WHERE e.student_id = s.id)"),
    ("subquery_correlated_scalar",
     "SELECT name FROM students s WHERE "
     "(SELECT COUNT(*) FROM exams e WHERE e.student_id = s.id) > 1"),
    ("subquery_select_list",
     "SELECT name, (SELECT AVG(age) FROM students) AS avg_age FROM students"),
    ("subquery_select_list_correlated",
     "SELECT name, (SELECT MAX(score) FROM exams "
     "WHERE exams.student_id = students.id) AS best FROM students"),
    ("subquery_with_other_predicate",
     "SELECT name FROM students WHERE age > (SELECT AVG(age) FROM students) "
     "AND department = 'CS'"),
    # A subquery inside HAVING: the inner aggregate must stay in the subquery,
    # not be replaced by the outer aggregate's alias (which would rewrite it).
    ("subquery_in_having",
     "SELECT department, COUNT(*) AS n FROM students GROUP BY department "
     "HAVING COUNT(*) > (SELECT COUNT(*) FROM exams WHERE score > 90)"),
    # The view names the outer table through an alias while the delivered
    # pipeline has no such name; the alias must be resolved, not leaked.
    ("subquery_aliased_outer",
     "SELECT s.name FROM students AS s WHERE s.age > "
     "(SELECT AVG(age) FROM students)"),
    ("derived_table",
     "SELECT name FROM (SELECT name, age FROM students) AS t"),
    ("derived_table_where",
     "SELECT name FROM (SELECT name, age FROM students) AS t WHERE age > 20"),
    ("derived_table_alias_projection",
     "SELECT dept FROM (SELECT department AS dept, age FROM students) AS t "
     "WHERE age > 20"),
    # --- computed grouping keys used in routine reporting ---
    ("date_bucket_count", "SELECT DATE(created_at) AS day, COUNT(*) AS n FROM events "
                           "GROUP BY DATE(created_at) ORDER BY day"),
    ("date_bucket_sum", "SELECT DATE(created_at) AS day, SUM(amount) AS total FROM events "
                         "GROUP BY DATE(created_at) ORDER BY day"),
    ("month_bucket_sum", "SELECT strftime('%Y-%m', created_at) AS month, SUM(amount) AS total "
                          "FROM events GROUP BY strftime('%Y-%m', created_at) ORDER BY month"),
]

# Shapes with no faithful PRQL delivery, with the diagnostic each one must
# explain. A vague "round-trip failed" is not good enough for a student.
REFUSALS = {
    # A derived table is carried as a table s-string only while the comparison
    # can reduce it to one SELECT; grouping/ordering/limiting inside it, a star
    # projection over it, or a non-SELECT branch keep it outside that rule.
    "derived_table_grouped": (
        "SELECT dept, n FROM (SELECT department AS dept, COUNT(*) AS n "
        "FROM students GROUP BY department) AS t WHERE n > 1",
        "Derived table equivalence is unsupported"),
    "derived_table_union": (
        "SELECT name FROM (SELECT name FROM students UNION SELECT title FROM courses) AS t",
        "must contain one plain SELECT"),
    "derived_table_star": (
        "SELECT * FROM (SELECT name FROM students) AS t",
        "Derived table equivalence is unsupported"),
    "named_window": (
        "SELECT id, ROW_NUMBER() OVER w AS rn FROM students "
        "WINDOW w AS (PARTITION BY department ORDER BY age)",
        "round-trip validation failed",
    ),
    "window_over_grouped_aggregate": (
        "SELECT department, COUNT(*) AS n, "
        "RANK() OVER (ORDER BY COUNT(*) DESC) AS r FROM students "
        "GROUP BY department ORDER BY r",
        "round-trip validation failed",
    ),
}

# A delivered PRQL artifact must not keep passing once its semantics change.
TAMPERED = [
    ("SELECT name FROM students ORDER BY email NULLS LAST",
     "email == null", "email != null"),
    ("SELECT name FROM students ORDER BY age DESC", "-age", "-name"),
    ("SELECT COUNT(*) FROM students", "count this", "count_distinct this"),
    ("SELECT AVG(score) FROM exams", "average score", "max score"),
    ("SELECT MIN(score), MAX(score) FROM exams", "min score", "max score"),
    ("SELECT MAX(score) - MIN(score) AS spread FROM exams",
     "MAX(score) - MIN(score)", "MAX(score) - MAX(score)"),
    ("SELECT name FROM students WHERE name LIKE 'A%'", "text.starts_with", "text.ends_with"),
    ("SELECT name FROM students WHERE name NOT LIKE 'A%'", "text.starts_with", "text.ends_with"),
    ("SELECT name FROM students WHERE department IN ('CS', 'EE')", "'EE'", "'ME'"),
    ("SELECT department, COUNT(*) AS n FROM students GROUP BY department",
     "count this", "count_distinct department"),
    ("SELECT department, COUNT(*) FROM students GROUP BY department ORDER BY COUNT(*) DESC",
     "-_count", "-_count_distinct"),
    # A delivered subquery must stop passing once its predicate, aggregate,
    # operator or inner table changes.
    ("SELECT name FROM students WHERE age > (SELECT AVG(age) FROM students)",
     "AVG(age)", "MAX(age)"),
    ("SELECT name FROM students WHERE age > (SELECT AVG(age) FROM students)",
     "AVG(age)", "AVG(id)"),
    ("SELECT name FROM students WHERE age > (SELECT AVG(age) FROM students)",
     "> s\"", ">= s\""),
    ("SELECT name FROM students WHERE id IN "
     "(SELECT student_id FROM exams WHERE score > 85)",
     "score > 85", "score > 95"),
    ("SELECT name FROM students WHERE id IN "
     "(SELECT student_id FROM exams WHERE score > 85)",
     "student_id FROM exams", "id FROM exams"),
    ("SELECT name FROM students WHERE id NOT IN (SELECT student_id FROM exams)",
     "NOT IN", "IN"),
    # Correlation attacks. The delivered artifact carries the RESOLVED text
    # (`e.student_id = students.id`, not the view's `s.id`), so the tamper
    # strings below must use that resolved spelling; a silent no-op match is
    # exactly how a tamper test can look green while testing nothing, so the
    # test also asserts the replacement changed the artifact.
    ("SELECT name FROM students s WHERE EXISTS "
     "(SELECT 1 FROM exams e WHERE e.student_id = s.id)",
     "e.student_id = students.id", "e.student_id != students.id"),
    ("SELECT name FROM students s WHERE EXISTS "
     "(SELECT 1 FROM exams e WHERE e.student_id = s.id)",
     "e.student_id = students.id", "e.student_id = 1"),
    ("SELECT name FROM students s WHERE EXISTS "
     "(SELECT 1 FROM exams e WHERE e.student_id = s.id)",
     "WHERE e.student_id = students.id", "WHERE 1 = 1"),
    ("SELECT name FROM students s WHERE "
     "(SELECT COUNT(*) FROM exams e WHERE e.student_id = s.id) > 1",
     "e.student_id = students.id", "1 = 1"),
    # Derived-table attacks: changed projection, changed inner table.
    ("SELECT name FROM (SELECT name, age FROM students) AS t WHERE age > 20",
     "SELECT name, age FROM students", "SELECT name FROM students"),
    ("SELECT name FROM (SELECT name, age FROM students) AS t WHERE age > 20",
     "FROM students", "FROM exams"),
]


class PrqlCourseQueries(unittest.TestCase):
    def setUp(self):
        self.adapter = PRQLAdapter()
        self.pair = _prql_pair()
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.db.executescript(DATA)

    @staticmethod
    def rows(sql, connection):
        """Normalize result rows: column labels are not part of the contract."""
        normalized = []
        for row in connection.execute(sql).fetchall():
            normalized.append(tuple(round(value, 6) if isinstance(value, float) else value
                                    for value in row))
        return normalized

    def test_course_queries_deliver_and_execute_identically(self):
        for name, sql in QUERIES:
            with self.subTest(query=name):
                result = self.pair.deliver(sql)
                self.assertTrue(result.success, (sql, result.errors))
                self.assertIn(result.metadata.get("validation"),
                              ("scoped_sql_ast", "exact_sql_ast"))
                if " OVER " in sql.upper():
                    self.assertTrue(any("visible PRQL s-strings" in warning
                                        for warning in result.warnings),
                                    result.warnings)
                compiled = prqlc.compile(result.content)
                self.assertEqual(self.rows(compiled, self.db), self.rows(sql, self.db),
                                 f"{sql}\n{result.content}\n{compiled}")

    def test_comments_survive_projection_delivery_and_repeated_cycles(self):
        sql = ("-- report owner: analytics\n"
               "SELECT name /* public display\n"
               "                    owner: data team */ FROM students\n"
               "WHERE age >= 18 -- keep all enrolled students\n"
               "ORDER BY name")
        delivered = self.pair.deliver(sql)
        self.assertTrue(delivered.success, delivered.errors)
        for text in ("report owner: analytics", "public display",
                     "owner: data team",
                     "keep all enrolled students"):
            self.assertIn(text, delivered.content)
        self.assertTrue(any("moved to the start" in warning
                            for warning in delivered.warnings))
        self.assertEqual(self.rows(prqlc.compile(delivered.content), self.db),
                         self.rows(sql, self.db))

        for _ in range(3):
            sql_view = self.pair.project(delivered.content)
            self.assertTrue(sql_view.success, sql_view.errors)
            for text in ("report owner: analytics", "public display",
                         "owner: data team",
                         "keep all enrolled students"):
                self.assertIn(text, sql_view.content)
            delivered = self.pair.deliver(sql_view.content)
            self.assertTrue(delivered.success, delivered.errors)
            for text in ("report owner: analytics", "public display",
                         "owner: data team",
                         "keep all enrolled students"):
                self.assertIn(text, delivered.content)
            self.assertEqual(self.rows(prqlc.compile(delivered.content), self.db),
                             self.rows(sql, self.db))

        prql = "# analyst note: keep this view narrow\nfrom students\nselect name"
        sql_view = self.pair.project(prql)
        self.assertTrue(sql_view.success, sql_view.errors)
        self.assertIn("-- analyst note: keep this view narrow", sql_view.content)
        returned = self.pair.deliver(sql_view.content)
        self.assertTrue(returned.success, returned.errors)
        self.assertIn("# analyst note: keep this view narrow", returned.content)

        hint = self.pair.deliver(
            "SELECT /*+ INDEX(students) */ name FROM students")
        self.assertFalse(hint.success)
        self.assertIn("optimizer and conditional comments",
                      " ".join(hint.errors))

    def test_comment_markers_inside_sql_and_prql_strings_are_not_comments(self):
        sql = "SELECT '-- text /* stays quoted */ # literal' AS note FROM students"
        delivered = self.pair.deliver(sql)
        self.assertTrue(delivered.success, delivered.errors)
        self.assertFalse(delivered.warnings)
        self.assertEqual(self.rows(prqlc.compile(delivered.content), self.db),
                         self.rows(sql, self.db))

        prql = "from students\nselect {note = '# still a string'}"
        sql_view = self.pair.project(prql)
        self.assertTrue(sql_view.success, sql_view.errors)
        self.assertFalse(any("comments were moved" in warning
                             for warning in sql_view.warnings))
        self.assertIn("# still a string", sql_view.content)

    def test_reporting_queries_survive_three_project_delivery_cycles(self):
        queries = [
            "SELECT DATE(created_at) AS day, SUM(amount) AS total FROM events "
            "GROUP BY DATE(created_at) ORDER BY day",
            "SELECT name FROM students ORDER BY email NULLS LAST, age DESC",
            "SELECT name FROM students ORDER BY email DESC NULLS FIRST, name",
            "SELECT title, credits * 2 AS double FROM courses "
            "ORDER BY department, double DESC",
            "SELECT id, ROW_NUMBER() OVER (PARTITION BY amount "
            "ORDER BY created_at, id) AS rn FROM events "
            "ORDER BY created_at, rn LIMIT 3",
            "SELECT department, age, DENSE_RANK() OVER "
            "(PARTITION BY department ORDER BY age DESC) AS r FROM students",
            "SELECT id, amount, SUM(amount) OVER (ORDER BY created_at, id "
            "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS running FROM events",
            "SELECT department, age, AVG(age) OVER (PARTITION BY department) "
            "AS dept_avg FROM students ORDER BY department, age",
            "SELECT id, student_id, score, "
            "LAG(score) OVER (PARTITION BY student_id ORDER BY id) AS previous_score, "
            "LEAD(score) OVER (PARTITION BY student_id ORDER BY id) AS next_score "
            "FROM exams ORDER BY student_id, id",
            "SELECT id, CASE WHEN ROW_NUMBER() OVER (ORDER BY age DESC) = 1 "
            "THEN 'oldest' ELSE 'other' END AS label FROM students",
        ]
        for sql in queries:
            with self.subTest(sql=sql):
                result = self.pair.deliver(sql)
                self.assertTrue(result.success, result.errors)
                for _ in range(3):
                    view = self.pair.project(result.content)
                    self.assertTrue(view.success, view.errors)
                    self.assertEqual(self.rows(view.content, self.db),
                                     self.rows(sql, self.db))
                    result = self.pair.deliver(view.content)
                    self.assertTrue(result.success, result.errors)
                    self.assertEqual(self.rows(prqlc.compile(result.content), self.db),
                                     self.rows(sql, self.db))

    def test_subqueries_are_visible_verbatim_and_survive_the_round_trip(self):
        """A delivered subquery must be visible as the SQL that will run.

        PRQL has no subquery expression, so the artifact carries it as an
        s-string. The text must survive project -> deliver (the reverse leg)
        and still return the original rows, because the subquery is the whole
        semantics of the predicate.
        """
        cases = [
            ("SELECT name FROM students WHERE age > (SELECT AVG(age) FROM students)",
             'filter age > s"(SELECT AVG(age) FROM students)"'),
            ("SELECT name FROM students WHERE id IN "
             "(SELECT student_id FROM exams WHERE score > 85)",
             'filter s"id IN (SELECT student_id FROM exams WHERE score > 85)"'),
            ("SELECT name FROM students WHERE id NOT IN (SELECT student_id FROM exams)",
             'filter s"id NOT IN (SELECT student_id FROM exams)"'),
            ("SELECT name FROM students WHERE EXISTS "
             "(SELECT 1 FROM exams WHERE exams.student_id = students.id)",
             'filter s"EXISTS(SELECT 1 FROM exams'),
            ("SELECT name FROM (SELECT name, age FROM students) AS t WHERE age > 20",
             'from s"SELECT name, age FROM students"'),
        ]
        for sql, needle in cases:
            with self.subTest(sql=sql):
                result = self.pair.deliver(sql)
                self.assertTrue(result.success, (sql, result.errors))
                self.assertIn(needle, result.content, result.content)
                compiled = prqlc.compile(result.content)
                expected = self.rows(sql, self.db)
                self.assertEqual(self.rows(compiled, self.db), expected, compiled)
                projected = self.pair.project(result.content)
                self.assertTrue(projected.success, projected.errors)
                again = self.pair.deliver(projected.content)
                self.assertTrue(again.success, again.errors)
                self.assertEqual(self.rows(prqlc.compile(again.content), self.db),
                                 expected, again.content)

    def test_subquery_text_resolves_view_aliases(self):
        """A view alias must not leak into the verbatim subquery text.

        The delivered pipeline says `from students`, so an `s"..."` that still
        mentioned the view's `s` alias would be invalid SQL (or, worse, valid
        SQL against the wrong name). Both the outer column and the correlated
        reference inside the subquery are resolved to the real table.
        """
        result = self.pair.deliver(
            "SELECT s.name FROM students AS s WHERE s.age > "
            "(SELECT AVG(age) FROM students)")
        self.assertTrue(result.success, result.errors)
        # Match the alias as a qualifier: `students.age` must not count as `s.age`.
        self.assertNotRegex(result.content, r"(?<![\w.$])s\.age\b", result.content)
        self.assertNotRegex(result.content, r"(?<![\w.$])s\.name\b", result.content)
        self.assertIn("students.age", result.content, result.content)
        self.assertEqual(
            self.rows(prqlc.compile(result.content), self.db),
            self.rows("SELECT s.name FROM students AS s WHERE s.age > "
                      "(SELECT AVG(age) FROM students)", self.db))

        correlated = self.pair.deliver(
            "SELECT s.name FROM students AS s WHERE EXISTS "
            "(SELECT 1 FROM exams AS e WHERE e.student_id = s.id)")
        self.assertTrue(correlated.success, correlated.errors)
        self.assertNotRegex(correlated.content, r"(?<![\w.$])s\.id\b",
                            correlated.content)
        self.assertIn("students.id", correlated.content, correlated.content)
        self.assertEqual(
            self.rows(prqlc.compile(correlated.content), self.db),
            self.rows("SELECT s.name FROM students AS s WHERE EXISTS "
                      "(SELECT 1 FROM exams AS e WHERE e.student_id = s.id)",
                      self.db))

    def test_unsupported_shapes_refuse_with_a_specific_reason(self):
        for name, (sql, reason) in REFUSALS.items():
            with self.subTest(query=name):
                result = self.pair.deliver(sql)
                self.assertFalse(result.success, (sql, result.content))
                self.assertIn(reason, " ".join(result.errors), result.errors)

    def test_edited_delivery_is_refused_when_semantics_change(self):
        for sql, before, after in TAMPERED:
            with self.subTest(sql=sql, replace=f"{before!r} -> {after!r}"):
                result = self.pair.deliver(sql)
                self.assertTrue(result.success, result.errors)
                # A tamper string that does not match the delivered artifact
                # would make this test pass while testing nothing, so require
                # the replacement to actually apply and show the artifact.
                self.assertIn(before, result.content,
                              f"tamper text {before!r} not in artifact {result.content!r}")
                edited = result.content.replace(before, after, 1)
                self.assertNotEqual(edited, result.content)
                check = self.adapter._validate_roundtrip(edited, sql)
                self.assertFalse(check.success,
                                 f"{edited!r} was accepted for {sql}")

    def test_subquery_reverse_leg_does_not_drift(self):
        """Project the delivered PRQL and re-deliver: the s-string must survive.

        Every expression subquery (scalar, IN/NOT IN, correlated, EXISTS,
        SELECT list, HAVING) is carried as one s-string. Projection compiles it
        to SQL and re-delivery must reproduce exactly the same artifact text --
        not merely the same rows -- or the agent's view would move under it on
        every edit cycle.
        """
        cases = [
            "SELECT name FROM students WHERE age > (SELECT AVG(age) FROM students)",
            "SELECT name FROM students WHERE id IN "
            "(SELECT student_id FROM exams WHERE score > 85)",
            "SELECT name FROM students WHERE id NOT IN (SELECT student_id FROM exams)",
            "SELECT name FROM students s WHERE EXISTS "
            "(SELECT 1 FROM exams e WHERE e.student_id = s.id)",
            "SELECT name FROM students s WHERE "
            "(SELECT COUNT(*) FROM exams e WHERE e.student_id = s.id) > 1",
            "SELECT name, (SELECT AVG(age) FROM students) AS avg_age FROM students",
            "SELECT department, COUNT(*) AS n FROM students GROUP BY department "
            "HAVING COUNT(*) > (SELECT COUNT(*) FROM exams WHERE score > 90)",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                first = self.pair.deliver(sql)
                self.assertTrue(first.success, (sql, first.errors))
                self.assertIn('s"', first.content, first.content)
                projected = self.pair.project(first.content)
                self.assertTrue(projected.success, projected.errors)
                again = self.pair.deliver(projected.content)
                self.assertTrue(again.success, again.errors)
                self.assertEqual(again.content.strip(), first.content.strip(),
                                 "the s-string subquery drifted across projection")
                self.assertEqual(
                    self.rows(prqlc.compile(again.content), self.db),
                    self.rows(sql, self.db))

    def test_derived_table_reverse_leg_is_canonicalized_to_native_prql(self):
        """A table s-string is re-rendered as native PRQL on the reverse leg.

        Unlike an expression subquery, a derived table compiled by prqlc is an
        identity CTE with no remaining trace of the s-string, and an authored
        CTE looks identical in the SQL view -- so re-delivery renders it as the
        native `let ... from ...` pipeline (which compiles back to the same
        SQL). This is a shape change, not a semantic one; the SQL view and the
        rows are stable, and this is the only subquery shape that does not
        reproduce its artifact text byte for byte.
        """
        sql = "SELECT name FROM (SELECT name, age FROM students) AS t WHERE age > 20"
        first = self.pair.deliver(sql)
        self.assertTrue(first.success, first.errors)
        self.assertIn('from s"SELECT name, age FROM students"', first.content)
        projected = self.pair.project(first.content)
        self.assertTrue(projected.success, projected.errors)
        again = self.pair.deliver(projected.content)
        self.assertTrue(again.success, again.errors)
        self.assertIn("let table_0", again.content, again.content)
        self.assertEqual(self.rows(prqlc.compile(again.content), self.db),
                         self.rows(sql, self.db))
        projected_again = self.pair.project(again.content)
        self.assertTrue(projected_again.success, projected_again.errors)
        self.assertEqual(projected_again.content.strip(), projected.content.strip(),
                         "the SQL view of a derived table must stay stable")

    def test_common_functions_use_native_prql_not_hidden_sql(self):
        """A PRQL artifact should not smuggle SQL inside an s-string.

        sqlglot parses UPPER/TRIM/ABS/COALESCE into dedicated nodes, so they
        never reach the adapter's exp.Anonymous function table; without native
        spellings they fell through to `s"UPPER(name)"`, which compiles but is
        not PRQL. Each replacement was checked to compile back to the same SQL
        tree, so the s-string remains only for functions with no exact match.
        """
        expected = {
            "SELECT UPPER(name) AS v FROM students": "text.upper",
            "SELECT LOWER(name) AS v FROM students": "text.lower",
            "SELECT TRIM(name) AS v FROM students": "text.trim",
            "SELECT ABS(age) AS v FROM students": "math.abs",
            "SELECT COALESCE(email, 'none') AS v FROM students": "??",
        }
        for sql, needle in expected.items():
            with self.subTest(sql=sql):
                result = self.pair.deliver(sql)
                self.assertTrue(result.success, (sql, result.errors))
                self.assertIn(needle, result.content, result.content)
                self.assertNotIn('s"', result.content, result.content)
                compiled = prqlc.compile(result.content)
                self.assertEqual(self.rows(compiled, self.db),
                                 self.rows(sql, self.db), compiled)

    def test_redelivering_a_projected_view_does_not_drift_the_text(self):
        """Editing the view must not silently rewrite columns that were not edited.

        An unnamed projection column (`SELECT credits * 2`) gets a generated
        name, and that branch once wrapped the expression in parentheses while
        the re-delivery of the projected view did not -- so each round trip
        changed `_expr_0 = (credits * 2)` to `_expr_0 = credits * 2`. Nothing
        about the query differed, but the artifact text moved under the agent.
        """
        for sql in ("SELECT credits * 2 FROM courses",
                    "SELECT score + 1 FROM exams",
                    "SELECT name, age > 20 FROM students",
                    "SELECT department, COUNT(*) AS n FROM students GROUP BY department"):
            with self.subTest(sql=sql):
                first = self.pair.deliver(sql)
                self.assertTrue(first.success, (sql, first.errors))
                projected = self.pair.project(first.content)
                self.assertTrue(projected.success, projected.errors)
                again = self.pair.deliver(projected.content)
                self.assertTrue(again.success, again.errors)
                self.assertEqual(again.content.strip(), first.content.strip(),
                                 f"drifted on re-delivery of {sql}")
                self.assertEqual(self.rows(prqlc.compile(again.content), self.db),
                                 self.rows(sql, self.db))

    def test_string_literals_survive_their_special_characters(self):
        """Apostrophes and backslashes are the reason a literal must be escaped.

        sqlglot hands the adapter the literal's value with SQL's doubling
        already undone, so `O''Brien` arrives as `O'Brien`. Emitted verbatim it
        terminates the PRQL string and the compiler reports "unexpected end of
        input" for a perfectly ordinary homework query about a student named
        O'Brien.
        """
        self.db.executescript(
            "CREATE TABLE names (id INTEGER, who TEXT);"
            "INSERT INTO names VALUES (1,'O''Brien'),(2,'say \"hi\"'),"
            "(3,'back\\slash'),(4,'plain');")
        for sql in ("SELECT id FROM names WHERE who = 'O''Brien'",
                    'SELECT id FROM names WHERE who = \'say "hi"\'',
                    "SELECT id FROM names WHERE who = 'back\\slash'",
                    "SELECT id FROM names WHERE who LIKE 'O''%'",
                    "SELECT COALESCE(who, 'n/a') AS v FROM names",
                    "SELECT id FROM names WHERE who IN ('O''Brien', 'plain')"):
            with self.subTest(sql=sql):
                result = self.pair.deliver(sql)
                self.assertTrue(result.success, (sql, result.errors))
                self.assertEqual(self.rows(prqlc.compile(result.content), self.db),
                                 self.rows(sql, self.db), result.content)

    def test_functions_without_an_exact_prql_spelling_stay_visible_as_sql(self):
        """LENGTH compiles to CHAR_LENGTH, so it must not be silently rewritten.

        The s-string is the honest fallback: the delivered artifact still says
        exactly what SQL will run, and the round-trip check keeps it exact.
        """
        for sql in ("SELECT LENGTH(name) AS v FROM students",
                    "SELECT SUBSTR(name, 1, 3) AS v FROM students"):
            with self.subTest(sql=sql):
                result = self.pair.deliver(sql)
                self.assertTrue(result.success, (sql, result.errors))
                self.assertIn('s"', result.content, result.content)
                self.assertEqual(self.rows(prqlc.compile(result.content), self.db),
                                 self.rows(sql, self.db))


if __name__ == "__main__":
    unittest.main()
