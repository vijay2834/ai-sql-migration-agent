"""CLI.

  python -m sqlmigrate benchmark                       # rules vs raw-sqlglot on both benchmark sets
  python -m sqlmigrate migrate DDL.hql QUERY_DIR OUT   # migrate a directory of .hql files
  python -m sqlmigrate pipeline DDL.hql ETL.hql OUT    # migrate an ETL script to SQL + Airflow DAG
  add --repair to let Claude fix queries that fail validation (needs ANTHROPIC_API_KEY)
"""
import argparse
import json
from pathlib import Path

from .orchestrator import Orchestrator
from .wiki import MigrationWiki


def _repair(flag):
    if not flag:
        return None
    from .repair_agent import RepairAgent
    return RepairAgent()


def _table(run, baseline=True):
    rows = ["| Query | sqlglot only | Agent | Rules applied |", "|---|---|---|---|"]
    for r in run.results:
        rows.append(f"| `{r.name}` | {'✅' if r.baseline_passed else '❌'} | {'✅' if r.passed else '❌ ' + (r.issues[0] if r.issues else r.semantic)} | "
                    f"{', '.join(r.rules) or '-'} |")
    return "\n".join(rows)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("benchmark"); b.add_argument("--repair", action="store_true")
    m = sub.add_parser("migrate"); m.add_argument("ddl"); m.add_argument("queries"); m.add_argument("out"); m.add_argument("--repair", action="store_true")
    p = sub.add_parser("pipeline"); p.add_argument("ddl"); p.add_argument("script"); p.add_argument("out"); p.add_argument("--repair", action="store_true")
    a = ap.parse_args()

    if a.cmd == "benchmark":
        root = Path(__file__).resolve().parents[1] / "benchmark"
        ddl = (root / "schema.hql").read_text()
        md = ["# Benchmark results", "",
              "Pass = parses as BigQuery, uses only BigQuery functions and constructs, and returns the same "
              "result set as the Hive source on generated test data (both executed on DuckDB).", ""]
        summary = {}
        for split in ("hql", "heldout"):
            run = Orchestrator(ddl, repair_agent=_repair(a.repair)).migrate_dir(root / split, with_baseline=True)
            base = sum(r.baseline_passed for r in run.results)
            n = len(run.results); ok = sum(r.passed for r in run.results)
            silent = sum(1 for r in run.results if not r.passed and r.semantic == "match" and not r.issues)
            label = "Development set (rules written against these)" if split == "hql" else "Held-out set (never used for rule design)"
            summary[split] = {"n": n, "sqlglot_only": base, "agent": ok}
            md += [f"## {label}", "", f"**sqlglot only: {base}/{n} ({base/n:.0%}) · agent: {ok}/{n} ({ok/n:.0%})**", "", _table(run), ""]
            print(f"{split:8s} sqlglot-only {base}/{n}  agent {ok}/{n}")
        (root / "RESULTS.md").write_text("\n".join(md))
        (root / "results.json").write_text(json.dumps(summary, indent=2))
        print("wrote", root / "RESULTS.md")
        return

    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    wiki = MigrationWiki(out / "migration_wiki.json")
    orch = Orchestrator(Path(a.ddl).read_text(), repair_agent=_repair(a.repair), wiki=wiki)
    if a.cmd == "migrate":
        run = orch.migrate_dir(a.queries)
        (out / "ddl.sql").write_text("\n\n".join(run.ddl))
        for r in run.results:
            (out / f"{r.name}.sql").write_text(r.bigquery_sql + "\n")
        (out / "report.md").write_text(f"# Migration report\n\nPass rate: {run.pass_rate:.0%}\n\n" + _table(run))
        print(f"{sum(r.passed for r in run.results)}/{len(run.results)} queries validated -> {out}")
    else:
        results, dag = orch.migrate_pipeline(Path(a.script).read_text(), Path(a.script).stem)
        (out / f"{Path(a.script).stem}_dag.py").write_text(dag)
        for r in results:
            (out / f"{r.name}.sql").write_text(r.bigquery_sql + "\n")
        wiki.save()
        print(f"{sum(r.passed for r in results)}/{len(results)} steps validated; DAG -> {out}")


if __name__ == "__main__":
    main()
