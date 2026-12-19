from __future__ import annotations

from sfdb_lint.jinja import contains_jinja, mask_jinja


def _assert_preserves_layout(original: str, masked: str) -> None:
    assert len(masked) == len(original)
    orig_nl = [i for i, ch in enumerate(original) if ch == "\n"]
    mask_nl = [i for i, ch in enumerate(masked) if ch == "\n"]
    assert mask_nl == orig_nl
    assert "{{" not in masked
    assert "{%" not in masked
    assert "{#" not in masked


def test_contains_jinja() -> None:
    assert contains_jinja("SELECT 1") is False
    assert contains_jinja("SELECT * FROM {{ ref('t') }}") is True
    assert contains_jinja("{% if x %}SELECT 1{% endif %}") is True
    assert contains_jinja("{# hi #}") is True


def test_mask_config_and_ref() -> None:
    sql = "{{ config(materialized='table') }}\nSELECT * FROM {{ ref('orders') }}\n"
    result = mask_jinja(sql)
    assert result.masked
    _assert_preserves_layout(sql, result.text)
    assert "SELECT * FROM" in result.text
    # config is a directive: spaces, not an identifier statement
    first_line = result.text.splitlines()[0]
    assert first_line.strip() == ""
    # ref becomes an identifier so FROM has a table
    assert "FROM _" in result.text


def test_mask_source_and_this() -> None:
    sql = (
        "SELECT * FROM {{ source('raw', 'orders') }}\nWHERE ts > (SELECT max(ts) FROM {{ this }})\n"
    )
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    assert "source(" not in result.text
    assert "{{" not in result.text


def test_mask_jinja_comment() -> None:
    sql = "{# do not parse me {{ ref('x') }} #}\nSELECT 1\n"
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    assert result.text.strip().startswith("SELECT")


def test_mask_incremental_optional_where() -> None:
    sql = """SELECT * FROM t
{% if is_incremental() %}
WHERE ts > (SELECT max(ts) FROM {{ this }})
{% endif %}
"""
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    assert "WHERE ts >" in result.text
    assert "is_incremental" not in result.text


def test_mask_block_if_else_statements_keeps_both_branches() -> None:
    sql = """{% if is_incremental() %}
SELECT HASH(id) FROM {{ ref('a') }}
{% else %}
SELECT HASH(id) FROM {{ ref('b') }}
{% endif %}
"""
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    assert result.text.count("SELECT HASH(id)") == 2
    assert ";" in result.text


def test_mask_block_if_else_where_keeps_one_where() -> None:
    sql = """SELECT * FROM t
{% if target.name == 'prod' %}
WHERE is_live
{% else %}
WHERE is_live OR is_shadow
{% endif %}
"""
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    assert result.text.count("WHERE") == 1
    assert "is_live" in result.text


def test_mask_inline_if_else_table() -> None:
    sql = "SELECT * FROM {% if x %}{{ ref('a') }}{% else %}{{ ref('b') }}{% endif %}\n"
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    # One placeholder identifier after FROM.
    line = result.text.strip()
    assert line.startswith("SELECT * FROM _")
    assert "ref(" not in result.text


def test_mask_for_loop_and_set() -> None:
    sql = """{% set methods = ['card', 'cash'] %}
SELECT
    {% for method in methods %}
    SUM(CASE WHEN payment_method = '{{ method }}' THEN amount END) AS {{ method }}_amount,
    {% endfor %}
    SUM(amount) AS total
FROM {{ ref('payments') }}
"""
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    assert "SUM(CASE WHEN payment_method" in result.text
    assert "FROM _" in result.text
    assert "endfor" not in result.text


def test_mask_quotes_inside_tags() -> None:
    sql = 'SELECT * FROM {{ ref("orders") }}\n'
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    assert '"' not in result.text


def test_mask_whitespace_control() -> None:
    sql = "{%- if foo -%}\nSELECT 1\n{%- endif -%}\n"
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    assert "SELECT 1" in result.text


def test_mask_noop_without_jinja() -> None:
    sql = "SELECT HASH(a) FROM t;\n"
    result = mask_jinja(sql)
    assert result.masked is False
    assert result.text == sql
    assert result.spans == ()


def test_mask_does_not_select_prefix_grant_truncate_use() -> None:
    for verb, body in (
        ("GRANT", "GRANT SELECT ON TABLE {{ this }} TO ROLE analyst"),
        ("TRUNCATE", "TRUNCATE TABLE {{ ref('events') }}"),
        ("USE", "USE SCHEMA {{ target.schema }}"),
    ):
        sql = "{% macro do_" + verb.lower() + f"() %}}\n    {body}\n{{% endmacro %}}\n"
        result = mask_jinja(sql)
        _assert_preserves_layout(sql, result.text)
        assert f"SELECT {verb}" not in result.text
        assert verb in result.text


def test_mask_does_not_select_prefix_values_or_while() -> None:
    for verb, body in (
        ("VALUES", "VALUES (1), (2)"),
        ("WHILE", "WHILE (x) DO NULL; END WHILE"),
    ):
        sql = "{% macro do_" + verb.lower() + "() %}\n    " + body + "\n{% endmacro %}\n"
        result = mask_jinja(sql)
        _assert_preserves_layout(sql, result.text)
        assert f"SELECT {verb}" not in result.text
        assert verb in result.text


def test_mask_expression_macro_still_select_prefixed() -> None:
    sql = "{% macro scd_hash(cols) %}\n    HASH({{ cols }})\n{% endmacro %}\n"
    result = mask_jinja(sql)
    _assert_preserves_layout(sql, result.text)
    assert result.text.lstrip().startswith("SELECT")
    assert "HASH(" in result.text
