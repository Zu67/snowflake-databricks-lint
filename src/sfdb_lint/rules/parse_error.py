from __future__ import annotations

from sfdb_lint.models import Finding, Severity
from sfdb_lint.parse import ParseIssue
from sfdb_lint.rules.base import LintContext, Rule


class ParseErrorRule(Rule):
    code = "SFDB000"
    name = "parse-error"
    severity = Severity.ERROR
    message = "Snowflake SQL could not be fully parsed; later rules may have missed issues in this statement"
    explanation = (
        "sfdb-lint uses sqlglot's Snowflake dialect. When a statement cannot be parsed, "
        "the linter still runs token-based rules on the raw text, but AST-backed checks "
        "(MERGE shape, type names, window ORDER BY, and so on) may not fire. Fix the "
        "syntax or isolate vendor-specific scripting (Snowflake Scripting BEGIN/END, "
        "Jinja, dbt macros) before treating a clean report as complete."
    )
    suggestion = "Split mixed scripting/templating out of .sql files, or rewrite the statement into standard Snowflake SQL."
    references = ("https://github.com/tobymao/sqlglot",)

    def check(self, ctx: LintContext) -> list[Finding]:
        return self.parse_issues(ctx.parsed.issues, ctx)

    def parse_issues(self, issues: tuple[ParseIssue, ...], ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for issue in issues:
            span = ctx.span_offsets(issue.start, max(issue.end, issue.start + 1))
            findings.append(
                ctx.finding(
                    self,
                    span,
                    message=f"parse error: {issue.message}",
                )
            )
        return findings
