from __future__ import annotations

import json
from collections.abc import Sequence

from sfdb_lint.models import Finding
from sfdb_lint.rules import rules_by_code
from sfdb_lint.source import Source


def _offsets_to_line_col(text: str, start: int, end: int) -> dict[str, int]:
    span = Source(filename="<fix>", text=text).span(start, end)
    return {
        "line": span.line,
        "col": span.col,
        "end_line": span.end_line,
        "end_col": span.end_col,
    }


def format_json(findings: Sequence[Finding], *, source_text: str | None = None) -> str:
    """Serialize findings for editors and CI.

    Additive keys (``name``, ``start``, ``end``, and line/col on ``fix``) are
    backwards compatible: existing consumers ignore unknown fields.
    """
    catalog = rules_by_code()
    payload = []
    for f in findings:
        rule = catalog.get(f.code)
        fix_obj: dict[str, object] | None = None
        if f.fix is not None:
            fix_obj = {
                "start": f.fix.start,
                "end": f.fix.end,
                "replacement": f.fix.replacement,
            }
            if f.fix.start == f.span.start and f.fix.end == f.span.end:
                fix_obj["line"] = f.span.line
                fix_obj["col"] = f.span.col
                fix_obj["end_line"] = f.span.end_line
                fix_obj["end_col"] = f.span.end_col
            elif source_text is not None:
                fix_obj.update(_offsets_to_line_col(source_text, f.fix.start, f.fix.end))
        payload.append(
            {
                "code": f.code,
                "name": rule.name if rule is not None else None,
                "severity": f.severity.value,
                "message": f.message,
                "filename": f.filename,
                "line": f.span.line,
                "col": f.span.col,
                "end_line": f.span.end_line,
                "end_col": f.span.end_col,
                "start": f.span.start,
                "end": f.span.end,
                "explanation": f.explanation,
                "suggestion": f.suggestion,
                "fix": fix_obj,
            }
        )
    return json.dumps(payload, indent=2) + "\n"
