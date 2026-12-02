from __future__ import annotations

from pathlib import Path

from sfdb_lint.api import lint_path, lint_sql
from sfdb_lint.config import Config, config_from_mapping
from sfdb_lint.docs import render_rule_table, sync_readme_table
from sfdb_lint.engine import apply_fixes, lint_source
from sfdb_lint.source import Source


def test_notebook_api_smoke():
    findings = lint_sql("SELECT TOP 5 * FROM t")
    assert any(f.code == "SFDB020" for f in findings)


def test_apply_fixes_iff_and_equal_null():
    src = Source(
        filename="t.sql",
        text="SELECT IFF(x, 1, 0) AS flag, EQUAL_NULL(a, b) AS same FROM t;\n",
    )
    findings = lint_source(src)
    new_text, n = apply_fixes(src, findings)
    assert n > 0
    assert "IFF" not in new_text
    assert "IF(x, 1, 0)" in new_text
    assert "<=>" in new_text


def test_config_ignore():
    cfg = config_from_mapping({"ignore": ["SFDB003", "sfdb017"], "fail-on": "warning"})
    assert cfg.fail_on == "warning"
    assert not cfg.allows("SFDB003")
    assert cfg.allows("SFDB001")


def test_select_subset():
    cfg = Config().merge(select=["SFDB001"])
    src = Source(
        filename="t.sql",
        text="SELECT IFF(true, 1, 0), HASH(a) FROM t, LATERAL FLATTEN(input => arr) f;",
    )
    findings = lint_source(src, cfg)
    assert {f.code for f in findings} == {"SFDB001"}


def test_readme_table_markers_roundtrip(tmp_path: Path):
    fake = "# Title\n\n<!-- begin-rule-table -->\n\nOLD\n\n<!-- end-rule-table -->\n"
    updated = sync_readme_table(fake)
    table = render_rule_table()
    assert table.strip() in updated
    assert "OLD" not in updated
    assert "SFDB005" in updated


def test_lint_path_directory(tmp_path: Path):
    (tmp_path / "a.sql").write_text("SELECT HASH(1);\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("SELECT HASH(1);\n", encoding="utf-8")
    findings = lint_path(tmp_path)
    assert any(f.code == "SFDB029" for f in findings)
    assert all(f.filename.endswith(".sql") for f in findings)
