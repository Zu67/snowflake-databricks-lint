from __future__ import annotations

from pathlib import Path

import pytest

from sfdb_lint.api import lint_sql

FIXTURES = Path(__file__).parent / "fixtures"

# Two-line dbt header prepended in the Jinja wrap test. Findings in `inner`
# must reappear at original_line + HEADER_LINES (and the same column).
_DBT_HEADER = (
    "{{ config(materialized='incremental', unique_key=['id', 'dt']) }}\n"
    "{# HASH(id) in a Jinja comment must not steal the fixture trap #}\n"
)
_HEADER_LINES = _DBT_HEADER.count("\n")


def _expected_code(path: Path) -> str:
    return path.stem.split("_")[0].upper()


def test_there_are_33_semantic_rule_fixtures() -> None:
    files = sorted(FIXTURES.glob("*.sql"))
    codes = [_expected_code(p) for p in files]
    assert codes == [f"SFDB{i:03d}" for i in range(1, 34)]


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.sql")), ids=lambda p: p.name)
def test_fixture_fires_named_rule(path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    code = _expected_code(path)
    findings = lint_sql(sql, filename=str(path))
    fired = {f.code for f in findings}
    assert code in fired, f"{path.name} should trigger {code}, got {sorted(fired)}"


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.sql")), ids=lambda p: p.name)
def test_fixture_still_fires_inside_dbt_jinja(path: Path) -> None:
    """All 33 SFDB001-SFDB033 fixtures still fire after a dbt header, with no SFDB000.

    Each original finding for the fixture's rule must reappear at the exact
    shifted line/column (header is two lines, so line N -> line N+2).
    """
    assert _HEADER_LINES == 2
    inner = path.read_text(encoding="utf-8")
    code = _expected_code(path)
    sql = _DBT_HEADER + inner
    bare = [f for f in lint_sql(inner, filename=str(path)) if f.code == code]
    assert bare, f"{path.name} should trigger {code} without Jinja"
    wrapped = lint_sql(sql, filename=f"dbt_{path.name}")
    fired = {f.code for f in wrapped}
    assert "SFDB000" not in fired, f"{path.name} parsed as error under jinja=auto: {wrapped}"
    wrap_hits = [f for f in wrapped if f.code == code]
    expected = {(f.line + _HEADER_LINES, f.col) for f in bare}
    actual = {(f.line, f.col) for f in wrap_hits}
    assert actual == expected, (
        f"{path.name}: {code} findings did not shift by {_HEADER_LINES} lines "
        f"(expected {sorted(expected)}, got {sorted(actual)})"
    )
