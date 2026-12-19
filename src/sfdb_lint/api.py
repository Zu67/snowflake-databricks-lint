from __future__ import annotations

from pathlib import Path

from sfdb_lint.config import Config
from sfdb_lint.engine import lint_files, lint_source
from sfdb_lint.models import Finding
from sfdb_lint.source import Source


def lint_sql(
    sql: str,
    *,
    filename: str = "<stdin>",
    select: list[str] | None = None,
    ignore: list[str] | None = None,
    jinja: str | None = None,
    dialect: str | None = None,
) -> list[Finding]:
    """Lint a Snowflake SQL string. Usable from notebooks and other Python code.

    Jinja/dbt templating is masked automatically when detected (``jinja="auto"``).
    Pass ``jinja="off"`` to see raw parse errors, or ``dialect="dbt"`` to always mask.

    >>> from sfdb_lint import lint_sql
    >>> findings = lint_sql("SELECT IFF(a > 0, 1, 0) FROM t")
    >>> [f.code for f in findings]
    ['SFDB003']
    """
    config = Config().merge(
        select=select,
        ignore=ignore,
        jinja=jinja,  # type: ignore[arg-type]
        dialect=dialect,  # type: ignore[arg-type]
    )
    return lint_source(Source(filename=filename, text=sql), config)


def lint_path(path: str | Path, *, ignore: list[str] | None = None) -> list[Finding]:
    """Lint a .sql file or a directory of them."""
    config = Config().merge(ignore=ignore)
    return lint_files([Path(path)], config)


def lint_paths(paths: list[str | Path], *, ignore: list[str] | None = None) -> list[Finding]:
    config = Config().merge(ignore=ignore)
    return lint_files([Path(p) for p in paths], config)
