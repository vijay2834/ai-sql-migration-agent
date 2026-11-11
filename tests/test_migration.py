import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sqlmigrate.orchestrator import Orchestrator
from sqlmigrate.schema_agent import SchemaAgent, bq_type
from sqlmigrate.translator import TranslationAgent, java_fmt_to_strftime
from sqlmigrate.validator import ValidationAgent

ROOT = Path(__file__).resolve().parents[1] / "benchmark"
DDL = (ROOT / "schema.hql").read_text()


@pytest.fixture(scope="module")
def registry():
    s = SchemaAgent(); s.discover(DDL); return s.registry


def test_schema_discovery_and_types(registry):
    assert registry["orders"].partition_cols == {"dt": "STRING"}
    assert bq_type("ARRAY<STRING>") == "ARRAY<STRING>" and bq_type("BIGINT") == "INT64"
    assert "MAP" not in bq_type("MAP<STRING,INT>")


@pytest.mark.parametrize("hql,expected", [
    ("SELECT user_id, collect_set(item) AS s FROM orders GROUP BY user_id", "ARRAY_AGG(DISTINCT item IGNORE NULLS)"),
    ("SELECT o.id, t.tag FROM orders o LATERAL VIEW explode(o.tags) t AS tag", "CROSS JOIN UNNEST(o.tags) AS tag"),
    ("SELECT from_unixtime(ts, 'yyyy-MM-dd') AS d FROM orders", "FORMAT_TIMESTAMP('%Y-%m-%d', TIMESTAMP_SECONDS(ts))"),
    ("SELECT concat_ws('|', name, segment) AS l FROM users", "ARRAY_TO_STRING([name, segment], '|')"),
])
def test_rewrite_rules(hql, expected):
    assert expected in TranslationAgent().translate(hql).sql().replace("\n", " ")


def test_insert_overwrite_becomes_delete_insert():
    sql = TranslationAgent().translate(
        "INSERT OVERWRITE TABLE sales_daily PARTITION (dt='2024-01-01') SELECT store, sum(amt) AS total FROM sales GROUP BY store").sql()
    assert sql.startswith("DELETE FROM sales_daily") and "'2024-01-01' AS dt" in sql and "OVERWRITE" not in sql


def test_java_format_conversion():
    assert java_fmt_to_strftime("yyyy-MM-dd HH:mm:ss") == "%Y-%m-%d %H:%M:%S"


def test_validator_rejects_semantically_wrong_translation(registry):
    v = ValidationAgent(registry)
    hql = "SELECT city, sum(amount) AS rev FROM orders GROUP BY city"
    assert v.validate(hql, "SELECT city, SUM(amount) AS rev FROM orders GROUP BY city").passed
    bad = v.validate(hql, "SELECT city, AVG(amount) AS rev FROM orders GROUP BY city")
    assert not bad.passed and bad.semantic == "mismatch"


def test_validator_flags_hive_leftovers(registry):
    rep = ValidationAgent(registry).validate("SELECT 1", "SELECT o.id FROM orders o LATERAL VIEW EXPLODE(o.tags) t AS tag")
    assert not rep.passed


def test_benchmark_dev_set_all_pass():
    run = Orchestrator(DDL).migrate_dir(ROOT / "hql")
    assert run.pass_rate == 1.0


def test_heldout_no_silent_failures():
    """Every held-out query either validates or is flagged; none is silently wrong."""
    run = Orchestrator(DDL).migrate_dir(ROOT / "heldout")
    assert run.pass_rate >= 0.7
    for r in run.results:
        if not r.passed:
            assert r.issues or r.semantic in ("mismatch", "error")


class FakeClaude:
    def __init__(self, sql): self.sql, self.calls = sql, 0; self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._c))
    def _c(self, **kw):
        self.calls += 1
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps({"bigquery_sql": self.sql, "explanation": "x"}))])


def test_repair_accepted_only_if_validated():
    from sqlmigrate.repair_agent import RepairAgent
    hql = (ROOT / "heldout" / "h06_split_index.hql").read_text()
    assert not Orchestrator(DDL).migrate_query("h06", hql).passed       # rules alone fail here
    good = RepairAgent(client=FakeClaude("SELECT SPLIT(page_url, '?')[OFFSET(0)] AS path, COUNT(*) AS n FROM events GROUP BY 1"))
    r = Orchestrator(DDL, repair_agent=good).migrate_query("h06", hql)
    assert r.passed and r.repaired
    wrong = RepairAgent(client=FakeClaude("SELECT page_url AS path, COUNT(*) AS n FROM events GROUP BY page_url"))
    r2 = Orchestrator(DDL, repair_agent=wrong).migrate_query("h06", hql)
    assert not r2.passed and not r2.repaired
