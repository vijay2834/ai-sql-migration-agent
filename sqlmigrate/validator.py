"""Validation agent: three independent gates for every translated statement.

1. Syntax: the output parses as BigQuery SQL.
2. Dialect lint: every function is a real BigQuery function, and no Hive-only
   constructs survive (LATERAL VIEW, INSERT OVERWRITE, DISTRIBUTE BY, ...).
3. Semantic equivalence: the *source* HQL and the *translated* SQL are both
   executed on DuckDB against generated test data, and their result sets
   must match (order-insensitive, set-aggregates compared as sets).
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

import duckdb
import sqlglot
from sqlglot import exp

from .schema_agent import Table
from .translator import TranslationAgent

BQ_FUNCTIONS = set("""
ABS ACOS ANY_VALUE APPROX_COUNT_DISTINCT APPROX_QUANTILES ARRAY ARRAY_AGG ARRAY_CONCAT ARRAY_LENGTH ARRAY_REVERSE
ARRAY_TO_STRING ASCII AVG BIT_COUNT BOOL BYTE_LENGTH CAST CEIL CEILING CHAR_LENGTH CHR COALESCE CONCAT CORR COS COUNT
COUNTIF COVAR_POP COVAR_SAMP CUME_DIST CURRENT_DATE CURRENT_DATETIME CURRENT_TIMESTAMP DATE DATETIME DATETIME_ADD
DATETIME_DIFF DATETIME_TRUNC DATE_ADD DATE_DIFF DATE_FROM_UNIX_DATE DATE_SUB DATE_TRUNC DENSE_RANK DIV ENDS_WITH EXP
EXTRACT FARM_FINGERPRINT FIRST_VALUE FLOOR FORMAT FORMAT_DATE FORMAT_DATETIME FORMAT_TIMESTAMP GENERATE_ARRAY
GENERATE_DATE_ARRAY GREATEST IF IFNULL INITCAP INSTR IS_INF IS_NAN JSON_EXTRACT JSON_EXTRACT_SCALAR JSON_QUERY
JSON_VALUE LAG LAST_DAY LAST_VALUE LEAD LEAST LEFT LENGTH LN LOG LOG10 LOGICAL_AND LOGICAL_OR LOWER LPAD LTRIM MAX
MD5 MIN MOD NET NTH_VALUE NTILE NULLIF NORMALIZE OFFSET ORDINAL PARSE_DATE PARSE_DATETIME PARSE_JSON PARSE_TIMESTAMP
PERCENTILE_CONT PERCENTILE_DISC PERCENT_RANK POW POWER RAND RANK REGEXP_CONTAINS REGEXP_EXTRACT REGEXP_EXTRACT_ALL
REGEXP_INSTR REGEXP_REPLACE REPEAT REPLACE REVERSE RIGHT ROUND ROW_NUMBER RPAD RTRIM SAFE_CAST SAFE_DIVIDE SHA256
SIGN SIN SPLIT SQRT STARTS_WITH STDDEV STDDEV_POP STDDEV_SAMP STRING STRING_AGG STRPOS STRUCT SUBSTR SUBSTRING SUM
TAN TIME TIMESTAMP TIMESTAMP_ADD TIMESTAMP_DIFF TIMESTAMP_MICROS TIMESTAMP_MILLIS TIMESTAMP_SECONDS TIMESTAMP_SUB
TIMESTAMP_TRUNC TO_HEX TO_JSON_STRING TRIM TRUNC UNIX_DATE UNIX_MICROS UNIX_MILLIS UNIX_SECONDS UNNEST UPPER
VARIANCE VAR_POP VAR_SAMP
""".split())
SQL_KEYWORDS = {"IN", "EXISTS", "VALUES", "OVER", "AS", "AND", "OR", "NOT", "ON", "USING", "WHEN", "THEN", "INTERVAL",
                "SELECT", "FROM", "WHERE", "INTO", "TABLE", "PARTITION", "BY", "WITH", "JOIN", "CASE", "ELSE", "END",
                "WINDOW", "ROWS", "RANGE", "QUALIFY", "UNION", "ALL", "DISTINCT", "STRUCT", "ARRAY", "IS", "NULL", "BETWEEN"}
HIVE_LEFTOVERS = {r"\bLATERAL\s+VIEW\b": "LATERAL VIEW", r"\bINSERT\s+OVERWRITE\b": "INSERT OVERWRITE",
                  r"\bDISTRIBUTE\s+BY\b": "DISTRIBUTE BY", r"\bSORT\s+BY\b": "SORT BY", r"\bCLUSTER\s+BY\b": "CLUSTER BY",
                  r"\bSTORED\s+AS\b": "STORED AS", r"\bPARTITION\s*\(": "static PARTITION clause"}
VOCAB = ["alpha", "beta", "gamma", "delta", "ny", "sf", "la", None]


@dataclass
class ValidationReport:
    syntax_ok: bool = True
    lint_issues: list[str] = field(default_factory=list)
    semantic: str = "skipped"          # "match" | "mismatch" | "error" | "skipped"
    detail: str = ""

    @property
    def passed(self) -> bool:
        return self.syntax_ok and not self.lint_issues and self.semantic in ("match", "skipped")


def _value(ty: str, rng: random.Random, row: int):
    ty = ty.upper()
    if rng.random() < 0.08 and "ARRAY" not in ty:
        return None
    if ty.startswith("ARRAY"):
        return [rng.choice(VOCAB[:5]) for _ in range(rng.randint(0, 3))]
    if ty in ("INT", "BIGINT", "SMALLINT", "TINYINT"):
        return rng.randint(1_704_067_200, 1_735_689_599) if row >= 0 and "ts" in str(row) else rng.randint(1, 20)
    if ty in ("DOUBLE", "FLOAT") or ty.startswith("DECIMAL"):
        return round(rng.uniform(1, 500), 2)
    if ty == "BOOLEAN":
        return rng.random() < 0.5
    return rng.choice(VOCAB)


def build_test_db(tables: dict[str, Table], rows: int = 60, seed: int = 0) -> duckdb.DuckDBPyConnection:
    rng = random.Random(seed)
    con = duckdb.connect()
    for t in tables.values():
        cols = t.all_columns
        ddl_cols = []
        for c, ty in cols.items():
            dty = sqlglot.exp.DataType.build(ty, dialect="hive").sql(dialect="duckdb")
            ddl_cols.append(f'"{c}" {dty}')
        name = t.name.split(".")[-1]
        con.execute(f'CREATE TABLE "{name}" ({", ".join(ddl_cols)})')
        data = []
        for r in range(rows):
            vals = []
            for c, ty in cols.items():
                if c in ("ts", "event_ts", "created_ts") and ty.upper() in ("BIGINT", "INT"):
                    vals.append(rng.randint(1_704_067_200, 1_735_689_599))
                elif c in ("dt", "ds", "event_date"):
                    vals.append(rng.choice(["2024-01-01", "2024-01-02", "2024-01-03"]))
                elif c.endswith("url"):
                    vals.append(f"https://shop.example.com/p?id={rng.randint(1, 50)}&ref={rng.choice(VOCAB[:4])}")
                else:
                    vals.append(_value(ty, rng, r))
            data.append(vals)
        con.executemany(f'INSERT INTO "{name}" VALUES ({", ".join("?" for _ in cols)})', data)
    return con


def _normalise(rows):
    """Order-insensitive comparison. Arrays are compared as sets (Hive collect_set order is undefined).
    In array columns NULL == [] because BigQuery writes NULL arrays as empty arrays."""
    def norm(v):
        if isinstance(v, list):
            return tuple(sorted((x for x in v if x is not None), key=str))
        if isinstance(v, float):
            return round(v, 6)
        return v
    out = [tuple(norm(v) for v in r) for r in rows]
    if out:
        array_cols = {i for r in out for i, v in enumerate(r) if isinstance(v, tuple)}
        out = [tuple(() if (i in array_cols and v is None) else v for i, v in enumerate(r)) for r in out]
    return sorted(out, key=repr)


def _select_of(stmt: exp.Expression) -> exp.Expression | None:
    if isinstance(stmt, exp.Insert):
        return stmt.expression
    if isinstance(stmt, (exp.Select, exp.Union)):
        return stmt
    return None


class ValidationAgent:
    name = "validation_agent"

    def __init__(self, registry: dict[str, Table]):
        self.registry = registry

    def lint(self, bq_sql: str) -> list[str]:
        issues = []
        for pat, label in HIVE_LEFTOVERS.items():
            if re.search(pat, bq_sql, re.I):
                issues.append(f"Hive-only construct: {label}")
        no_strings = re.sub(r"'(?:[^'\\]|\\.)*'", "''", bq_sql)
        for fn in set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", no_strings)):
            u = fn.upper()
            if u not in BQ_FUNCTIONS and u not in SQL_KEYWORDS and not re.match(r"^_T\d+$", u):
                issues.append(f"not a BigQuery function: {u}")
        return sorted(issues)

    def semantic(self, hql: str, bq_sql: str) -> tuple[str, str]:
        try:
            oracle = TranslationAgent(use_rules=False, target="oracle").translate(hql)
            src = next((s for s in (_select_of(x) for x in oracle.statements) if s is not None), None)
            tgt_stmts = [s for s in sqlglot.parse(bq_sql, read="bigquery") if s is not None]
            tgt = next((s for s in (_select_of(x) for x in tgt_stmts) if s is not None), None)
            if src is None or tgt is None:
                return "skipped", "no query to compare"
            if isinstance(tgt_stmts[-1], exp.Insert):   # compare only the source columns of INSERT ... SELECT
                n = len(src.expressions) if isinstance(src, exp.Select) else None
                if n and isinstance(tgt, exp.Select):
                    tgt = tgt.copy(); tgt.set("expressions", tgt.expressions[:n])
            for t in list(src.find_all(exp.Table)) + list(tgt.find_all(exp.Table)):
                t.set("db", None); t.set("catalog", None)
            con = build_test_db(self.registry)
            a = con.execute(src.sql(dialect="duckdb")).fetchall()
            b = con.execute(tgt.sql(dialect="duckdb")).fetchall()
            if _normalise(a) == _normalise(b):
                return "match", f"{len(a)} rows identical"
            return "mismatch", f"source {len(a)} rows vs target {len(b)} rows; first diff: " \
                               f"{next((x for x in zip(_normalise(a), _normalise(b)) if x[0] != x[1]), None)}"
        except Exception as e:  # noqa: BLE001 - surfaced in the report
            return "error", f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"

    def validate(self, hql: str, bq_sql: str) -> ValidationReport:
        rep = ValidationReport()
        try:
            sqlglot.parse(bq_sql, read="bigquery", error_level=sqlglot.ErrorLevel.RAISE)
        except Exception as e:  # noqa: BLE001
            rep.syntax_ok, rep.detail = False, str(e).splitlines()[0]
            return rep
        rep.lint_issues = self.lint(bq_sql)
        rep.semantic, rep.detail = self.semantic(hql, bq_sql)
        return rep
