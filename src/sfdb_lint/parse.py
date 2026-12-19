from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlglot import exp, parse
from sqlglot.errors import ErrorLevel, ParseError, SqlglotError

from sfdb_lint.source import Source

logger = logging.getLogger("sfdb_lint.parse")
logging.getLogger("sqlglot").setLevel(logging.ERROR)


@dataclass(frozen=True, slots=True)
class ParseIssue:
    message: str
    line: int
    col: int
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class ParsedFile:
    source: Source
    statements: tuple[exp.Expression, ...]
    issues: tuple[ParseIssue, ...]


def _issue_from_error_dict(source: Source, err: dict[str, object]) -> ParseIssue:
    line = int(err.get("line") or 1)
    col = int(err.get("col") or 1)
    highlight = str(err.get("highlight") or "")
    start = source.offset_at(line, col)
    end = min(len(source.text), start + max(1, len(highlight)))
    description = str(err.get("description") or "parse error")
    # Strip ANSI underline sequences sqlglot embeds in the message.
    description = description.replace("\x1b[4m", "").replace("\x1b[0m", "")
    return ParseIssue(message=description, line=line, col=col, start=start, end=end)


def parse_snowflake(source: Source) -> ParsedFile:
    """Parse Snowflake SQL, recovering as many statements as possible."""
    sql = source.lint_text
    issues: list[ParseIssue] = []
    statements: list[exp.Expression] = []
    try:
        parsed = parse(
            sql,
            read="snowflake",
            error_level=ErrorLevel.IMMEDIATE,
        )
        statements.extend(stmt for stmt in parsed if stmt is not None)
    except ParseError as exc:
        for err in exc.errors or []:
            issues.append(_issue_from_error_dict(source, err))
        try:
            parsed = parse(
                sql,
                read="snowflake",
                error_level=ErrorLevel.IGNORE,
            )
            statements.extend(stmt for stmt in parsed if stmt is not None)
        except SqlglotError as inner:
            logger.debug("recovery parse failed: %s", inner)
    except SqlglotError as exc:
        issues.append(
            ParseIssue(message=str(exc), line=1, col=1, start=0, end=min(1, len(source.text)))
        )
    return ParsedFile(source=source, statements=tuple(statements), issues=tuple(issues))
