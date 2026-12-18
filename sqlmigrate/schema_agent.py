"""Schema discovery agent: parses Hive DDL into a schema registry and emits BigQuery DDL."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

HIVE_TO_BQ = {
    "TINYINT": "INT64", "SMALLINT": "INT64", "INT": "INT64", "BIGINT": "INT64",
    "FLOAT": "FLOAT64", "DOUBLE": "FLOAT64", "DECIMAL": "NUMERIC", "BOOLEAN": "BOOL",
    "STRING": "STRING", "VARCHAR": "STRING", "CHAR": "STRING", "BINARY": "BYTES",
    "DATE": "DATE", "TIMESTAMP": "TIMESTAMP",
}


@dataclass
class Table:
    name: str
    columns: dict[str, str]                       # column -> hive type (upper)
    partition_cols: dict[str, str] = field(default_factory=dict)

    @property
    def all_columns(self) -> dict[str, str]:
        return {**self.columns, **self.partition_cols}


def bq_type(hive_type: str) -> str:
    t = hive_type.upper().strip()
    m = re.fullmatch(r"ARRAY<(.+)>", t)
    if m:
        return f"ARRAY<{bq_type(m.group(1))}>"
    m = re.fullmatch(r"MAP<(.+),(.+)>", t)
    if m:  # BigQuery has no MAP type: model it as repeated key/value structs
        return f"ARRAY<STRUCT<key {bq_type(m.group(1))}, value {bq_type(m.group(2))}>>"
    base = re.sub(r"\(.*\)", "", t)
    return HIVE_TO_BQ.get(base, "STRING")


class SchemaAgent:
    name = "schema_agent"

    def __init__(self):
        self.registry: dict[str, Table] = {}

    def discover(self, ddl_sql: str) -> list[Table]:
        found = []
        for stmt in sqlglot.parse(ddl_sql, read="hive"):
            if not isinstance(stmt, exp.Create) or stmt.kind != "TABLE":
                continue
            schema = stmt.this
            name = schema.this.sql(dialect="hive") if isinstance(schema, exp.Schema) else schema.sql(dialect="hive")
            cols = {c.name: c.args["kind"].sql(dialect="hive").upper()
                    for c in schema.expressions if isinstance(c, exp.ColumnDef)}
            parts = {}
            props = stmt.args.get("properties")
            if props:
                for p in props.expressions:
                    if isinstance(p, exp.PartitionedByProperty):
                        for c in p.this.expressions:
                            if isinstance(c, exp.ColumnDef):
                                parts[c.name] = c.args["kind"].sql(dialect="hive").upper()
            t = Table(name, cols, parts)
            self.registry[name.lower()] = t
            found.append(t)
        return found

    def to_bigquery_ddl(self, t: Table, dataset: str) -> str:
        cols = ",\n  ".join(f"`{c}` {bq_type(ty)}" for c, ty in t.all_columns.items())
        ddl = f"CREATE TABLE IF NOT EXISTS `{dataset}.{t.name.split('.')[-1]}` (\n  {cols}\n)"
        if t.partition_cols:
            pcol, ptype = next(iter(t.partition_cols.items()))
            # Hive string partitions like dt='2024-01-01' become DATE partitions in BigQuery
            part_expr = f'PARSE_DATE("%Y-%m-%d", {pcol})' if ptype == "STRING" else pcol
            ddl += f"\nPARTITION BY {part_expr}"
        return ddl + ";"
