"""Master orchestrator: schema discovery -> translation -> validation -> (repair) -> report."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import sqlglot

from .pipeline_agent import split_statements, to_airflow_dag
from .schema_agent import SchemaAgent
from .translator import TranslationAgent
from .validator import ValidationAgent
from .wiki import MigrationWiki

logging.getLogger("sqlglot").setLevel(logging.ERROR)


@dataclass
class QueryResult:
    name: str
    hql: str
    bigquery_sql: str
    rules: list[str]
    passed: bool
    semantic: str
    issues: list[str]
    detail: str
    repaired: bool = False
    baseline_passed: bool | None = None


@dataclass
class MigrationRun:
    results: list[QueryResult] = field(default_factory=list)
    ddl: list[str] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        return sum(r.passed for r in self.results) / max(len(self.results), 1)


class Orchestrator:
    def __init__(self, ddl: str, table_map: dict | None = None, dataset: str = "analytics",
                 repair_agent=None, wiki: MigrationWiki | None = None):
        self.schema = SchemaAgent()
        self.tables = self.schema.discover(ddl)
        self.translator = TranslationAgent(table_map=table_map)
        self.validator = ValidationAgent(self.schema.registry)
        self.repair, self.wiki, self.dataset = repair_agent, wiki, dataset

    def migrate_query(self, name: str, hql: str, with_baseline: bool = False) -> QueryResult:
        t = self.translator.translate(hql)
        sql = t.sql()
        rep = self.validator.validate(hql, sql)
        res = QueryResult(name, hql, sql, t.rules_applied, rep.passed, rep.semantic, rep.lint_issues, rep.detail)
        if with_baseline:
            base = ";\n".join(sqlglot.transpile(hql, read="hive", write="bigquery"))
            res.baseline_passed = self.validator.validate(hql, base).passed
        if not rep.passed and self.repair is not None:
            sig = MigrationWiki.signature(rep.lint_issues, rep.detail)
            examples = self.wiki.context_for(sig) if self.wiki else []
            for _ in range(self.repair.max_attempts):
                try:
                    fix = self.repair.propose(hql, sql, {"lint": rep.lint_issues, "semantic": rep.semantic,
                                                         "detail": rep.detail}, examples)
                except Exception as e:  # noqa: BLE001
                    res.detail += f" | repair error: {e}"; break
                rep2 = self.validator.validate(hql, fix["bigquery_sql"])
                if rep2.passed:
                    if self.wiki:
                        self.wiki.record_fix(name, sig, sql, fix["bigquery_sql"])
                    res = QueryResult(name, hql, fix["bigquery_sql"], t.rules_applied + ["llm_repair"], True,
                                      rep2.semantic, [], rep2.detail, repaired=True, baseline_passed=res.baseline_passed)
                    break
        if self.wiki:
            self.wiki.record(name, res.rules, res.passed, res.issues, res.detail)
        return res

    def migrate_dir(self, hql_dir: str | Path, with_baseline: bool = False) -> MigrationRun:
        run = MigrationRun(ddl=[self.schema.to_bigquery_ddl(t, self.dataset) for t in self.tables])
        for f in sorted(Path(hql_dir).glob("*.hql")):
            run.results.append(self.migrate_query(f.stem, f.read_text(), with_baseline))
        if self.wiki:
            self.wiki.save()
        return run

    def migrate_pipeline(self, script: str, dag_id: str) -> tuple[list[QueryResult], str]:
        results = [self.migrate_query(f"{dag_id}_step{i+1}", s + ";") for i, s in enumerate(split_statements(script))]
        dag = to_airflow_dag(dag_id, [(r.name, r.bigquery_sql) for r in results])
        return results, dag
