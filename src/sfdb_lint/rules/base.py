from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlglot import exp
from sqlglot.tokens import Token

from sfdb_lint.config import Config
from sfdb_lint.models import Finding, Severity, Span, TextEdit
from sfdb_lint.parse import ParsedFile, ParseIssue
from sfdb_lint.source import Source


def _sql_code_mask(text: str) -> bytearray:
    """1 = executable SQL, 0 = comment or string literal (``--``, ``/* */``, quotes)."""
    n = len(text)
    mask = bytearray(b"\x01" * n)
    i = 0
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":
            j = i
            while j < n and text[j] != "\n":
                j += 1
            mask[i:j] = b"\x00" * (j - i)
            i = j
            continue
        if ch == "/" and nxt == "*":
            close = text.find("*/", i + 2)
            end = n if close < 0 else close + 2
            mask[i:end] = b"\x00" * (end - i)
            i = end
            continue
        if ch == "'":
            j = i + 1
            while j < n:
                if text[j] != "'":
                    j += 1
                    continue
                if j + 1 < n and text[j + 1] == "'":
                    j += 2
                    continue
                j += 1
                break
            mask[i:j] = b"\x00" * (j - i)
            i = j
            continue
        if ch == "$" and (nxt == "$" or nxt.isalpha() or nxt == "_"):
            if nxt == "$":
                tag = "$$"
                tag_end = i + 2
            else:
                k = i + 1
                while k < n and (text[k].isalnum() or text[k] == "_"):
                    k += 1
                if k < n and text[k] == "$":
                    tag = text[i : k + 1]
                    tag_end = k + 1
                else:
                    i += 1
                    continue
            close = text.find(tag, tag_end)
            end = n if close < 0 else close + len(tag)
            mask[i:end] = b"\x00" * (end - i)
            i = end
            continue
        i += 1
    return mask


def find_sql_snippet(haystack: str, snippet: str) -> int:
    """Index of ``snippet`` in executable SQL, skipping comments and string literals."""
    if not snippet or not haystack:
        return -1
    mask = _sql_code_mask(haystack)
    needle = snippet.upper()
    hay_u = haystack.upper()
    start = 0
    while True:
        idx = hay_u.find(needle, start)
        if idx < 0:
            return -1
        # Only the start must be executable SQL: a real statement often contains
        # string literals (``CREATE TASK ... SCHEDULE = 'USING CRON ...'``).
        if mask[idx]:
            return idx
        start = idx + 1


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
        located = self._span_from_node_sql(node)
        if located is not None:
            return located
        return fallback or self.source.span(0, min(1, len(self.text)))

    def _span_from_node_sql(self, node: exp.Expression) -> Span | None:
        """Locate ``node.sql()`` in the source when sqlglot left no meta offsets.

        Opaque ``Command`` nodes (``CREATE STREAM``, ``CREATE TASK``, …) otherwise
        fall back to offset 0, which stays on line 1 after a dbt Jinja header.
        """
        try:
            snippet = node.sql(dialect="snowflake")
        except Exception:
            snippet = str(node)
        snippet = snippet.strip()
        if len(snippet) < 4:
            return None
        idx = find_sql_snippet(self.text, snippet)
        if idx < 0:
            lint = self.parsed.source.lint_text
            if lint != self.text:
                idx = find_sql_snippet(lint, snippet)
        if idx < 0:
            return None
        return self.source.span(idx, idx + len(snippet))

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
