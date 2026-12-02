from __future__ import annotations

import json
from collections.abc import Sequence

from sfdb_lint.models import Finding


def format_json(findings: Sequence[Finding]) -> str:
    payload = [
        {
            "code": f.code,
            "severity": f.severity.value,
            "message": f.message,
            "filename": f.filename,
            "line": f.span.line,
            "col": f.span.col,
            "end_line": f.span.end_line,
            "end_col": f.span.end_col,
            "explanation": f.explanation,
            "suggestion": f.suggestion,
            "fix": (
                {
                    "start": f.fix.start,
                    "end": f.fix.end,
                    "replacement": f.fix.replacement,
                }
                if f.fix is not None
                else None
            ),
        }
        for f in findings
    ]
    return json.dumps(payload, indent=2) + "\n"
