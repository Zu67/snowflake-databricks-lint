"""Real-world dbt Jinja edge cases: parse, line numbers, false positives."""

from __future__ import annotations

from pathlib import Path

import pytest

from sfdb_lint.api import lint_sql
from sfdb_lint.engine import apply_fixes, lint_source
from sfdb_lint.jinja import mask_jinja
from sfdb_lint.source import Source

EXAMPLES_DBT = Path(__file__).resolve().parents[1] / "examples" / "dbt"

MESSY_INCREMENTAL = """{{
  config(
    materialized='incremental',
    unique_key=['id', 'dt']
  )
}}

{# HASH(id) in a Jinja comment must not fire #}

{% set cols = ['user', 'device', 'geo'] %}

-- SQL line comment with HASH(id) must not fire
select
    HASH({{ ref('customers') }}.id, {{ source('raw', 'events') }}.email) as row_hash,
    DATEDIFF(month, {{ ref('customers') }}.start_dt, current_date()) as tenure,
    IFF({{ source('raw', 'events') }}.status = 'x', 1, 0) as flag,
    NVL({{ ref('customers') }}.name, 'unknown') as name,
    payload:user.id::string as user_id,
    f.value,
    {% for col in cols %}
    payload:{{ col }}.id::string as {{ col }}_id{% if not loop.last %},{% endif %}
    {% endfor %}
from {{ ref('customers') }} c,
    lateral flatten(input => {{ ref('customers') }}.items) f
qualify row_number() over (
    partition by c.id
    order by c.ts desc
) = 1
{% if is_incremental() %}
where c.updated_at > (select max(updated_at) from {{ this }})
{% endif %}
/* block comment with FLATTEN(input => x) and QUALIFY */
"""


def _codes(sql: str, **kwargs) -> list[str]:
    return [f.code for f in lint_sql(sql, filename="model.sql", **kwargs)]


def _assert_layout(original: str, masked: str) -> None:
    assert len(masked) == len(original)
    assert [i for i, ch in enumerate(original) if ch == "\n"] == [
        i for i, ch in enumerate(masked) if ch == "\n"
    ]
    assert "{{" not in masked
    assert "{%" not in masked
    assert "{#" not in masked


def _line_has(sql: str, line: int, needle: str) -> bool:
    lines = sql.splitlines()
    if not 1 <= line <= len(lines):
        return False
    return needle.lower() in lines[line - 1].lower()


