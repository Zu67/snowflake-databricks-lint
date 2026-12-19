from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlglot import exp
from sqlglot.tokens import Token

from sfdb_lint.config import Config
from sfdb_lint.models import Finding, Severity, Span, TextEdit
from sfdb_lint.parse import ParsedFile, ParseIssue
from sfdb_lint.source import Source


@dataclass
class LintContext:
    parsed: ParsedFile
    config: Config
    tokens: list[Token]

    @property
    def source(self) -> Source:
        return self.parsed.source

    @property
    def filename(self) -> str:
        return self.parsed.source.filename

    @property
    def text(self) -> str:
        return self.parsed.source.text

    @property
    def statements(self) -> tuple[exp.Expression, ...]:
        return self.parsed.statements

    def span_token(self, token: Token) -> Span:
        return self.source.span_from_token(token)

    def span_offsets(self, start: int, end: int) -> Span:
        return self.source.span(start, end)

    def span_node(self, node: exp.Expression, fallback: Span | None = None) -> Span:
        meta = node.meta or {}
        if "start" in meta and "end" in meta:
            return self.source.span(int(meta["start"]), int(meta["end"]) + 1)
        starts: list[int] = []
        ends: list[int] = []
        for child in node.walk():
            child_meta = child.meta or {}
            if "start" in child_meta:
                starts.append(int(child_meta["start"]))
            if "end" in child_meta:
                ends.append(int(child_meta["end"]))
        if starts and ends:
            return self.source.span(min(starts), max(ends) + 1)
        if "line" in meta and "col" in meta:
            start = self.source.offset_at(int(meta["line"]), int(meta["col"]))
            return self.source.span(start, min(len(self.text), start + 1))
        return fallback or self.source.span(0, min(1, len(self.text)))

    def finding(
        self,
        rule: Rule,
        span: Span,
        *,
        message: str | None = None,
        suggestion: str | None = None,
        fix: TextEdit | None = None,
        severity: Severity | None = None,
        explanation: str | None = None,
    ) -> Finding:
        return Finding(
            code=rule.code,
            severity=severity or rule.severity,
            message=message or rule.message,
            filename=self.filename,
            span=span,
            explanation=explanation or rule.explanation,
            suggestion=suggestion or rule.suggestion,
            fix=fix,
        )


class Rule(ABC):
    code: str
    name: str
    severity: Severity
    message: str
    explanation: str
    suggestion: str | None = None
    references: tuple[str, ...] = ()

    @abstractmethod
    def check(self, ctx: LintContext) -> list[Finding]:
        raise NotImplementedError

    def parse_issues(self, issues: tuple[ParseIssue, ...], ctx: LintContext) -> list[Finding]:
        del issues, ctx
        return []
