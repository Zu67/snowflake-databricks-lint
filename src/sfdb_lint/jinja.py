"""Length-preserving Jinja / dbt templating masker.

Ordinary dbt models are full of ``{{ ref() }}``, ``{{ config() }}``, ``{% if %}``
and friends. sqlglot's Snowflake parser treats those as syntax errors, which
used to emit ``SFDB000`` and fail CI under the default ``--fail-on error``.

This module rewrites Jinja *in place* with SQL-safe placeholders of the same
length, keeping every newline at the same offset so finding line/column numbers
still point at the original file.

It does **not** execute Jinja (no dbt project, no warehouse). Both branches of
an ``{% if %}/{% else %}`` stay visible to later rules so incremental-only
traps are not dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

JinjaKind = Literal["comment", "statement", "expression", "collapse", "select", "separator"]

_STMT_OPEN = "{%"
_EXPR_OPEN = "{{"
_COMMENT_OPEN = "{#"

# dbt/Jinja calls that are compiler directives, not SQL values.
_DIRECTIVE_EXPR = frozenset({"config", "exceptions", "return", "log", "do"})

# First word of a Jinja tag.
_TAG_WORD = re.compile(r"[A-Za-z_]\w*")

# SQL statement verbs. Used so `{% macro %}` / `{% call %}` bodies that are
# statements (GRANT, TRUNCATE, USE, …) are left alone, not wrapped in SELECT.
_STMT_VERBS = (
    "SELECT",
    "WITH",
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "CREATE",
    "ALTER",
    "DROP",
    "CALL",
    "COPY",
    "GRANT",
    "REVOKE",
    "TRUNCATE",
    "USE",
    "SHOW",
    "DESCRIBE",
    "DESC",
    "EXPLAIN",
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "SET",
    "UNSET",
    "PUT",
    "GET",
    "LIST",
    "REMOVE",
    "COMMENT",
    "OPTIMIZE",
    "VACUUM",
    "ANALYZE",
    "UNDROP",
    "EXECUTE",
    # Statement / Snowflake Scripting verbs that can look like NAME( because
    # of a following parenthesis (VALUES (, WHILE (, TABLE (, …).
    "VALUES",
    "WHILE",
    "IF",
    "FOR",
    "REPEAT",
    "LOOP",
    "RETURN",
    "RAISE",
    "LET",
    "DECLARE",
    "OPEN",
    "FETCH",
    "CLOSE",
    "TABLE",
)
_STMT_START = re.compile(
    r"^(?:" + "|".join(_STMT_VERBS) + r")\b",
    re.IGNORECASE,
)

# Macro/call bodies that are scalar SQL (HASH(...), (col / 100), CASE, …).
# NAME( is a function call unless NAME is a statement verb (VALUES, WHILE, …).
_NOT_FUNC_VERBS = "(?!(?:" + "|".join(_STMT_VERBS) + r")\b)"
_EXPR_START = re.compile(
    r"""^(?:
            \( |
            CASE\b |
            TRUE\b |
            FALSE\b |
            NULL\b |
            ['"`] |
            \d |
            [-+~] |
            \{\{ |
            """
    + _NOT_FUNC_VERBS
    + r"""[A-Za-z_][\w$]*\s*\(
        )""",
    re.IGNORECASE | re.VERBOSE,
)


@dataclass(frozen=True, slots=True)
class JinjaSpan:
    start: int
    end: int  # exclusive
    kind: JinjaKind
    text: str

    @property
    def keyword(self) -> str:
        if self.kind not in {"statement", "collapse"}:
            return ""
        return _statement_keyword(self.text)


@dataclass(frozen=True, slots=True)
class MaskResult:
    text: str
    spans: tuple[JinjaSpan, ...]
    masked: bool


def contains_jinja(text: str) -> bool:
    """Cheap check used for ``jinja=auto``."""
    return "{{" in text or "{%" in text or "{#" in text


def mask_jinja(text: str) -> MaskResult:
    """Return SQL with Jinja replaced by same-length placeholders.

    Newline positions are identical to ``text``. ``len(result.text) == len(text)``.
    """
    raw_spans = tuple(_scan(text))
    if not raw_spans:
        return MaskResult(text=text, spans=(), masked=False)

    spans = _plan_spans(text, raw_spans)
    chars = list(text)
    for span in spans:
        replacement = _replacement_for(span)
        if len(replacement) != span.end - span.start:
            raise RuntimeError("jinja mask length mismatch")
        chars[span.start : span.end] = replacement
    masked = "".join(chars)
    if len(masked) != len(text):
        raise RuntimeError("jinja mask changed file length")
    return MaskResult(text=masked, spans=spans, masked=True)


def _scan(text: str) -> list[JinjaSpan]:
    spans: list[JinjaSpan] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] != "{":
            i += 1
            continue
        if text.startswith(_EXPR_OPEN, i):
            kind: JinjaKind = "expression"
            closer = "}"
        elif text.startswith(_STMT_OPEN, i):
            kind = "statement"
            closer = "%"
        elif text.startswith(_COMMENT_OPEN, i):
            kind = "comment"
            closer = "#"
        else:
            i += 1
            continue
        end = _find_tag_end(text, i, closer)
        if end is None:
            i += 1
            continue
        spans.append(JinjaSpan(start=i, end=end, kind=kind, text=text[i:end]))
        i = end
    return spans


def _find_tag_end(text: str, start: int, close_inner: str) -> int | None:
    """Exclusive end index of a Jinja tag, respecting quoted strings inside it."""
    if text.startswith(("{#-", "{%-", "{{-"), start):
        i = start + 3
    else:
        i = start + 2
    quote: str | None = None
    n = len(text)
    while i < n:
        ch = text[i]
        if quote is not None:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in {'"', "'"}:
            quote = ch
            i += 1
            continue
        if ch == "-" and i + 2 < n and text[i + 1] == close_inner and text[i + 2] == "}":
            return i + 3
        if ch == close_inner and i + 1 < n and text[i + 1] == "}":
            return i + 2
        i += 1
    return None


def _strip_stmt_body(tag: str) -> str:
    body = tag
    if body.startswith("{%-"):
        body = body[3:]
    elif body.startswith("{%"):
        body = body[2:]
    if body.endswith("-%}"):
        body = body[:-3]
    elif body.endswith("%}"):
        body = body[:-2]
    return body.strip()


def _statement_keyword(tag: str) -> str:
    body = _strip_stmt_body(tag) if tag.lstrip().startswith("{%") else tag
    match = _TAG_WORD.match(body.lstrip())
    return match.group(0).lower() if match else ""


def _expression_name(tag: str) -> str:
    body = tag
    if body.startswith("{{-"):
        body = body[3:]
    elif body.startswith("{{"):
        body = body[2:]
    if body.endswith("-}}"):
        body = body[:-3]
    elif body.endswith("}}"):
        body = body[:-2]
    match = _TAG_WORD.match(body.strip())
    return match.group(0).lower() if match else ""


def _tag_is_block(text: str, span: JinjaSpan) -> bool:
    """True when the tag is the only non-whitespace on its line."""
    bol = text.rfind("\n", 0, span.start) + 1
    eol = text.find("\n", span.end)
    if eol == -1:
        eol = len(text)
    return text[bol : span.start].strip() == "" and text[span.end : eol].strip() == ""


@dataclass
class _IfChain:
    if_span: JinjaSpan
    elifs: list[JinjaSpan]
    else_span: JinjaSpan | None
    endif_span: JinjaSpan | None
    kind: str = "if"  # if | for | macro | set


def _match_block_chains(spans: tuple[JinjaSpan, ...]) -> list[_IfChain]:
    stack: list[_IfChain] = []
    done: list[_IfChain] = []
    openers = {
        "if": "if",
        "for": "for",
        "macro": "macro",
        "set": "set",
        "call": "call",
        "filter": "filter",
        "block": "block",
        "raw": "raw",
        "docs": "docs",
        "snapshot": "snapshot",
        "test": "test",
        "materialization": "materialization",
    }
    closers = {
        "endif": "if",
        "endfor": "for",
        "endmacro": "macro",
        "endset": "set",
        "endcall": "call",
        "endfilter": "filter",
        "endblock": "block",
        "endraw": "raw",
        "enddocs": "docs",
        "endsnapshot": "snapshot",
        "endtest": "test",
        "endmaterialization": "materialization",
    }
    for span in spans:
        if span.kind != "statement":
            continue
        kw = _statement_keyword(span.text)
        if kw in openers:
            # `{% set x = 1 %}` is a one-tag statement, not `{% set %}...{% endset %}`.
            if kw == "set" and "=" in _strip_stmt_body(span.text):
                continue
            stack.append(
                _IfChain(if_span=span, elifs=[], else_span=None, endif_span=None, kind=openers[kw])
            )
            continue
        if kw in {"elif", "else"} and stack:
            if kw == "elif":
                stack[-1].elifs.append(span)
            else:
                stack[-1].else_span = span
            continue
        if kw in closers and stack:
            wanted = closers[kw]
            # pop until matching opener (tolerate extra else/endif)
            idx = len(stack) - 1
            while idx >= 0 and stack[idx].kind != wanted:
                idx -= 1
            if idx < 0:
                continue
            chain = stack.pop(idx)
            chain.endif_span = span
            done.append(chain)
    return done


def _leading_sql(fragment: str) -> str:
    """Strip leading whitespace, SQL comments, and Jinja comments."""
    text = fragment
    while True:
        stripped = text.lstrip(" \t\r\f\v")
        if stripped.startswith("\n"):
            text = stripped[1:]
            continue
        if stripped.startswith("--"):
            nl = stripped.find("\n")
            text = "" if nl < 0 else stripped[nl + 1 :]
            continue
        if stripped.startswith("/*"):
            end = stripped.find("*/")
            text = "" if end < 0 else stripped[end + 2 :]
            continue
        if stripped.startswith("{#"):
            end = stripped.find("#}")
            text = "" if end < 0 else stripped[end + 2 :]
            continue
        return stripped


def _looks_like_statement(fragment: str) -> bool:
    return bool(_STMT_START.match(_leading_sql(fragment)))


def _looks_like_expression(fragment: str) -> bool:
    """True only for scalar SQL (function calls, CASE, literals, parenthesized expr).

    Statement and scripting verbs (GRANT, VALUES, WHILE, TABLE, …) must *not*
    match, including those written as ``NAME(``: the caller prefixes matching
    bodies with ``SELECT``, which would yield ``SELECT VALUES ...`` /
    ``SELECT WHILE ...`` and a parse error.
    """
    lead = _leading_sql(fragment)
    if not lead or _STMT_START.match(lead):
        return False
    return bool(_EXPR_START.match(lead))


def _plan_spans(text: str, spans: tuple[JinjaSpan, ...]) -> tuple[JinjaSpan, ...]:
    """Decide how if/else chains are masked so the result still parses as SQL.

    * Inline if/else (``FROM {% if x %}{{ ref('a') }}{% else %}...``) collapses
      to a single identifier.
    * Block if/else whose bodies are whole statements keep both branches and
      turn ``else``/``elif`` into ``;``.
    * Block if/else whose bodies are clauses (``WHERE``, ``AND``, …) keep the
      ``if`` body and space-fill the alternatives so a second WHERE does not
      appear.
    * ``{% docs %}`` / ``{% enddocs %}`` (prose, not SQL) is space-filled whole.
    * ``{% macro %}`` / ``{% call %}`` / block ``{% set %}`` bodies that are
      scalar expressions (``HASH(...)``, ``(col / 100)``, …) become
      ``SELECT <body>``. SQL statements including ``GRANT`` / ``TRUNCATE`` /
      ``USE`` are left untouched. A following statement is split with ``;``.
    """
    chains = _match_block_chains(spans)
    identifier_ranges: list[tuple[int, int]] = []
    space_ranges: list[tuple[int, int]] = []
    rewritten: list[JinjaSpan] = []

    for chain in chains:
        if chain.endif_span is None:
            continue
        if chain.kind == "docs":
            space_ranges.append((chain.if_span.start, chain.endif_span.end))
            continue
        if chain.kind in {"macro", "call", "set", "filter"}:
            body = text[chain.if_span.end : chain.endif_span.start]
            rest = text[chain.endif_span.end :]
            body_is_expr = _looks_like_expression(body)
            next_is_stmt = _looks_like_statement(rest)
            if body_is_expr:
                rewritten.append(
                    JinjaSpan(
                        start=chain.if_span.start,
                        end=chain.if_span.end,
                        kind="select",
                        text=chain.if_span.text,
                    )
                )
            if body.strip() and next_is_stmt:
                rewritten.append(
                    JinjaSpan(
                        start=chain.endif_span.start,
                        end=chain.endif_span.end,
                        kind="separator",
                        text=chain.endif_span.text,
                    )
                )
            continue
        if chain.kind != "if":
            continue
        has_alt = chain.else_span is not None or bool(chain.elifs)
        if not has_alt:
            continue
        tags = [chain.if_span, *chain.elifs, chain.endif_span]
        if chain.else_span is not None:
            tags.append(chain.else_span)
        if not all(_tag_is_block(text, t) for t in tags):
            identifier_ranges.append((chain.if_span.start, chain.endif_span.end))
            continue
        alt_tag = chain.elifs[0] if chain.elifs else chain.else_span
        assert alt_tag is not None
        if_body = text[chain.if_span.end : alt_tag.start]
        else_body = text[alt_tag.end : chain.endif_span.start]
        if _looks_like_statement(if_body) and _looks_like_statement(else_body):
            continue  # else/elif tags become ';' via _replacement_for
        space_ranges.append((alt_tag.start, chain.endif_span.end))

    covered: list[tuple[int, int]] = []
    planned: list[JinjaSpan] = []

    def _inside(start: int, end: int) -> bool:
        return any(start >= a and end <= b for a, b in covered)

    def _take(span: JinjaSpan) -> None:
        if _inside(span.start, span.end):
            return
        planned.append(span)
        covered.append((span.start, span.end))

    # Larger covering ranges first so nested tags inside `{% docs %}` are skipped.
    space_ranges.sort(key=lambda r: (r[0], -(r[1] - r[0])))
    for start, end in space_ranges:
        _take(JinjaSpan(start=start, end=end, kind="comment", text=text[start:end]))

    identifier_ranges.sort(key=lambda r: (r[0], -(r[1] - r[0])))
    for start, end in identifier_ranges:
        _take(JinjaSpan(start=start, end=end, kind="collapse", text=text[start:end]))

    rewritten.sort(key=lambda s: s.start)
    for span in rewritten:
        _take(span)

    for span in spans:
        _take(span)

    planned.sort(key=lambda s: s.start)
    return tuple(planned)


def _same_len_spaces(text: str) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in text)


def _same_len_identifier(text: str) -> str:
    """Valid unquoted identifier occupying the same columns as ``text``."""
    out: list[str] = []
    started = False
    for ch in text:
        if ch == "\n":
            out.append("\n")
            continue
        if not started:
            out.append("_")
            started = True
        else:
            out.append("x")
    return "".join(out)


def _same_len_separator(text: str) -> str:
    """Statement separator (``;``) plus spaces, newlines preserved."""
    out: list[str] = []
    placed = False
    for ch in text:
        if ch == "\n":
            out.append("\n")
            continue
        if not placed:
            out.append(";")
            placed = True
        else:
            out.append(" ")
    return "".join(out)


_SELECT_KW = "SELECT"


def _same_len_select(text: str) -> str:
    """Turn a Jinja tag into ``SELECT`` plus spaces so an expression body parses."""
    non_nl = sum(1 for ch in text if ch != "\n")
    if non_nl < len(_SELECT_KW):
        return _same_len_spaces(text)
    out: list[str] = []
    placed = 0
    for ch in text:
        if ch == "\n":
            out.append("\n")
            continue
        if placed < len(_SELECT_KW):
            out.append(_SELECT_KW[placed])
            placed += 1
        else:
            out.append(" ")
    return "".join(out)


def _replacement_for(span: JinjaSpan) -> str:
    if span.kind == "comment":
        return _same_len_spaces(span.text)
    if span.kind == "collapse":
        return _same_len_identifier(span.text)
    if span.kind == "select":
        return _same_len_select(span.text)
    if span.kind == "separator":
        return _same_len_separator(span.text)
    if span.kind == "statement":
        kw = _statement_keyword(span.text)
        if kw in {"else", "elif"}:
            return _same_len_separator(span.text)
        return _same_len_spaces(span.text)
    # expression
    name = _expression_name(span.text)
    if name in _DIRECTIVE_EXPR:
        return _same_len_spaces(span.text)
    return _same_len_identifier(span.text)
