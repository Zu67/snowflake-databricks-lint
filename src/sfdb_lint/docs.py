from __future__ import annotations

from sfdb_lint.rules import all_rules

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


def render_rule_help(code: str) -> str:
    wanted = code.upper()
    for rule in all_rules():
        if rule.code == wanted or rule.name == code:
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
    raise KeyError(f"unknown rule {code}")


def sync_readme_table(readme_text: str) -> str:
    table = render_rule_table()
    begin = readme_text.find(RULE_TABLE_BEGIN)
    end = readme_text.find(RULE_TABLE_END)
    if begin == -1 or end == -1 or end < begin:
        raise ValueError("README is missing the <!-- begin-rule-table --> markers")
    start = begin + len(RULE_TABLE_BEGIN)
    return readme_text[:start] + "\n\n" + table + "\n" + readme_text[end:]
