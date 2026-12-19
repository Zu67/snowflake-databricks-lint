from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlglot.dialects.snowflake import Snowflake
from sqlglot.tokens import Token, TokenType

from sfdb_lint.source import Source

_TOKENIZER = Snowflake.tokenizer_class()


def tokenize(sql: str) -> list[Token]:
    return _TOKENIZER.tokenize(sql)


def token_name(token: Token) -> str:
    return token.text.upper()


_IDENT_TOKEN_NAMES = frozenset(
    {
        "VAR",
        "IDENTIFIER",
        "TABLE_ALIAS",
        "COLUMN",
        "SCHEMA",
        "DATABASE",
        "CATALOG",
    }
)


def is_ident(token: Token) -> bool:
    """True for identifier-like tokens. Names only: sqlglot TokenType members vary by version."""
    return token.token_type.name in _IDENT_TOKEN_NAMES


@dataclass(frozen=True, slots=True)
class CallSite:
    name: str
    name_token: Token
    open_paren: Token
    close_paren: Token
    arg_tokens: tuple[tuple[Token, ...], ...]
    start: int
    end: int  # exclusive

    def source_slice(self, source: Source) -> str:
        return source.text[self.start : self.end]

    def arg_texts(self, source: Source) -> list[str]:
        texts: list[str] = []
        for arg in self.arg_tokens:
            if not arg:
                texts.append("")
                continue
            start = arg[0].start
            end = arg[-1].end + 1
            texts.append(source.text[start:end].strip())
        return texts


def _matching_paren(tokens: Sequence[Token], open_idx: int) -> int | None:
    if open_idx >= len(tokens) or tokens[open_idx].token_type != TokenType.L_PAREN:
        return None
    depth = 0
    for i in range(open_idx, len(tokens)):
        tok = tokens[i]
        if tok.token_type == TokenType.L_PAREN:
            depth += 1
        elif tok.token_type == TokenType.R_PAREN:
            depth -= 1
            if depth == 0:
                return i
    return None


def _split_args(tokens: Sequence[Token], inner: Sequence[Token]) -> tuple[tuple[Token, ...], ...]:
    if not inner:
        return ()
    args: list[tuple[Token, ...]] = []
    current: list[Token] = []
    depth = 0
    for tok in inner:
        if tok.token_type == TokenType.L_PAREN:
            depth += 1
            current.append(tok)
        elif tok.token_type == TokenType.R_PAREN:
            depth -= 1
            current.append(tok)
        elif tok.token_type == TokenType.COMMA and depth == 0:
            args.append(tuple(current))
            current = []
        else:
            current.append(tok)
    args.append(tuple(current))
    return tuple(args)


def find_calls(tokens: Sequence[Token], names: Iterable[str]) -> list[CallSite]:
    """Return NAME(...) call sites. Names are matched case-insensitively."""
    wanted = {n.upper() for n in names}
    sites: list[CallSite] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if (
            tok.text.upper() in wanted
            and i + 1 < n
            and tokens[i + 1].token_type == TokenType.L_PAREN
        ):
            close = _matching_paren(tokens, i + 1)
            if close is not None:
                inner = tokens[i + 2 : close]
                sites.append(
                    CallSite(
                        name=tok.text.upper(),
                        name_token=tok,
                        open_paren=tokens[i + 1],
                        close_paren=tokens[close],
                        arg_tokens=_split_args(tokens, inner),
                        start=tok.start,
                        end=tokens[close].end + 1,
                    )
                )
                i = close + 1
                continue
        i += 1
    return sites


def find_name_tokens(tokens: Sequence[Token], names: Iterable[str]) -> list[Token]:
    wanted = {n.upper() for n in names}
    return [tok for tok in tokens if tok.text.upper() in wanted]


def next_nontrivial(tokens: Sequence[Token], idx: int) -> Token | None:
    if idx + 1 < len(tokens):
        return tokens[idx + 1]
    return None


def clause_end(tokens: Sequence[Token], start: int, stop_types: set[TokenType]) -> int:
    """Index of the first token at depth 0 whose type is in stop_types, else len."""
    depth = 0
    for i in range(start, len(tokens)):
        tok = tokens[i]
        if tok.token_type == TokenType.L_PAREN:
            depth += 1
        elif tok.token_type == TokenType.R_PAREN:
            if depth == 0:
                return i
            depth -= 1
        elif (depth == 0 and tok.token_type in stop_types) or (
            depth == 0 and tok.token_type == TokenType.SEMICOLON
        ):
            return i
    return len(tokens)
