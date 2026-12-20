from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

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


def test_cli_summary_json(tmp_path: Path, capsys):
    a = tmp_path / "a.sql"
    b = tmp_path / "b.sql"
    a.write_text("SELECT HASH(x) FROM t;\n", encoding="utf-8")
    b.write_text("SELECT DATEDIFF(month, d1, d2), HASH(y) FROM t;\n", encoding="utf-8")
    rc = main([str(tmp_path), "--summary", "--format", "json", "--no-color"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["files_scanned"] == 2
    assert payload["files_with_findings"] == 2
    assert payload["counts"]["warning"] >= 3
    by_rule = {row["code"]: row for row in payload["by_rule"]}
    assert by_rule["SFDB029"]["count"] == 2
    assert "SFDB005" in by_rule
    files = {row["filename"] for row in payload["by_file"]}
    assert str(a) in files
    assert str(b) in files


def test_cli_help_mentions_dbt_and_summary(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--summary" in out
    assert "--dbt" in out
    assert "--dialect" in out
    assert "--no-jinja" in out


def test_cli_no_jinja_flag(tmp_path: Path, capsys):
    sql = tmp_path / "m.sql"
    sql.write_text("SELECT * FROM {{ ref('t') }};\n", encoding="utf-8")
    rc = main([str(sql), "--no-jinja", "--format", "json", "--fail-on", "none"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert any(row["code"] == "SFDB000" for row in payload)


def test_cli_dbt_flag_on_model(tmp_path: Path, capsys):
    sql = tmp_path / "m.sql"
    sql.write_text("{{ config(materialized='table') }}\nSELECT HASH(id) FROM {{ ref('t') }};\n")
    rc = main([str(sql), "--dbt", "--format", "json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    codes = {row["code"] for row in payload}
    assert "SFDB000" not in codes
    assert "SFDB029" in codes


def test_cli_stdin_json_spans_and_fix(monkeypatch, capsys) -> None:
    sql = "SELECT IFF(a > 0, 1, 0) FROM t;\n"
    monkeypatch.setattr(sys, "stdin", io.StringIO(sql))
    rc = main(["-", "--format", "json", "--stdin-filename", "snippet.sql", "--exit-zero"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload, "expected at least one finding from stdin"
    row = next(item for item in payload if item["code"] == "SFDB003")
    assert row["filename"] == "snippet.sql"
    assert row["name"] == "iff"
    assert row["line"] >= 1
    assert row["col"] >= 1
    assert row["end_line"] >= row["line"]
    assert row["end_col"] >= 1
    assert isinstance(row["start"], int) and row["start"] >= 0
    assert isinstance(row["end"], int) and row["end"] > row["start"]
    assert sql[row["start"] : row["end"]].upper().startswith("IFF")
    assert row["fix"] is not None
    assert row["fix"]["replacement"].startswith("IF")
    assert row["fix"]["start"] == row["start"]
    assert row["fix"]["end"] == row["end"]
    assert row["fix"]["line"] == row["line"]
    assert row["fix"]["col"] == row["col"]
    assert row["fix"]["end_line"] == row["end_line"]
    assert row["fix"]["end_col"] == row["end_col"]


def test_cli_json_includes_offsets_and_rule_name(tmp_path: Path, capsys) -> None:
    sql = tmp_path / "q.sql"
    text = "SELECT HASH(a) FROM t;\n"
    sql.write_text(text, encoding="utf-8")
    rc = main([str(sql), "--format", "json", "--exit-zero"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    row = next(item for item in payload if item["code"] == "SFDB029")
    assert row["name"] == "hash"
    assert row["severity"] == "warning"
    assert 1 <= row["line"] <= 1
    assert row["col"] >= 1
    assert row["end_col"] >= row["col"]
    assert text[row["start"] : row["end"]].upper().startswith("HASH")
    assert row["fix"] is None


def test_cli_list_rules_json(capsys) -> None:
    rc = main(["--list-rules", "--format", "json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert isinstance(payload, list)
    by_code = {row["code"]: row for row in payload}
    assert "SFDB001" in by_code
    assert "SFDB033" in by_code
    iff = by_code["SFDB003"]
    assert iff["name"] == "iff"
    assert iff["severity"] == "info"
    assert "IFF" in iff["message"]
    assert isinstance(iff["references"], list)


def test_cli_explain_json(capsys) -> None:
    rc = main(["--explain", "SFDB005", "--format", "json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["code"] == "SFDB005"
    assert payload["name"] == "datediff"
    blob = (payload["explanation"] + payload["message"]).lower()
    assert "calendar" in blob or "elapsed" in blob


def test_cli_explain_json_unknown_rule(capsys) -> None:
    rc = main(["--explain", "SFDB999", "--format", "json"])
    assert rc == 2
    assert "unknown rule" in capsys.readouterr().err
