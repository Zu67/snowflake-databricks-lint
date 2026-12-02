from __future__ import annotations

from pathlib import Path

import pytest

from sfdb_lint.api import lint_sql
from sfdb_lint.models import Finding

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def codes(findings: list[Finding]) -> list[str]:
    return [f.code for f in findings]


def lint(sql: str, *, ignore: list[str] | None = None) -> list[Finding]:
    return lint_sql(sql, filename="test.sql", ignore=ignore)


@pytest.fixture
def examples_dir() -> Path:
    return EXAMPLES
