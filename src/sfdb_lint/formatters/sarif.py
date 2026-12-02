from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from sfdb_lint.models import Finding, Severity
from sfdb_lint.rules import all_rules

_SARIF_LEVEL = {
    Severity.ERROR: "error",
    Severity.WARNING: "warning",
    Severity.INFO: "note",
}


def format_sarif(findings: Sequence[Finding]) -> str:
    rules_payload = []
    for rule in all_rules():
        help_text = rule.explanation.strip()
        if rule.suggestion:
            help_text += "\n\nSuggested rewrite:\n" + rule.suggestion
        rules_payload.append(
            {
                "id": rule.code,
                "name": rule.name,
                "shortDescription": {"text": rule.message},
                "fullDescription": {"text": rule.explanation.strip()},
                "help": {"text": help_text, "markdown": help_text},
                "defaultConfiguration": {
                    "level": _SARIF_LEVEL[rule.severity],
                },
                "helpUri": rule.references[0] if rule.references else None,
                "properties": {
                    "tags": ["snowflake", "databricks", "sql", "migration", rule.severity.value],
                    "precision": "high",
                },
            }
        )

    results = []
    for finding in findings:
        uri = Path(finding.filename).as_posix()
        results.append(
            {
                "ruleId": finding.code,
                "level": _SARIF_LEVEL[finding.severity],
                "message": {"text": finding.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": uri, "uriBaseId": "%SRCROOT%"},
                            "region": {
                                "startLine": finding.span.line,
                                "startColumn": finding.span.col,
                                "endLine": finding.span.end_line,
                                "endColumn": finding.span.end_col,
                            },
                        }
                    }
                ],
            }
        )

    payload = {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "sfdb-lint",
                        "version": "0.1.0",
                        "informationUri": "https://github.com/Zu67/snowflake-databricks-lint",
                        "rules": rules_payload,
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(payload, indent=2) + "\n"
