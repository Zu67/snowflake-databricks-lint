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


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.sql")), ids=lambda p: p.name)
def test_fixture_still_fires_inside_dbt_jinja(path: Path) -> None:
    """Every SFDB001-SFDB033 fixture still fires after a messy dbt header, with no SFDB000."""
    inner = path.read_text(encoding="utf-8")
    code = _expected_code(path)
    sql = (
        "{{ config(materialized='incremental', unique_key=['id', 'dt']) }}\n"
        "{# HASH(id) in a Jinja comment must not steal the fixture trap #}\n"
        f"{inner}"
    )
    findings = lint_sql(sql, filename=f"dbt_{path.name}")
    fired = {f.code for f in findings}
    assert "SFDB000" not in fired, f"{path.name} parsed as error under jinja=auto: {findings}"
    assert code in fired, (
        f"{path.name} should still trigger {code} through Jinja, got {sorted(fired)}"
    )
    hits = [f for f in findings if f.code == code]
    assert any(f.line >= 3 for f in hits), [(f.line, f.message[:80]) for f in hits]
