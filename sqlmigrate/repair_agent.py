"""Repair agent: when validation fails, ask Claude for a corrected BigQuery query.

The model sees the source HQL, the failed translation, the validator's findings
and similar verified fixes from the migration wiki. Its answer goes back through
the *same* validator; nothing is accepted unless it passes.
"""
from __future__ import annotations

import json

SCHEMA = {
    "type": "object",
    "properties": {"bigquery_sql": {"type": "string"}, "explanation": {"type": "string"}},
    "required": ["bigquery_sql", "explanation"],
    "additionalProperties": False,
}
SYSTEM = """You migrate Apache Hive (HQL) queries to Google BigQuery Standard SQL.
Return a single BigQuery statement (or a DELETE+INSERT pair separated by ';' for INSERT OVERWRITE)
that is semantically identical to the Hive source, including NULL handling and array semantics.
Use only documented BigQuery functions. Keep table and column names unchanged."""


class RepairAgent:
    name = "repair_agent"

    def __init__(self, client=None, model: str = "claude-opus-5-5", max_attempts: int = 2):
        import anthropic
        self.client = client or anthropic.Anthropic()
        self.model, self.max_attempts = model, max_attempts

    def propose(self, hql: str, failed_sql: str, findings: dict, examples: list[dict]) -> dict:
        prompt = {"hive_source": hql, "failed_bigquery_translation": failed_sql,
                  "validator_findings": findings, "similar_verified_fixes": examples}
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            thinking={"type": "adaptive"},
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM,
            messages=[{"role": "user", "content": json.dumps(prompt, indent=2)}],
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("model declined the request")
        return json.loads(next(b.text for b in response.content if b.type == "text"))
