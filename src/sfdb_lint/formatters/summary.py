from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Sequence

from sfdb_lint.formatters.text import _Ansi, _use_color
from sfdb_lint.models import Finding, Severity
from sfdb_lint.rules import rules_by_code


def _counts(findings: Sequence[Finding]) -> tuple[int, int, int, int]:
    errors = sum(1 for f in findings if f.severity is Severity.ERROR)
    warnings = sum(1 for f in findings if f.severity is Severity.WARNING)
    infos = sum(1 for f in findings if f.severity is Severity.INFO)
    return len(findings), errors, warnings, infos


def _by_rule(findings: Sequence[Finding]) -> list[dict[str, object]]:
    rules = rules_by_code()
    grouped: dict[str, list[Finding]] = defaultdict(list)
    for finding in findings:
        grouped[finding.code].append(finding)
    rows: list[dict[str, object]] = []
    for code, hits in grouped.items():
        rule = rules.get(code)
        rows.append(
            {
                "code": code,
                "name": rule.name if rule else code.lower(),
                "severity": (rule.severity.value if rule else hits[0].severity.value),
                "count": len(hits),
                "files": len({h.filename for h in hits}),
                "message": rule.message if rule else hits[0].message,
            }
        )
    rows.sort(key=lambda r: (-int(r["count"]), str(r["code"])))
    return rows


def _by_file(findings: Sequence[Finding]) -> list[dict[str, object]]:
    grouped: dict[str, list[Finding]] = defaultdict(list)
    for finding in findings:
        grouped[finding.filename].append(finding)
    rows: list[dict[str, object]] = []
    for filename, hits in grouped.items():
        n, errors, warnings, infos = _counts(hits)
        code_counts = Counter(h.code for h in hits)
        rows.append(
            {
                "filename": filename,
                "count": n,
                "error": errors,
                "warning": warnings,
                "info": infos,
                "codes": [
                    {"code": code, "count": count} for code, count in code_counts.most_common()
                ],
            }
        )
    rows.sort(key=lambda r: (-int(r["count"]), str(r["filename"])))
    return rows


def summary_payload(
    findings: Sequence[Finding],
    *,
    files_scanned: int,
) -> dict[str, object]:
    total, errors, warnings, infos = _counts(findings)
    files_with_findings = len({f.filename for f in findings})
    return {
        "files_scanned": files_scanned,
        "files_with_findings": files_with_findings,
        "counts": {
            "total": total,
            "error": errors,
            "warning": warnings,
            "info": infos,
        },
        "by_rule": _by_rule(findings),
        "by_file": _by_file(findings),
    }


def format_summary_json(findings: Sequence[Finding], *, files_scanned: int) -> str:
    return json.dumps(summary_payload(findings, files_scanned=files_scanned), indent=2) + "\n"


def format_summary_text(
    findings: Sequence[Finding],
    *,
    files_scanned: int,
    color: bool = True,
) -> str:
    ansi = _Ansi(_use_color(color))
    payload = summary_payload(findings, files_scanned=files_scanned)
    counts = payload["counts"]
    assert isinstance(counts, dict)
    lines: list[str] = [
        ansi.wrap(ansi.bold, "Migration backlog"),
        ansi.wrap(ansi.dim, "================="),
        f"Files scanned: {payload['files_scanned']}",
        f"Files with findings: {payload['files_with_findings']}",
        (
            f"Findings: {counts['total']} "
            f"({counts['error']} error, {counts['warning']} warning, {counts['info']} info)"
        ),
        "",
        ansi.wrap(ansi.bold, "By rule"),
        ansi.wrap(ansi.dim, "-------"),
    ]

    by_rule = payload["by_rule"]
    assert isinstance(by_rule, list)
    if not by_rule:
        lines.append(ansi.wrap(ansi.dim, "(none)"))
    else:
        for row in by_rule:
            assert isinstance(row, dict)
            code = f"{row['code']:<8}"
            sev = f"{row['severity']:<8}"
            lines.append(
                f"{ansi.wrap(ansi.bold, code)} {row['count']:>4}  {sev}  {row['name']}  "
                f"({row['files']} file{'s' if int(row['files']) != 1 else ''})"
            )

    lines.extend(["", ansi.wrap(ansi.bold, "By file"), ansi.wrap(ansi.dim, "-------")])
    by_file = payload["by_file"]
    assert isinstance(by_file, list)
    if not by_file:
        lines.append(ansi.wrap(ansi.dim, "(none)"))
    else:
        for row in by_file:
            assert isinstance(row, dict)
            codes = row["codes"]
            assert isinstance(codes, list)
            code_list = ", ".join(
                f"{c['code']}x{c['count']}" if int(c["count"]) != 1 else str(c["code"])
                for c in codes
                if isinstance(c, dict)
            )
            loc = ansi.wrap(ansi.bold, str(row["filename"]))
            lines.append(
                f"{loc}  {row['count']} "
                f"({row['error']} error, {row['warning']} warning, {row['info']} info)"
                + (f"  {code_list}" if code_list else "")
            )

    lines.append("")
    return "\n".join(lines)
