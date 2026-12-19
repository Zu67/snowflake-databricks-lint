from __future__ import annotations

from pathlib import Path

from sfdb_lint.api import lint_sql
from sfdb_lint.cli import main
from sfdb_lint.config import Config
from sfdb_lint.engine import apply_fixes, collect_sql_files, lint_source
from sfdb_lint.source import Source

EXAMPLES_DBT = Path(__file__).resolve().parents[1] / "examples" / "dbt"


def _codes(sql: str, **kwargs) -> list[str]:
    return [f.code for f in lint_sql(sql, filename="model.sql", **kwargs)]


def test_dbt_config_ref_does_not_emit_sfdb000() -> None:
    sql = """{{ config(materialized='table') }}
SELECT 1 AS x
FROM {{ ref('orders') }}
"""
    findings = lint_sql(sql, filename="orders.sql")
    assert [f.code for f in findings if f.code == "SFDB000"] == []


def test_dbt_source_and_comment() -> None:
    sql = """{# staging #}
SELECT * FROM {{ source('raw', 'customers') }}
"""
    assert "SFDB000" not in _codes(sql)


def test_dbt_traps_still_fire_with_accurate_lines() -> None:
    sql = """{{
  config(
    materialized='incremental'
  )
}}

SELECT
    HASH(customer_id, email) AS row_hash,
    DATEDIFF(month, start_date, CURRENT_DATE()) AS tenure
FROM {{ ref('subscriptions') }}
QUALIFY ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY start_date DESC) = 1
{% if is_incremental() %}
WHERE start_date > (SELECT max(start_date) FROM {{ this }})
{% endif %}
"""
    findings = lint_sql(sql, filename="subscriptions.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert "SFDB029" in codes  # HASH
    assert "SFDB005" in codes  # DATEDIFF
    assert "SFDB007" in codes  # QUALIFY

    by_code = {f.code: f for f in findings}
    assert by_code["SFDB029"].line == 8
    assert "HASH" in sql.splitlines()[by_code["SFDB029"].line - 1]
    assert by_code["SFDB005"].line == 9
    assert "DATEDIFF" in sql.splitlines()[by_code["SFDB005"].line - 1]
    assert by_code["SFDB007"].line == 11


def test_dbt_no_false_identifier_case_on_jinja_strings() -> None:
    sql = "SELECT * FROM {{ ref('orders') }}\n"
    findings = lint_sql(sql, filename="m.sql")
    assert "SFDB017" not in {f.code for f in findings}
    assert "SFDB000" not in {f.code for f in findings}


def test_dbt_flatten_equal_null_loop_and_macro() -> None:
    sql = """{{ config(materialized='view') }}
{% set methods = ['card', 'cash'] %}
SELECT
    {% for method in methods %}
    SUM(IFF(payment_method = '{{ method }}', amount, 0)) AS {{ method }}_amount,
    {% endfor %}
    EQUAL_NULL(a, b) AS same_sku,
    f.value
FROM {{ ref('orders') }} o,
    LATERAL FLATTEN(input => o.items) f
"""
    codes = set(_codes(sql))
    assert "SFDB000" not in codes
    assert "SFDB003" in codes  # IFF
    assert "SFDB030" in codes  # EQUAL_NULL
    assert "SFDB001" in codes  # FLATTEN


def test_dbt_block_if_else_full_selects() -> None:
    sql = """{% if is_incremental() %}
SELECT HASH(id) FROM {{ ref('cur') }}
{% else %}
SELECT HASH(id) FROM {{ ref('hist') }}
{% endif %}
"""
    findings = lint_sql(sql, filename="incr.sql")
    hashes = [f for f in findings if f.code == "SFDB029"]
    assert "SFDB000" not in {f.code for f in findings}
    assert len(hashes) == 2
    assert hashes[0].line == 2
    assert hashes[1].line == 4


def test_no_jinja_still_reports_parse_error() -> None:
    sql = "SELECT * FROM {{ ref('orders') }}\n"
    findings = lint_sql(sql, filename="m.sql", jinja="off")
    assert any(f.code == "SFDB000" for f in findings)


def test_fix_preserves_jinja() -> None:
    sql = "SELECT IFF(a > 0, 1, 0) FROM {{ ref('t') }}\n"
    src = Source(filename="m.sql", text=sql)
    findings = lint_source(src)
    new_text, n = apply_fixes(src, findings)
    assert n > 0
    assert "{{ ref('t') }}" in new_text
    assert "IFF(" not in new_text
    assert "IF(" in new_text


def test_bundled_dbt_examples_have_traps_but_no_parse_errors() -> None:
    assert EXAMPLES_DBT.is_dir()
    files = list(EXAMPLES_DBT.rglob("*.sql"))
    assert len(files) >= 3
    parse_errors: list[str] = []
    codes: set[str] = set()
    for path in files:
        for finding in lint_sql(path.read_text(encoding="utf-8"), filename=str(path)):
            codes.add(finding.code)
            if finding.code == "SFDB000":
                parse_errors.append(f"{path.name}:{finding.line} {finding.message}")
    assert parse_errors == []
    # Real Snowflake→Databricks traps in the bundled models.
    assert {"SFDB001", "SFDB005", "SFDB029", "SFDB030"} <= codes


def test_collect_skips_dbt_target_dir(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "ok.sql").write_text("SELECT 1;\n", encoding="utf-8")
    target = tmp_path / "target" / "compiled"
    target.mkdir(parents=True)
    (target / "compiled.sql").write_text("SELECT HASH(1);\n", encoding="utf-8")
    files = collect_sql_files([tmp_path], Config())
    names = [p.name for p in files]
    assert "ok.sql" in names
    assert "compiled.sql" not in names


def test_cli_dbt_summary(tmp_path: Path, capsys) -> None:
    model = tmp_path / "fct.sql"
    model.write_text(
        "{{ config(materialized='table') }}\n"
        "SELECT HASH(a), DATEDIFF(month, d1, d2) FROM {{ ref('t') }};\n",
        encoding="utf-8",
    )
    rc = main([str(model), "--summary", "--no-color"])
    assert rc == 0  # HASH/DATEDIFF are warnings; fail-on error
    out = capsys.readouterr().out
    assert "Migration backlog" in out
    assert "SFDB029" in out
    assert "SFDB005" in out
    assert "By rule" in out
    assert "By file" in out
    assert "SFDB000" not in out
