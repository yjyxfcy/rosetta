"""Sales database schema (shared by every condition).

SQL and PRQL conditions see the same physical tables; only the *language
documentation* they are given differs.  The schema markdown below is what
an agent sees in its prompt.
"""
from __future__ import annotations

# table -> list of (column, type)
TABLES: dict[str, list[tuple[str, str]]] = {
    "categories": [
        ("category_id", "INTEGER"),
        ("name", "TEXT"),
    ],
    "customers": [
        ("customer_id", "INTEGER"),
        ("name", "TEXT"),
        ("email", "TEXT"),
        ("city", "TEXT"),
        ("created_at", "TEXT"),
    ],
    "orders": [
        ("order_id", "INTEGER"),
        ("customer_id", "INTEGER"),
        ("order_date", "TEXT"),
        ("status", "TEXT"),
        ("total_amount", "REAL"),
    ],
    "order_items": [
        ("order_item_id", "INTEGER"),
        ("order_id", "INTEGER"),
        ("product_id", "INTEGER"),
        ("quantity", "INTEGER"),
        ("unit_price", "REAL"),
    ],
    "products": [
        ("product_id", "INTEGER"),
        ("name", "TEXT"),
        ("price", "REAL"),
        ("category_id", "INTEGER"),
        ("stock", "INTEGER"),
    ],
}

# Foreign-key edges for the prompt (table, column) -> (target table, column)
FOREIGN_KEYS: list[tuple[tuple[str, str], tuple[str, str]]] = [
    (("orders", "customer_id"), ("customers", "customer_id")),
    (("order_items", "order_id"), ("orders", "order_id")),
    (("order_items", "product_id"), ("products", "product_id")),
    (("products", "category_id"), ("categories", "category_id")),
]


def schema_md() -> str:
    """Render the schema as the markdown block embedded in agent prompts."""
    lines = ["DATABASE SCHEMA", "==============="]
    for name, cols in TABLES.items():
        lines.append(f"\nTable {name}")
        for col, typ in cols:
            lines.append(f"  - {col} : {typ}")
    lines.append("\nForeign keys:")
    for (t, c), (rt, rc) in FOREIGN_KEYS:
        lines.append(f"  - {t}.{c} -> {rt}.{rc}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(schema_md())