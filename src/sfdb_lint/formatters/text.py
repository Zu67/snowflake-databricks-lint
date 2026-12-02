from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path

from sfdb_lint.models import Finding, Severity
from sfdb_lint.rules import rules_by_code


class _Ansi:
    reset = "\033[0m"
    bold = "\033[1m"
    dim = "\033[2m"
    red = "\033[31m"
    yellow = "\033[33m"
    cyan = "\033[36m"
    blue = "\033[34m"
    gray = "\033[90m"

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def wrap(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"{code}{text}{self.reset}"

    def severity(self, sev: Severity, text: str) -> str:
        color = {
            Severity.ERROR: self.red,
            Severity.WARNING: self.yellow,
            Severity.INFO: self.cyan,
        }[sev]
        return self.wrap(self.bold + color, text)

    def code(self, text: str) -> str:
        return self.wrap(self.bold, text)


def _use_color(requested: bool) -> bool:
    if not requested:
        return False
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    return sys.stdout.isatty()


def _caret_line(col: int, end_col: int, line_len: int) -> str:
    start = max(1, col)
    last = max(start, min(end_col, line_len) if end_col else start)
    width = max(1, last - start + 1)
    return " " * (start - 1) + "^" * width


def format_text(
    findings: Sequence[Finding],
    *,
    color: bool = True,
    show_source: bool = True,
) -> str:
    ansi = _Ansi(_use_color(color))
    if not findings:
        return ansi.wrap(ansi.dim, "All checks passed") + "\n"

    rules = rules_by_code()
    lines: list[str] = []
    source_cache: dict[str, list[str]] = {}

    def file_lines(filename: str) -> list[str]:
        if filename not in source_cache:
            path = Path(filename)
            if filename == "<stdin>" or not path.is_file():
                source_cache[filename] = []
            else:
                source_cache[filename] = path.read_text(encoding="utf-8").splitlines()
        return source_cache[filename]

    for finding in findings:
        loc = f"{finding.filename}:{finding.span.line}:{finding.span.col}"
        header = (
            f"{ansi.wrap(ansi.bold, loc)}: "
            f"{ansi.code(finding.code)} "
            f"{ansi.severity(finding.severity, finding.severity.value)}: "
            f"{finding.message}"
        )
        lines.append(header)
        if show_source:
            src_lines = file_lines(finding.filename)
            idx = finding.span.line - 1
            if 0 <= idx < len(src_lines):
                src = src_lines[idx]
                gutter = ansi.wrap(ansi.gray, f"{finding.span.line:>5} |")
                lines.append(f"  {gutter} {src}")
                caret = _caret_line(
                    finding.span.col,
                    finding.span.end_col
                    if finding.span.end_line == finding.span.line
                    else finding.span.col,
                    len(src),
                )
                lines.append(f"  {ansi.wrap(ansi.gray, '      |')} {ansi.wrap(ansi.red, caret)}")
        if finding.suggestion:
            lines.append(f"  {ansi.wrap(ansi.blue, 'help')}: {finding.suggestion}")
        rule = rules.get(finding.code)
        if rule and finding.explanation:
            # One-line teaser; full text is `sfdb-lint explain CODE`.
            pass
        lines.append("")

    n = len(findings)
    errors = sum(1 for f in findings if f.severity is Severity.ERROR)
    warnings = sum(1 for f in findings if f.severity is Severity.WARNING)
    infos = sum(1 for f in findings if f.severity is Severity.INFO)
    summary = (
        f"Found {n} issue{'s' if n != 1 else ''} ({errors} error, {warnings} warning, {infos} info)"
    )
    lines.append(ansi.wrap(ansi.bold, summary))
    lines.append("")
    return "\n".join(lines)
