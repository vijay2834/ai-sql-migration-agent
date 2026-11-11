"""Migration wiki: a persistent log of what each run learned.

Every translation records which rules fired and every validation failure is
logged with its error signature. The repair agent reads the wiki as context,
and humans read `MIGRATION_WIKI.md` to see recurring failure patterns and which
rules to add next.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path


class MigrationWiki:
    def __init__(self, path: str | Path = "migration_wiki.json"):
        self.path = Path(path)
        self.data = json.loads(self.path.read_text()) if self.path.exists() else {"rules": {}, "failures": [], "fixes": []}

    def record(self, name: str, rules: list[str], passed: bool, issues: list[str], detail: str) -> None:
        for r in rules:
            self.data["rules"][r] = self.data["rules"].get(r, 0) + 1
        if not passed:
            self.data["failures"].append({"query": name, "issues": issues, "detail": detail[:300],
                                          "signature": self.signature(issues, detail)})

    def record_fix(self, name: str, signature: str, before: str, after: str) -> None:
        self.data["fixes"].append({"query": name, "signature": signature, "before": before, "after": after})

    @staticmethod
    def signature(issues: list[str], detail: str) -> str:
        if issues:
            return issues[0]
        return re.sub(r"\d+", "N", detail.split(";")[0])[:80]

    def context_for(self, signature: str, k: int = 3) -> list[dict]:
        return [f for f in self.data["fixes"] if f["signature"] == signature][-k:]

    def save(self) -> None:
        self.path.write_text(json.dumps(self.data, indent=2))
        sig = Counter(f["signature"] for f in self.data["failures"])
        lines = ["# Migration wiki", "", "## Rules applied (all runs)", "", "| Rule | Times applied |", "|---|---|"]
        lines += [f"| `{r}` | {n} |" for r, n in sorted(self.data["rules"].items(), key=lambda x: -x[1])]
        lines += ["", "## Open failure patterns", "", "| Signature | Count | Example query |", "|---|---|---|"]
        for s, n in sig.most_common():
            ex = next(f["query"] for f in self.data["failures"] if f["signature"] == s)
            lines.append(f"| {s} | {n} | `{ex}` |")
        lines += ["", f"## Verified fixes ({len(self.data['fixes'])})"]
        self.path.with_name("MIGRATION_WIKI.md").write_text("\n".join(lines) + "\n")
