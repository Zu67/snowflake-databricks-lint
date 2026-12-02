from __future__ import annotations

from pathlib import Path

import pytest

from sfdb_lint.api import lint_sql

FIXTURES = Path(__file__).parent / "fixtures"


def _expected_code(path: Path) -> str:
    return path.stem.split("_")[0].upper()


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.sql")), ids=lambda p: p.name)
def test_fixture_fires_named_rule(path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    code = _expected_code(path)
    findings = lint_sql(sql, filename=str(path))
    fired = {f.code for f in findings}
    assert code in fired, f"{path.name} should trigger {code}, got {sorted(fired)}"
