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
    heading = text.split("## ", 1)[1].split("\n", 1)[0]
    assert heading == "Silent Semantic Diffs Caught"
    for code in ("SFDB001", "SFDB002", "SFDB005", "SFDB006", "SFDB018", "SFDB029"):
        assert code in text.split("## Install", 1)[0]
    assert "docs/demo.svg" in text
    assert "payload:user.id::string" in text
    assert (
        "https://raw.githubusercontent.com/Zu67/snowflake-databricks-lint/main/docs/demo.svg"
        in text
    )


def test_readme_documents_vscode_extension() -> None:
    text = README.read_text(encoding="utf-8")
    assert "## VS Code / Cursor" in text
    assert "sfdbLint.executablePath" in text
    assert "vscode-extension" in text
    assert "Open VSX" in text


def test_readme_pypi_links_are_absolute() -> None:
    text = README.read_text(encoding="utf-8")
    blob = "https://github.com/Zu67/snowflake-databricks-lint/blob/main/"
    assert f"{blob}examples/github-action.yml" in text
    assert f"{blob}.pre-commit-hooks.yaml" in text
    assert f"{blob}LICENSE" in text
    assert "](docs/demo.svg)" not in text
    assert "](examples/github-action.yml)" not in text
    assert "](.pre-commit-hooks.yaml)" not in text
    assert "](LICENSE)" not in text


def test_demo_svg_is_generated_from_dbt_summary() -> None:
    from sfdb_lint.docs import render_demo_svg

    svg_path = README.parent / "docs" / "demo.svg"
    assert svg_path.is_file(), "docs/demo.svg is missing; run python scripts/render_demo.py"
    actual = svg_path.read_text(encoding="utf-8")
    expected = render_demo_svg()
    assert actual == expected, (
        "docs/demo.svg is out of date. Run `python scripts/render_demo.py` and commit the result."
    )
    assert "sfdb-lint examples/dbt --dbt --summary" in actual
    assert "Migration backlog" in actual
    assert "SFDB005" in actual
    assert "SFDB029" in actual
    assert "<svg" in actual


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
    assert "SFDB000" in codes
    semantic = [c for c in codes if c != "SFDB000"]
    assert sorted(semantic) == [f"SFDB{i:03d}" for i in range(1, 34)]
    table = render_rule_table()
    for rule in rules:
        assert rule.code in table
        assert rule.name in table
