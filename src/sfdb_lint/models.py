from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    def __str__(self) -> str:
        return self.value


SEVERITY_RANK = {
    Severity.INFO: 0,
    Severity.WARNING: 1,
    Severity.ERROR: 2,
}


@dataclass(frozen=True, slots=True)
class Span:
    """1-based line/column, 0-based half-open offsets into the source text."""

    line: int
    col: int
    end_line: int
    end_col: int
    start: int
    end: int

    def __post_init__(self) -> None:
        if self.line < 1 or self.col < 1 or self.end_line < 1 or self.end_col < 1:
            raise ValueError(f"span line/col must be 1-based, got {self}")
        if self.start < 0 or self.end < self.start:
            raise ValueError(f"invalid offsets {self.start}:{self.end}")


@dataclass(frozen=True, slots=True)
class TextEdit:
    """Replacement over a half-open [start, end) byte/char offset range."""

    start: int
    end: int
    replacement: str


@dataclass(frozen=True, slots=True)
class Finding:
    code: str
    severity: Severity
    message: str
    filename: str
    span: Span
    explanation: str
    suggestion: str | None = None
    fix: TextEdit | None = None

    @property
    def line(self) -> int:
        return self.span.line

    @property
    def col(self) -> int:
        return self.span.col

    def sort_key(self) -> tuple[str, int, int, str]:
        return (self.filename, self.span.line, self.span.col, self.code)