def test_multiline_config_unique_key_list_no_parse_error() -> None:
    sql = MESSY_INCREMENTAL
    result = mask_jinja(sql)
    _assert_layout(sql, result.text)
    findings = lint_sql(sql, filename="fct_events.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert "SFDB029" in codes
    assert "SFDB005" in codes
    assert "SFDB003" in codes
    assert "SFDB002" in codes
    assert "SFDB001" in codes
    assert "SFDB007" in codes
    assert "SFDB018" in codes


def test_traps_keep_original_line_numbers() -> None:
    sql = MESSY_INCREMENTAL
    by_code = {f.code: f for f in lint_sql(sql, filename="fct_events.sql")}
    assert _line_has(sql, by_code["SFDB029"].line, "HASH")
    assert _line_has(sql, by_code["SFDB005"].line, "DATEDIFF")
    assert _line_has(sql, by_code["SFDB003"].line, "IFF")
    assert _line_has(sql, by_code["SFDB001"].line, "FLATTEN")
    assert _line_has(sql, by_code["SFDB007"].line, "QUALIFY")
    colon = [f for f in lint_sql(sql, filename="fct_events.sql") if f.code == "SFDB002"]
    assert colon
    assert all(f.line > 1 for f in colon)
    assert any(_line_has(sql, f.line, "payload:") or _line_has(sql, f.line, ":") for f in colon)


def test_for_loop_if_not_loop_last_comma() -> None:
    sql = """{% set cols = ['id', 'name', 'email'] %}
SELECT
    {% for col in cols %}
        {{ col }}{% if not loop.last %},{% endif %}
    {% endfor %}
FROM {{ ref('users') }}
"""
    result = mask_jinja(sql)
    _assert_layout(sql, result.text)
    assert "SFDB000" not in _codes(sql)


def test_hash_inside_loop_with_loop_last_comma() -> None:
    sql = """{% set cols = ['id', 'email'] %}
SELECT
    {% for col in cols %}
        HASH({{ col }}) AS {{ col }}_h{% if not loop.last %},{% endif %}
    {% endfor %}
FROM {{ ref('users') }}
"""
    findings = lint_sql(sql, filename="loop.sql")
    hashes = [f for f in findings if f.code == "SFDB029"]
    assert "SFDB000" not in {f.code for f in findings}
    assert hashes
    assert _line_has(sql, hashes[0].line, "HASH")


def test_ref_source_this_inside_functions() -> None:
    sql = """SELECT
    HASH({{ ref('customers') }}.id, {{ source('raw', 'events') }}.email) AS h,
    DATEDIFF(day, {{ this }}.start_dt, CURRENT_DATE()) AS d,
    IFF({{ var('live') }}, 1, 0) AS live,
    NVL({{ ref('customers') }}.name, 'x') AS name
FROM {{ ref('customers') }}
"""
    findings = lint_sql(sql, filename="nested.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert "SFDB029" in codes
    assert "SFDB005" in codes
    assert "SFDB003" in codes
    by_code = {f.code: f for f in findings}
    assert _line_has(sql, by_code["SFDB029"].line, "HASH")
    assert _line_has(sql, by_code["SFDB005"].line, "DATEDIFF")
    assert _line_has(sql, by_code["SFDB003"].line, "IFF")


def test_mixed_jinja_and_sql_comments_are_not_false_positives() -> None:
    sql = """{# Jinja: HASH(id) DATEDIFF(month, a, b) FLATTEN QUALIFY #}
-- SQL line comment HASH(id) should not fire
SELECT
    HASH(id) AS h, -- this HASH should fire
    DATEDIFF(day, a, b) AS d
FROM t
/* block comment with FLATTEN(input => x) and QUALIFY */
"""
    findings = lint_sql(sql, filename="comments.sql")
    codes = [f.code for f in findings]
    assert "SFDB000" not in codes
    assert codes.count("SFDB029") == 1
    assert codes.count("SFDB005") == 1
    assert "SFDB001" not in codes
    assert "SFDB007" not in codes
    hash_hit = next(f for f in findings if f.code == "SFDB029")
    assert _line_has(sql, hash_hit.line, "HASH(id) AS h")


def test_inline_incremental_where_with_this() -> None:
    sql = """SELECT HASH(id) FROM {{ ref('t') }}
{% if is_incremental() %} WHERE updated_at > (SELECT MAX(updated_at) FROM {{ this }}) {% endif %}
"""
    findings = lint_sql(sql, filename="incr.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert "SFDB029" in codes
    assert _line_has(sql, next(f for f in findings if f.code == "SFDB029").line, "HASH")


def test_block_incremental_where() -> None:
    sql = """SELECT HASH(id) FROM {{ ref('t') }}
{% if is_incremental() %}
WHERE updated_at > (SELECT MAX(updated_at) FROM {{ this }})
{% endif %}
"""
    assert "SFDB000" not in _codes(sql)
    assert "SFDB029" in _codes(sql)


def test_incremental_and_predicate() -> None:
    sql = """SELECT HASH(id) FROM {{ ref('t') }}
WHERE status = 'active'
{% if is_incremental() %}
  AND updated_at > (SELECT MAX(updated_at) FROM {{ this }})
{% endif %}
"""
    assert "SFDB000" not in _codes(sql)
    assert "SFDB029" in _codes(sql)


def test_flatten_qualify_nulls_last_with_jinja() -> None:
    sql = """SELECT f.value, payload:user.id::string
FROM {{ ref('orders') }} o,
    LATERAL FLATTEN(input => {{ ref('orders') }}.items) f
QUALIFY ROW_NUMBER() OVER (PARTITION BY o.id ORDER BY o.ts DESC NULLS LAST) = 1
"""
    findings = lint_sql(sql, filename="flat.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert "SFDB001" in codes
    assert "SFDB002" in codes
    assert "SFDB007" in codes
    assert "SFDB018" not in codes  # explicit NULLS LAST
    colon = next(f for f in findings if f.code == "SFDB002")
    assert _line_has(sql, colon.line, "payload:")
    flatten = next(f for f in findings if f.code == "SFDB001")
    assert _line_has(sql, flatten.line, "FLATTEN")


def test_docs_block_is_not_sql() -> None:
    sql = """{% docs table_desc %}
HASH is used as a fingerprint. DATEDIFF months.
{% enddocs %}
SELECT HASH(id) FROM {{ ref('t') }}
"""
    findings = lint_sql(sql, filename="docs.sql")
    codes = [f.code for f in findings]
    assert "SFDB000" not in codes
    assert codes.count("SFDB029") == 1
    hit = next(f for f in findings if f.code == "SFDB029")
    assert _line_has(sql, hit.line, "SELECT HASH")


def test_call_statement_then_select_no_parse_error() -> None:
    sql = """{% call statement('max_ts', fetch_result=True) %}
    SELECT MAX(updated_at) FROM {{ this }}
{% endcall %}
SELECT HASH(id) FROM {{ ref('t') }}
WHERE updated_at > '{{ load_result("max_ts")["data"][0][0] }}'
"""
    findings = lint_sql(sql, filename="call.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert "SFDB029" in codes
    result = mask_jinja(sql)
    _assert_layout(sql, result.text)
    assert ";" in result.text


def test_expression_macro_then_select_no_parse_error() -> None:
    sql = """{% macro scd_hash(cols) %}
    HASH({{ cols | join(', ') }})
{% endmacro %}
SELECT {{ scd_hash(['id','email']) }} AS h FROM {{ ref('t') }}
"""
    findings = lint_sql(sql, filename="macro.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    hashes = [f for f in findings if f.code == "SFDB029"]
    assert hashes
    assert _line_has(sql, hashes[0].line, "HASH")
    result = mask_jinja(sql)
    _assert_layout(sql, result.text)
    assert result.text.lstrip().startswith("SELECT")
    assert ";" in result.text


@pytest.mark.parametrize(
    "verb,body",
    [
        ("GRANT", "GRANT SELECT ON TABLE {{ this }} TO ROLE analyst"),
        ("TRUNCATE", "TRUNCATE TABLE {{ ref('events') }}"),
        ("USE", "USE SCHEMA {{ target.schema }}"),
        ("VALUES", "VALUES (1), (2)"),
        ("WHILE", "WHILE (x) DO NULL; END WHILE"),
    ],
)
def test_statement_macro_not_select_prefixed(verb: str, body: str) -> None:
    sql = (
        f"{{% macro do_{verb.lower()}() %}}\n"
        f"    {body}\n"
        "{% endmacro %}\n"
        "SELECT HASH(id) FROM {{ ref('t') }}\n"
    )
    findings = lint_sql(sql, filename=f"{verb.lower()}_macro.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes, findings
    assert "SFDB029" in codes
    masked = mask_jinja(sql).text
    assert f"SELECT {verb}" not in masked
    assert verb in masked
    assert ";" in masked


@pytest.mark.parametrize(
    "verb,body",
    [
        ("GRANT", "GRANT SELECT ON TABLE {{ this }} TO ROLE analyst"),
        ("TRUNCATE", "TRUNCATE TABLE {{ ref('events') }}"),
        ("USE", "USE SCHEMA {{ target.schema }}"),
        ("VALUES", "VALUES (1), (2)"),
        ("WHILE", "WHILE (x) DO NULL; END WHILE"),
    ],
)
def test_statement_call_not_select_prefixed(verb: str, body: str) -> None:
    sql = (
        "{% call statement('ddl') %}\n"
        f"    {body}\n"
        "{% endcall %}\n"
        "SELECT HASH(id) FROM {{ ref('t') }}\n"
    )
    findings = lint_sql(sql, filename=f"{verb.lower()}_call.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes, findings
    assert "SFDB029" in codes
    masked = mask_jinja(sql).text
    assert f"SELECT {verb}" not in masked
    assert verb in masked
    assert ";" in masked


def test_snapshot_unique_key_list() -> None:
    sql = """{% snapshot orders_snapshot %}
{{
  config(
    unique_key=['id', 'dt'],
    strategy='check',
    check_cols=['status']
  )
}}
SELECT HASH(id, status) AS h, payload:user.id::string AS uid
FROM {{ source('raw', 'orders') }}
{% endsnapshot %}
"""
    findings = lint_sql(sql, filename="snap.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert "SFDB029" in codes
    assert "SFDB002" in codes
    by_code = {f.code: f for f in findings}
    assert _line_has(sql, by_code["SFDB029"].line, "HASH")
    assert _line_has(sql, by_code["SFDB002"].line, "payload:")


def test_whitespace_control_incremental() -> None:
    sql = """{%- set keys = ['id', 'dt'] -%}
SELECT HASH({{ keys[0] }}, payload:user.id::string) AS h
FROM {{ source('raw', 'events') }}
{%- if is_incremental() -%}
WHERE dt >= (SELECT MAX(dt) FROM {{ this }})
{%- endif -%}
"""
    findings = lint_sql(sql, filename="ws.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert "SFDB029" in codes
    assert "SFDB002" in codes
    colon = next(f for f in findings if f.code == "SFDB002")
    assert _line_has(sql, colon.line, "payload:")


def test_dbt_utils_star_and_adapter_dispatch() -> None:
    sql = """SELECT
  {{ dbt_utils.star(from_relation=ref('stg'), except=["_loaded_at"]) }},
  {{ adapter.dispatch('datediff', 'foo')(datepart, start, end) }} AS d,
  HASH(id)
FROM {{ ref('stg') }}
"""
    findings = lint_sql(sql, filename="utils.sql")
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert "SFDB029" in codes
    assert "SFDB017" not in codes


def test_set_block_keeps_inner_hash() -> None:
    sql = """{% set sql %}
SELECT HASH(id) FROM {{ ref('t') }}
{% endset %}
{{ sql }}
"""
    findings = lint_sql(sql, filename="set.sql")
    assert "SFDB000" not in {f.code for f in findings}
    assert "SFDB029" in {f.code for f in findings}


def test_jinja_inside_sql_string_still_parses() -> None:
    sql = """SELECT '{{ ref("orders") }}' AS name, HASH(id) FROM t
"""
    findings = lint_sql(sql, filename="str.sql")
    assert "SFDB000" not in {f.code for f in findings}
    assert "SFDB029" in {f.code for f in findings}


def test_fix_preserves_jinja_in_messy_model() -> None:
    sql = """{{ config(materialized='table') }}
SELECT IFF({{ ref('t') }}.a > 0, 1, 0), EQUAL_NULL(a, b)
FROM {{ ref('t') }}
"""
    src = Source(filename="m.sql", text=sql)
    findings = lint_source(src)
    new_text, n = apply_fixes(src, findings)
    assert n > 0
    assert "{{ config(materialized='table') }}" in new_text
    assert "{{ ref('t') }}" in new_text
    assert "IFF(" not in new_text
    assert "IF(" in new_text


def test_explicit_dbt_dialect_and_auto_agree() -> None:
    sql = MESSY_INCREMENTAL
    auto = {f.code for f in lint_sql(sql, filename="m.sql")}
    dbt = {f.code for f in lint_sql(sql, filename="m.sql", dialect="dbt")}
    assert "SFDB000" not in auto
    assert auto == dbt


def test_bundled_fct_events_example() -> None:
    path = EXAMPLES_DBT / "fct_events.sql"
    assert path.is_file()
    sql = path.read_text(encoding="utf-8")
    findings = lint_sql(sql, filename=str(path))
    codes = {f.code for f in findings}
    assert "SFDB000" not in codes
    assert {"SFDB001", "SFDB002", "SFDB005", "SFDB007", "SFDB029"} <= codes
    for f in findings:
        if f.code in {"SFDB001", "SFDB002", "SFDB005", "SFDB007", "SFDB029"}:
            line = sql.splitlines()[f.line - 1]
            assert line.strip(), f"{f.code} pointed at a blank line {f.line}"
