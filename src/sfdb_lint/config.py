from __future__ import annotations

import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None  # type: ignore[assignment]


FailOn = Literal["error", "warning", "info", "none"]
OutputFormat = Literal["text", "json", "sarif"]
JinjaMode = Literal["auto", "on", "off"]
Dialect = Literal["snowflake", "dbt"]

ALL_SENTINEL = "ALL"


@dataclass
class Config:
    select: frozenset[str] = field(default_factory=lambda: frozenset({ALL_SENTINEL}))
    ignore: frozenset[str] = field(default_factory=frozenset)
    fail_on: FailOn = "error"
    exclude: tuple[str, ...] = ()
    sql_globs: tuple[str, ...] = ("**/*.sql",)
    jinja: JinjaMode = "auto"
    dialect: Dialect = "snowflake"

    def allows(self, code: str) -> bool:
        selected = self.select
        if ALL_SENTINEL not in selected and code.upper() not in {s.upper() for s in selected}:
            return False
        return code.upper() not in {s.upper() for s in self.ignore}

    def merge(
        self,
        *,
        select: list[str] | None = None,
        ignore: list[str] | None = None,
        fail_on: FailOn | None = None,
        jinja: JinjaMode | None = None,
        dialect: Dialect | None = None,
    ) -> Config:
        cfg = self
        if select:
            cfg = replace(cfg, select=frozenset(s.strip().upper() for s in select if s.strip()))
        if ignore:
            cfg = replace(
                cfg,
                ignore=cfg.ignore | frozenset(s.strip().upper() for s in ignore if s.strip()),
            )
        if fail_on:
            cfg = replace(cfg, fail_on=fail_on)
        if dialect:
            cfg = replace(cfg, dialect=dialect)
            if dialect == "dbt" and jinja is None and cfg.jinja == "auto":
                cfg = replace(cfg, jinja="on")
        if jinja:
            cfg = replace(cfg, jinja=jinja)
        return cfg


def _as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    raise TypeError(f"expected string or list of strings, got {type(value).__name__}")


def config_from_mapping(data: dict[str, Any]) -> Config:
    select = _as_str_list(data.get("select")) or [ALL_SENTINEL]
    ignore = _as_str_list(data.get("ignore"))
    fail_on = str(data.get("fail-on") or data.get("fail_on") or "error").lower()
    if fail_on not in {"error", "warning", "info", "none"}:
        raise ValueError(f"invalid fail-on value: {fail_on}")
    exclude = tuple(_as_str_list(data.get("exclude")))
    sql_globs = _as_str_list(data.get("src")) or ["**/*.sql"]
    dialect_raw = str(data.get("dialect") or "snowflake").lower()
    if dialect_raw not in {"snowflake", "dbt"}:
        raise ValueError(f"invalid dialect value: {dialect_raw}")
    jinja_raw = str(data.get("jinja") or ("on" if dialect_raw == "dbt" else "auto")).lower()
    if jinja_raw in {"true", "1", "yes"}:
        jinja_raw = "on"
    elif jinja_raw in {"false", "0", "no"}:
        jinja_raw = "off"
    if jinja_raw not in {"auto", "on", "off"}:
        raise ValueError(f"invalid jinja value: {jinja_raw}")
    return Config(
        select=frozenset(s.upper() for s in select),
        ignore=frozenset(s.upper() for s in ignore),
        fail_on=fail_on,  # type: ignore[arg-type]
        exclude=exclude,
        sql_globs=tuple(sql_globs),
        jinja=jinja_raw,  # type: ignore[arg-type]
        dialect=dialect_raw,  # type: ignore[arg-type]
    )


def _read_toml(path: Path) -> dict[str, Any]:
    if tomllib is None:
        raise RuntimeError(f"Reading {path} requires Python 3.11+ or the tomli package")
    with path.open("rb") as fh:
        return tomllib.load(fh)


def load_config(start: Path | None = None, explicit: Path | None = None) -> Config:
    """Load [tool.sfdb-lint] from an explicit path or walking parents for pyproject.toml."""
    if explicit is not None:
        data = _read_toml(explicit)
        table = data.get("tool", {}).get("sfdb-lint", {})
        if not isinstance(table, dict):
            raise ValueError(f"{explicit} [tool.sfdb-lint] must be a table")
        return config_from_mapping(table)

    here = (start or Path.cwd()).resolve()
    if here.is_file():
        here = here.parent
    for directory in [here, *here.parents]:
        candidate = directory / "pyproject.toml"
        if candidate.is_file():
            data = _read_toml(candidate)
            table = data.get("tool", {}).get("sfdb-lint", {})
            if isinstance(table, dict) and table:
                return config_from_mapping(table)
    return Config()
