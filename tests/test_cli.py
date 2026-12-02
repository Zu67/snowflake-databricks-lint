from __future__ import annotations

import json
from pathlib import Path

from sfdb_lint.cli import main


def test_cli_json_on_file(tmp_path: Path, capsys) -> None:

    sql = tmp_path / "q.sql"
    sql.write_text("SELECT IFF(a > 0, 1, 0), HASH(a) FROM t;\n", encoding="utf-8")
    rc = main([str(sql), "--format", "json", "--no-color"])
    assert rc == 0  # IFF is info, HASH is warning — fail-on error
    out = capsys.readouterr().out
    payload = json.loads(out)
    codes = {row["code"] for row in payload}
    assert "SFDB003" in codes
    assert "SFDB029" in codes


def test_cli_error_exit(tmp_path: Path):
    sql = tmp_path / "q.sql"
    sql.write_text("SELECT * FROM TABLE(FLATTEN(input => arr));\n", encoding="utf-8")
    rc = main([str(sql), "--format", "json", "--no-color"])
    assert rc == 1


def test_cli_exit_zero(tmp_path: Path):
    sql = tmp_path / "q.sql"
    sql.write_text("SELECT * FROM TABLE(FLATTEN(input => arr));\n", encoding="utf-8")
    rc = main([str(sql), "--format", "json", "--exit-zero"])
    assert rc == 0


def test_cli_fail_on_warning(tmp_path: Path):
    sql = tmp_path / "q.sql"
    sql.write_text("SELECT HASH(a) FROM t;\n", encoding="utf-8")
    rc = main([str(sql), "--format", "json", "--fail-on", "warning"])
    assert rc == 1


def test_cli_sarif(tmp_path: Path, capsys):
    sql = tmp_path / "q.sql"
    sql.write_text("SELECT EQUAL_NULL(a, b) FROM t;\n", encoding="utf-8")
    out_file = tmp_path / "out.sarif"
    rc = main([str(sql), "--format", "sarif", "-o", str(out_file)])
    assert rc == 1
    payload = json.loads(out_file.read_text(encoding="utf-8"))
    assert payload["version"] == "2.1.0"
    results = payload["runs"][0]["results"]
    assert any(r["ruleId"] == "SFDB030" for r in results)
    rules = payload["runs"][0]["tool"]["driver"]["rules"]
    assert any(r["id"] == "SFDB001" for r in rules)


def test_cli_fix(tmp_path: Path):
    sql = tmp_path / "q.sql"
    sql.write_text("SELECT IFF(a > 0, 1, 0), EQUAL_NULL(a, b) FROM t;\n", encoding="utf-8")
    rc = main([str(sql), "--fix", "--format", "json", "--fail-on", "none"])
    assert rc == 0
    rewritten = sql.read_text(encoding="utf-8")
    assert "IFF(" not in rewritten
    assert "IF(" in rewritten
    assert "<=>" in rewritten


def test_cli_list_rules(capsys):
    rc = main(["--list-rules"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "SFDB001" in out
    assert "SFDB033" in out


def test_cli_explain(capsys):
    rc = main(["--explain", "SFDB005"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "calendar" in out.lower() or "elapsed" in out.lower()


def test_cli_select_ignore(tmp_path: Path, capsys):
    sql = tmp_path / "q.sql"
    sql.write_text("SELECT IFF(true, 1, 0), HASH(a) FROM t;\n", encoding="utf-8")
    rc = main([str(sql), "--select", "SFDB029", "--format", "json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert {row["code"] for row in payload} == {"SFDB029"}
