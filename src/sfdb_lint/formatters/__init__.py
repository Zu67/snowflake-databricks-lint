from __future__ import annotations

from collections.abc import Sequence

from sfdb_lint.formatters.json import format_json
from sfdb_lint.formatters.sarif import format_sarif
from sfdb_lint.formatters.summary import format_summary_json, format_summary_text
from sfdb_lint.formatters.text import format_text
from sfdb_lint.models import Finding


def format_findings(
    findings: Sequence[Finding],
    fmt: str,
    *,
    color: bool = True,
    show_source: bool = True,
    summary: bool = False,
    files_scanned: int = 0,
) -> str:
    if summary:
        if fmt == "json":
            return format_summary_json(findings, files_scanned=files_scanned)
        if fmt == "sarif":
            raise ValueError("--summary is not valid with --format sarif")
        return format_summary_text(findings, files_scanned=files_scanned, color=color)
    if fmt == "json":
        return format_json(findings)
    if fmt == "sarif":
        return format_sarif(findings)
    if fmt == "text":
        return format_text(findings, color=color, show_source=show_source)
    raise ValueError(f"unknown format {fmt!r}")
