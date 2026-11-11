# 🤖 AI-Powered SQL Migration Agent: Hive (HQL) → BigQuery

A **master-orchestrated multi-agent system** that migrates legacy Hive queries and ETL pipelines to Google BigQuery, and **proves** each translation before accepting it.

> Generic transpilers get you most of the way, but they silently emit SQL that isn't valid BigQuery (`ARRAY_UNIQUE_AGG`, `LATERAL VIEW`, `CONCAT_WS`, `INSERT OVERWRITE … PARTITION`) or subtly changes NULL semantics. This project layers **rule-based rewrite agents, a three-gate validator and an LLM repair loop** on top of [sqlglot](https://github.com/tobymao/sqlglot). Nothing ships unless it is shown to return the same rows as the Hive source.

This is an open-source re-implementation of the approach I built at work with GitHub Copilot and internal knowledge bases. Everything here runs on public tools, and all numbers below come from this repo's own benchmark.

## 📊 Results

| Benchmark | sqlglot only | **This agent (rules + validator)** |
|---|---|---|
| Development set: 20 real-world HQL patterns | 11 / 20 (55%) | **20 / 20 (100%)** |
| **Held-out set**: 10 queries never used to design rules | 2 / 10 (20%) | **7 / 10 (70%)** |
| Silent errors (wrong SQL that would have shipped) | n/a | **0**. Every failure is caught by the validator and routed to repair or review. |

Per-query details are in [`benchmark/RESULTS.md`](benchmark/RESULTS.md). The 3 held-out failures (`unix_timestamp()`, `split()[0]`, `concat_ws` over `collect_set`) are exactly what the Claude **repair agent** and the migration wiki are for.

## 🧠 Architecture

```mermaid
flowchart TB
    O[Master orchestrator] --> S[Schema discovery agent<br/>Hive DDL → registry + BigQuery DDL]
    O --> T[Translation agent<br/>sqlglot + AST rewrite rules]
    T --> V{Validation agent}
    V -->|syntax · dialect lint · semantic equivalence| P[✅ accept]
    V -->|fail| R[Repair agent<br/>Claude + similar fixes from wiki]
    R --> V
    V -->|still failing| H[🧑‍💻 human review queue]
    O --> PL[Pipeline agent<br/>ETL script → BigQuery steps + Airflow DAG]
    V -.logs.-> W[(Migration wiki<br/>rules fired, failure patterns, verified fixes)]
    W -.context.-> R
```

| Agent | What it does |
|---|---|
| **Schema discovery** | Parses Hive `CREATE TABLE` (incl. `PARTITIONED BY`, arrays, maps) into a registry; emits BigQuery DDL with type mapping and `PARTITION BY` |
| **Translation** | sqlglot Hive → BigQuery, plus AST rewrites: `collect_set` → `ARRAY_AGG(DISTINCT … IGNORE NULLS)`, `collect_list` → `ARRAY_AGG(… IGNORE NULLS)`, `LATERAL VIEW [OUTER] explode` → `[LEFT] JOIN UNNEST`, `from_unixtime(ts, fmt)` → `FORMAT_TIMESTAMP` (Java → strftime formats), `concat_ws` → `ARRAY_TO_STRING`, `INSERT OVERWRITE … PARTITION` → `DELETE` + `INSERT`, `SET` stripping, table remapping to `project.dataset.table` |
| **Validation** | **(1)** parses as BigQuery; **(2)** lint: every function is on a BigQuery allow-list and no Hive-only syntax remains; **(3)** **semantic equivalence**: generates test data from the schema registry, runs the source HQL and the translation on DuckDB, and compares result sets (order-insensitive, arrays as sets, NULL-array ≡ empty-array as BigQuery stores them) |
| **Repair** | Sends the source, failed SQL, validator findings and similar verified fixes to **Claude** (`claude-opus-5-5`, structured JSON output). The proposal is re-validated and accepted only if all three gates pass |
| **Pipeline** | Splits a Hive ETL script, migrates each step, and generates an **Airflow DAG** of `BigQueryInsertJobOperator` tasks |
| **Migration wiki** | Persistent log of rules applied, failure signatures and verified fixes (`MIGRATION_WIKI.md`). It shows which rule to write next and gives the repair agent few-shot context |

## 🚀 Usage

```bash
pip install -r requirements.txt

python -m sqlmigrate benchmark                                   # reproduce the table above
python -m sqlmigrate migrate benchmark/schema.hql benchmark/hql out/
python -m sqlmigrate pipeline benchmark/schema.hql examples/daily_sales_etl.hql out/
# add --repair to let Claude fix failing queries (ANTHROPIC_API_KEY or `ant auth login`)
```

Example input: [`examples/daily_sales_etl.hql`](examples/daily_sales_etl.hql). Generated output: [`examples/output/`](examples/output), including the Airflow DAG.

## ✅ Tests

`pytest` runs 12 tests: schema discovery, each rewrite rule, delete+insert generation, a validator that rejects a semantically wrong translation (`SUM` → `AVG`), the held-out "no silent failures" property, and a repair loop that accepts a correct LLM fix and rejects an incorrect one (mocked client).

## ⚠️ Limitations

- Equivalence runs on DuckDB, not BigQuery. It catches rewrite-rule errors, but dialect gaps shared by both sides of the sqlglot pipeline can slip through. For production, add a BigQuery `dry_run` and a sample-data run.
- Non-deterministic functions (`unix_timestamp()`, `rand()`) can't be compared by execution and go to review.
- Dynamic partitions, UDFs/UDTFs and `TRANSFORM` scripts need manual handling.

## 🛠️ Tech stack

Python · sqlglot · DuckDB · Anthropic Claude API · Airflow (generated DAGs) · pytest · GitHub Actions
