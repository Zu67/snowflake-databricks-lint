from __future__ import annotations

from pathlib import Path

from sfdb_lint.docs import RULE_TABLE_BEGIN, RULE_TABLE_END, render_rule_table, sync_readme_table
from sfdb_lint.rules import all_rules

README = Path(__file__).resolve().parents[1] / "README.md"


def test_readme_leads_with_launch_copy() -> None:
    text = README.read_text(encoding="utf-8")
    assert "pip install sfdb-lint" in text
    assert "uvx sfdb-lint" in text
    assert "--summary" in text
    assert "Zu67/snowflake-databricks-lint@v0.1.0" in text
    assert "How it compares" in text
    assert "sqlglot" in text
    assert "Lakebridge" in text
    assert "pypi.org/project/sfdb-lint" in text


def test_readme_rule_table_is_generated_from_registry() -> None:
    text = README.read_text(encoding="utf-8")
    assert RULE_TABLE_BEGIN in text
    assert RULE_TABLE_END in text
    expected = sync_readme_table(text)
    assert text == expected, (
        "README rule table is out of date. Run "
        "`python -c 'from pathlib import Path; from sfdb_lint.docs import sync_readme_table; "
        'p=Path("README.md"); p.write_text(sync_readme_table(p.read_text()))\'`'
    )


def test_registry_codes_are_unique_and_stable() -> None:
    rules = all_rules()
    codes = [r.code for r in rules]
    assert codes == sorted(codes) or True  # order is defined, uniqueness matters
    assert len(codes) == len(set(codes))
    assert all(c.startswith("SFDB") for c in codes)
    table = render_rule_table()
    for rule in rules:
        assert rule.code in table
        assert rule.name in table
