from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from sfdb_lint.rules import all_rules
from sfdb_lint.rules.base import Rule

RULE_TABLE_BEGIN = "<!-- begin-rule-table -->"
RULE_TABLE_END = "<!-- end-rule-table -->"


def render_rule_table() -> str:
    lines = [
        "| Code | Name | Severity | What it catches |",
        "| --- | --- | --- | --- |",
    ]
    for rule in all_rules():
        message = " ".join(rule.message.split())
        lines.append(f"| `{rule.code}` | `{rule.name}` | {rule.severity.value} | {message} |")
    return "\n".join(lines) + "\n"


def render_rule_list() -> str:
    rows: list[str] = []
    for rule in all_rules():
        rows.append(f"{rule.code}  {rule.severity.value:<8}  {rule.name}")
    return "\n".join(rows)


def rule_to_dict(rule: Rule) -> dict[str, Any]:
    return {
        "code": rule.code,
        "name": rule.name,
        "severity": rule.severity.value,
        "message": rule.message,
        "explanation": rule.explanation,
        "suggestion": rule.suggestion,
        "references": list(rule.references),
    }


def render_rule_catalog_json() -> str:
    return json.dumps([rule_to_dict(rule) for rule in all_rules()], indent=2) + "\n"


def _find_rule(code: str) -> Rule:
    wanted = code.upper()
    for rule in all_rules():
        if rule.code == wanted or rule.name == code:
            return rule
    raise KeyError(f"unknown rule {code}")


def render_rule_help(code: str) -> str:
    rule = _find_rule(code)
    refs = "\n".join(f"- {url}" for url in rule.references) or "(none)"
    suggestion = rule.suggestion or "(none)"
    return (
        f"{rule.code} ({rule.name})\n"
        f"Severity: {rule.severity.value}\n\n"
        f"{rule.message}\n\n"
        f"{rule.explanation}\n\n"
        f"Suggested rewrite:\n{suggestion}\n\n"
        f"References:\n{refs}\n"
    )


def render_rule_help_json(code: str) -> str:
    return json.dumps(rule_to_dict(_find_rule(code)), indent=2) + "\n"


def sync_readme_table(readme_text: str) -> str:
    table = render_rule_table()
    begin = readme_text.find(RULE_TABLE_BEGIN)
    end = readme_text.find(RULE_TABLE_END)
    if begin == -1 or end == -1 or end < begin:
        raise ValueError("README is missing the <!-- begin-rule-table --> markers")
    start = begin + len(RULE_TABLE_BEGIN)
    return readme_text[:start] + "\n\n" + table + "\n" + readme_text[end:]


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def render_demo_summary() -> tuple[str, int]:
    """Return ``(summary text, files_scanned)`` for ``examples/dbt`` with relative paths."""
    from sfdb_lint.config import Config
    from sfdb_lint.engine import collect_sql_files, lint_source
    from sfdb_lint.formatters.summary import format_summary_text
    from sfdb_lint.source import Source

    root = _repo_root()
    dbt = root / "examples" / "dbt"
    files = collect_sql_files([dbt], Config())
    findings = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        findings.extend(lint_source(Source(filename=rel, text=path.read_text(encoding="utf-8"))))
    text = format_summary_text(findings, files_scanned=len(files), color=False)
    return text, len(files)


def render_demo_svg(summary: str | None = None) -> str:
    """Terminal-window SVG of ``sfdb-lint examples/dbt --dbt --summary``."""
    if summary is None:
        summary, _ = render_demo_summary()
    prompt = "$ sfdb-lint examples/dbt --dbt --summary"
    body_lines = [prompt, *summary.rstrip("\n").split("\n")]
    # Keep the visual tight: header + by-rule (drop long by-file tails).
    clipped: list[str] = []
    in_files = False
    file_kept = 0
    for line in body_lines:
        if line.startswith("By file"):
            in_files = True
        if in_files and line.startswith("examples/"):
            file_kept += 1
            if file_kept > 5:
                clipped.append("…")
                break
        clipped.append(line)

    pad_x, pad_y = 18, 52
    line_h = 18
    max_len = max((len(line) for line in clipped), default=80)
    width = max(780, int(pad_x * 2 + max_len * 7.6 + 12))
    inner_h = pad_y + line_h * len(clipped) + 20
    height = inner_h + 8

    def fill_for(line: str) -> str:
        if line.startswith("$ "):
            return "#7ee787"
        if line.startswith("SFDB"):
            if " error" in f" {line} " or "  error" in line:
                return "#ffa198"
            if "warning" in line:
                return "#e3b341"
            if "info" in line:
                return "#80cbc4"
            return "#c9d1d9"
        if line.startswith("Migration") or line.startswith("By "):
            return "#f0f6fc"
        if line.startswith("===") or line.startswith("---"):
            return "#8b949e"
        return "#c9d1d9"

    texts: list[str] = []
    for i, line in enumerate(clipped):
        y = pad_y + i * line_h
        escaped = html.escape(line)
        color = fill_for(line)
        weight = "600" if line.startswith("$ ") or line.startswith("Migration") else "400"
        texts.append(
            f'<text x="{pad_x}" y="{y}" fill="{color}" font-weight="{weight}" '
            f'font-size="13">{escaped}</text>'
        )

    title = "sfdb-lint — examples/dbt"
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(prompt)}">
  <rect width="{width}" height="{height}" rx="10" fill="#0d1117" stroke="#30363d"/>
  <rect width="{width}" height="32" rx="10" fill="#161b22"/>
  <rect y="16" width="{width}" height="16" fill="#161b22"/>
  <circle cx="18" cy="16" r="5" fill="#ff5f56"/>
  <circle cx="36" cy="16" r="5" fill="#ffbd2e"/>
  <circle cx="54" cy="16" r="5" fill="#27c93f"/>
  <text x="76" y="20" fill="#8b949e" font-size="12" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace">{html.escape(title)}</text>
  <g font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="13">
    {"".join(texts)}
  </g>
</svg>
'''
    return svg


def write_demo_svg(path: Path | None = None) -> Path:
    target = path or (_repo_root() / "docs" / "demo.svg")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_demo_svg(), encoding="utf-8")
    return target
