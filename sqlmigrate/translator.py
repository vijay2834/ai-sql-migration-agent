"""Translation agent: sqlglot transpilation plus AST rewrite rules for Hive idioms
that the generic transpiler gets wrong or leaves untranslated for BigQuery."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

JAVA_TO_STRFTIME = [("yyyy", "%Y"), ("yy", "%y"), ("MM", "%m"), ("dd", "%d"), ("HH", "%H"),
                    ("mm", "%M"), ("ss", "%S"), ("SSS", "%E3S")]
FROM_UNIXTIME_RE = re.compile(r"from_unixtime\(\s*([^,()]+(?:\([^()]*\))?)\s*,\s*'([^']*)'\s*\)", re.I)
FROM_UNIXTIME_1ARG_RE = re.compile(r"from_unixtime\(\s*([^,()]+(?:\([^()]*\))?)\s*\)", re.I)


def java_fmt_to_strftime(fmt: str) -> str:
    out, i = "", 0
    while i < len(fmt):
        for j, s in JAVA_TO_STRFTIME:
            if fmt.startswith(j, i):
                out += s; i += len(j); break
        else:
            out += fmt[i]; i += 1
    return out


@dataclass
class Translation:
    source: str
    statements: list[exp.Expression]
    rules_applied: list[str] = field(default_factory=list)

    def sql(self, dialect: str = "bigquery") -> str:
        return ";\n".join(s.sql(dialect=dialect, pretty=True) for s in self.statements) + ";"


class TranslationAgent:
    name = "translation_agent"

    def __init__(self, table_map: dict[str, str] | None = None, use_rules: bool = True, target: str = "bigquery"):
        """target="bigquery" emits BigQuery idioms; target="oracle" keeps Hive semantics in a
        dialect-neutral AST so the *source* query can be executed on DuckDB for equivalence tests."""
        self.table_map = {k.lower(): v for k, v in (table_map or {}).items()}
        self.use_rules = use_rules
        self.target = target

    # ---------- pre-parse rewrites (things sqlglot's Hive parser mangles) ----------
    def _preparse(self, hql: str, applied: list[str]) -> str:
        if not self.use_rules:
            return hql

        def two(m):
            applied.append("from_unixtime_format")
            return f"__FMT_TS__({m.group(1)}, '{java_fmt_to_strftime(m.group(2))}')"
        hql = FROM_UNIXTIME_RE.sub(two, hql)

        def one(m):
            applied.append("from_unixtime_default")
            return f"__FMT_TS__({m.group(1)}, '%Y-%m-%d %H:%M:%S')"
        return FROM_UNIXTIME_1ARG_RE.sub(one, hql)

    # ---------- AST rewrites ----------
    def _rewrite(self, node: exp.Expression, applied: list[str]) -> exp.Expression:
        if isinstance(node, exp.Anonymous) and node.name.upper() == "__FMT_TS__":
            x, fmt = node.expressions
            if self.target == "bigquery":
                return exp.Anonymous(this="FORMAT_TIMESTAMP", expressions=[fmt, exp.Anonymous(this="TIMESTAMP_SECONDS", expressions=[x])])
            return exp.TimeToStr(this=exp.UnixToTime(this=x), format=fmt)
        if not self.use_rules:
            return node
        if isinstance(node, exp.ArrayUniqueAgg):          # collect_set: distinct, NULLs dropped
            applied.append("collect_set->array_agg_distinct_ignore_nulls")
            return exp.IgnoreNulls(this=exp.ArrayAgg(this=exp.Distinct(expressions=[node.this])))
        if isinstance(node, exp.ArrayAgg) and node.args.get("nulls_excluded") and not isinstance(node.parent, exp.IgnoreNulls):
            applied.append("collect_list->array_agg_ignore_nulls")   # BigQuery has no aggregate FILTER clause
            return exp.IgnoreNulls(this=exp.ArrayAgg(this=node.this))
        if isinstance(node, exp.ConcatWs):                # concat_ws(sep, a, b) -> ARRAY_TO_STRING([a, b], sep)
            applied.append("concat_ws->array_to_string")
            sep, *parts = node.expressions
            if len(parts) == 1 and not isinstance(parts[0], exp.Literal):
                arr = parts[0]                            # concat_ws(sep, array_col)
            else:
                arr = exp.Array(expressions=parts)
            # Hive returns '' when every part is NULL; COALESCE keeps that explicit on every engine
            return exp.Coalesce(this=exp.Anonymous(this="ARRAY_TO_STRING", expressions=[arr, sep]),
                                expressions=[exp.Literal.string("")])
        if isinstance(node, exp.Table) and self.table_map:
            key = node.sql(dialect="hive").split(" ")[0].lower()
            if key in self.table_map:
                applied.append("table_mapping")
                new = sqlglot.parse_one(self.table_map[key], read="bigquery", into=exp.Table)
                new.set("alias", node.args.get("alias"))
                new.set("partition", node.args.get("partition"))
                return new
        return node

    def _lateral_views(self, select: exp.Select, applied: list[str]) -> None:
        """LATERAL VIEW [OUTER] explode(arr) t AS col  ->  [LEFT] JOIN UNNEST(arr) AS col"""
        for lat in list(select.args.get("laterals") or []):
            if not (lat.args.get("view") and isinstance(lat.this, exp.Explode)):
                continue
            arr = lat.this.this
            alias = lat.args["alias"]
            col = alias.columns[0] if alias.columns else alias.this
            tbl_alias = alias.this.name if alias.columns else None
            unnest = exp.Unnest(expressions=[arr.copy()], alias=exp.TableAlias(columns=[col.copy()]))
            select.append("joins", exp.Join(this=unnest, side="LEFT" if lat.args.get("outer") else None,
                                            kind=None if lat.args.get("outer") else "CROSS",
                                            on=exp.true() if lat.args.get("outer") else None))
            lat.pop()
            if tbl_alias:  # t.tag -> tag (UNNEST alias is the column itself)
                for c in select.find_all(exp.Column):
                    if c.table == tbl_alias and c.name == col.name:
                        c.set("table", None)
            applied.append("lateral_view_explode->unnest")

    def _oracle_lateral(self, select: exp.Select) -> None:
        """Hive semantics written independently of the translation rule (for the equivalence oracle):
        explode() drops rows with NULL/empty arrays; OUTER keeps them with a single NULL element."""
        for lat in list(select.args.get("laterals") or []):
            if not (lat.args.get("view") and isinstance(lat.this, exp.Explode)):
                continue
            arr = lat.this.this.sql(dialect="duckdb")
            alias = lat.args["alias"]
            tname = alias.this.name if alias.args.get("this") else "_lv"
            col = (alias.columns[0] if alias.columns else alias.this).name
            src = (f"CASE WHEN {arr} IS NULL OR len({arr}) = 0 THEN [NULL] ELSE {arr} END"
                   if lat.args.get("outer") else arr)
            select.append("joins", sqlglot.parse_one(f"SELECT 1 FROM x CROSS JOIN UNNEST({src}) AS {tname}({col})",
                                                     read="duckdb").args["joins"][0])
            lat.pop()

    def _insert_overwrite(self, stmt: exp.Insert, applied: list[str]) -> list[exp.Expression]:
        """INSERT OVERWRITE TABLE t PARTITION (p='v') SELECT ...
           -> DELETE FROM t WHERE p='v'; INSERT INTO t SELECT ..., 'v' AS p"""
        tbl = stmt.this
        part = tbl.args.get("partition")
        if not stmt.args.get("overwrite"):
            return [stmt]
        applied.append("insert_overwrite->delete_insert")
        target = tbl.copy(); target.set("partition", None)
        select = stmt.expression.copy()
        if part:
            conds, extra = [], []
            for eq in part.expressions:
                if isinstance(eq, exp.EQ):            # static partition
                    conds.append(eq.copy())
                    extra.append(exp.alias_(eq.expression.copy(), eq.this.name))
            delete = exp.Delete(this=target.copy(), where=exp.Where(this=exp.and_(*conds)) if conds else exp.Where(this=exp.true()))
            select.set("expressions", select.expressions + extra)
        else:
            delete = exp.Delete(this=target.copy(), where=exp.Where(this=exp.true()))
        insert = exp.Insert(this=target, expression=select)
        return [delete, insert]

    def translate(self, hql: str) -> Translation:
        applied: list[str] = []
        text = self._preparse(hql, applied)
        text = re.sub(r"^\s*(SET|ADD JAR|USE)\b[^;]*;?", "", text, flags=re.I | re.M)  # session settings
        out: list[exp.Expression] = []
        for stmt in sqlglot.parse(text, read="hive"):
            if stmt is None:
                continue
            stmt = stmt.transform(lambda n: self._rewrite(n, applied))
            if self.target == "oracle":
                for sel in list(stmt.find_all(exp.Select)):
                    self._oracle_lateral(sel)
            if self.use_rules:
                for sel in list(stmt.find_all(exp.Select)):
                    self._lateral_views(sel, applied)
                if isinstance(stmt, exp.Insert):
                    out.extend(self._insert_overwrite(stmt, applied)); continue
            out.append(stmt)
        return Translation(hql, out, sorted(set(applied)))
