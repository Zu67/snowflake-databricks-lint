from __future__ import annotations

from collections.abc import Iterator

from sqlglot import exp
from sqlglot.tokens import Token, TokenType

from sfdb_lint.tokens import token_name


def walk_statements(statements: tuple[exp.Expression, ...]) -> Iterator[exp.Expression]:
    for stmt in statements:
        yield stmt
        yield from stmt.walk()


def command_sql(node: exp.Expression) -> str:
    if isinstance(node, exp.Command):
        this = node.args.get("this") or ""
        expression = node.args.get("expression") or ""
        return f"{this}{expression}".upper()
    return node.sql(dialect="snowflake").upper()


def is_keyword_command(node: exp.Expression, *phrases: str) -> bool:
    sql = " ".join(command_sql(node).split())
    return any(phrase.upper() in sql for phrase in phrases)


def dtype_name(dtype: exp.DataType | None) -> str:
    if dtype is None:
        return ""
    this = dtype.this
    if hasattr(this, "name"):
        return str(this.name)
    return str(this).upper()


def first_var_name(node: exp.Expression) -> str:
    ident = node.find(exp.Identifier)
    if ident is not None:
        return ident.name.upper()
    return node.sql().upper()


DATE_UNITS_NANO = {"NANOSECOND", "NANOSECONDS", "NS", "NSEC", "NSECS"}
DATE_UNITS_WEEK = {"WEEK", "WEEKS", "WK", "WEEKOFYEAR", "WOY", "WY", "WEEKISO"}
DATE_UNITS_CALENDAR = {
    "MONTH",
    "MONTHS",
    "MM",
    "MON",
    "MONS",
    "YEAR",
    "YEARS",
    "Y",
    "YY",
    "YYY",
    "YYYY",
    "YR",
    "YRS",
    "QUARTER",
    "QUARTERS",
    "QTR",
    "QTRS",
    "DAY",
    "DAYS",
    "DD",
    "D",
}


def normalize_unit(raw: str) -> str:
    return raw.strip(" \"'").upper()


def unit_from_node(node: exp.Expression | str | None) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return normalize_unit(node)
    if isinstance(node, exp.Var | exp.Identifier | exp.Literal | exp.Column):
        return normalize_unit(node.name if hasattr(node, "name") and node.name else node.sql())
    return normalize_unit(node.sql())


ORDER_STOP = {
    TokenType.LIMIT,
    TokenType.FETCH,
    TokenType.QUALIFY,
    TokenType.WINDOW,
    TokenType.HAVING,
    TokenType.UNION,
    TokenType.EXCEPT,
    TokenType.INTERSECT,
    TokenType.OFFSET,
}


def tokens_contain_nulls(tokens: list[Token]) -> bool:
    for i, tok in enumerate(tokens):
        if token_name(tok) == "NULLS" and i + 1 < len(tokens):
            nxt = tokens[i + 1].text.upper()
            if nxt in {"FIRST", "LAST"}:
                return True
    return False
