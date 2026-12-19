from __future__ import annotations

from dataclasses import dataclass, field

from sfdb_lint.models import Span


@dataclass(frozen=True, slots=True)
class Source:
    filename: str
    text: str
    parse_text: str | None = field(default=None, repr=False, compare=False)
    _line_starts: tuple[int, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        starts = [0]
        for i, ch in enumerate(self.text):
            if ch == "\n":
                starts.append(i + 1)
        object.__setattr__(self, "_line_starts", tuple(starts))

    @property
    def lint_text(self) -> str:
        """Text fed to sqlglot (Jinja-masked when templating was detected)."""
        return self.parse_text if self.parse_text is not None else self.text

    @property
    def line_starts(self) -> tuple[int, ...]:
        return self._line_starts

    def offset_at(self, line: int, col: int) -> int:
        """Convert a 1-based line/col to a 0-based offset, clamped to the file."""
        starts = self.line_starts
        if line < 1:
            return 0
        if line > len(starts):
            return len(self.text)
        start = starts[line - 1]
        return min(len(self.text), start + max(0, col - 1))

    def line_col(self, offset: int) -> tuple[int, int]:
        offset = max(0, min(offset, len(self.text)))
        starts = self.line_starts
        # Binary search the line whose start is <= offset.
        lo, hi = 0, len(starts) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if starts[mid] <= offset:
                lo = mid + 1
            else:
                hi = mid - 1
        line_idx = hi
        return line_idx + 1, offset - starts[line_idx] + 1

    def span(self, start: int, end: int) -> Span:
        start = max(0, min(start, len(self.text)))
        end = max(start, min(end, len(self.text)))
        line, col = self.line_col(start)
        # end_col is the last included column when the range is non-empty,
        # otherwise the same as col (zero-width at EOF).
        if end > start:
            end_line, end_col = self.line_col(end - 1)
        else:
            end_line, end_col = line, col
        return Span(
            line=line,
            col=col,
            end_line=end_line,
            end_col=end_col,
            start=start,
            end=end,
        )

    def span_from_token(self, token: object) -> Span:
        """sqlglot tokens: col is the last column of the token (1-based)."""
        start = int(token.start)
        end = int(token.end) + 1  # sqlglot `end` is inclusive
        return self.span(start, end)

    def line_text(self, line: int) -> str:
        starts = self.line_starts
        if line < 1 or line > len(starts):
            return ""
        start = starts[line - 1]
        if line < len(starts):
            end = starts[line]
        else:
            end = len(self.text)
        text = self.text[start:end]
        return text[:-1] if text.endswith("\n") else text
