from __future__ import annotations

from pathlib import Path

from sfdb_lint.api import lint_sql
from sfdb_lint.models import Finding, Severity

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def codes(findings: list[Finding]) -> list[str]:
    return [f.code for f in findings]


def lint(sql: str, *, ignore: list[str] | None = None) -> list[Finding]:
    return lint_sql(sql, filename="test.sql", ignore=ignore)


def _by_code(sql: str, code: str):
    return [f for f in lint_sql(sql, filename="t.sql") if f.code == code]


def test_flatten_lateral():
    sql = "SELECT value FROM orders, LATERAL FLATTEN(input => items) f;"
    hits = _by_code(sql, "SFDB001")
    assert hits
    assert hits[0].severity is Severity.ERROR
    assert hits[0].line == 1


def test_flatten_table_function():
    sql = "SELECT * FROM TABLE(FLATTEN(input => PARSE_JSON(src), path => 'a', outer => TRUE));"
    assert "SFDB001" in codes(lint(sql))


def test_variant_colon_and_get_path():
    sql = "SELECT col:foo.bar[0]::STRING, GET_PATH(v, 'a.b'), GET_IGNORE_CASE(v, 'A') FROM t;"
    found = codes(lint(sql))
    assert found.count("SFDB002") >= 2


def test_variant_colon_line_is_the_payload_line():
    sql = """SELECT
    payload:customer.id::STRING AS customer_id,
    GET_PATH(payload, 'items[0].sku') AS first_sku
FROM events;
"""
    hits = _by_code(sql, "SFDB002")
    colon = [h for h in hits if "payload:" in sql.splitlines()[h.line - 1]]
    assert colon, [(h.line, h.col, sql.splitlines()[h.line - 1]) for h in hits]
    assert colon[0].line == 2
    get_path = [h for h in hits if "GET_PATH" in sql.splitlines()[h.line - 1]]
    assert get_path
    assert get_path[0].line == 3


def test_variant_colon_skips_bind_variables():
    assert _by_code("SELECT :bind FROM t WHERE id = :id;", "SFDB002") == []
    sql = "SELECT payload:user FROM t WHERE id = :id;"
    hits = _by_code(sql, "SFDB002")
    assert len(hits) == 1
    assert "payload:" in sql[hits[0].span.start : hits[0].span.end]


def test_iff_fix():
    sql = "SELECT IFF(a > 0, 1, 0) FROM t;"
    hits = _by_code(sql, "SFDB003")
    assert hits
    assert hits[0].fix is not None
    assert hits[0].fix.replacement.startswith("IF(")


def test_dateadd_nanosecond_is_error():
    sql = "SELECT DATEADD(nanosecond, 1, ts), DATEADD(week, 1, d), DATEADD(day, 1, d) FROM t;"
    hits = _by_code(sql, "SFDB004")
    units = {h.message for h in hits}
    assert any("NANOSECOND" in m or "nanosecond" in m.lower() for m in units)
    assert any("WEEK" in h.message or "week" in h.message.lower() for h in hits)
    # plain DATEADD(day, ...) should not be flagged — it matches DBSQL 3-arg
    assert not any("day" in h.message.lower() and "WEEK" not in h.message for h in hits)


def test_datediff_calendar_semantics():
    sql = "SELECT DATEDIFF(month, start_d, end_d), DATEDIFF(nanosecond, a, b) FROM t;"
    hits = _by_code(sql, "SFDB005")
    assert hits
    assert any(h.severity is Severity.ERROR for h in hits)
    assert any(h.severity is Severity.WARNING for h in hits)


def test_timestamp_tz_type():
    sql = """
    CREATE TABLE t (a TIMESTAMP_TZ, b TIMESTAMP_LTZ, c TIMESTAMP_NTZ);
    SELECT TO_TIMESTAMP_TZ(s), TO_TIMESTAMP_NTZ(s) FROM t;
    """
    hits = _by_code(sql, "SFDB006")
    assert hits
    assert any(h.severity is Severity.ERROR for h in hits)


def test_qualify_is_info():
    sql = """
    SELECT user_id, ts
    FROM events
    QUALIFY ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY ts DESC) = 1;
    """
    hits = _by_code(sql, "SFDB007")
    assert hits
    assert hits[0].severity is Severity.INFO


def test_merge_cardinality_note():
    sql = """
    MERGE INTO tgt t USING src s ON t.id = s.id
    WHEN MATCHED AND s.deleted THEN DELETE
    WHEN MATCHED THEN UPDATE SET t.v = s.v
    WHEN NOT MATCHED THEN INSERT (id, v) VALUES (s.id, s.v);
    """
    hits = _by_code(sql, "SFDB008")
    assert hits
    assert (
        "WHEN MATCHED" in hits[0].message
        or "multiple" in hits[0].message.lower()
        or "Delta" in hits[0].message
    )


def test_sequences():
    sql = "CREATE SEQUENCE seq1 START = 1 INCREMENT = 1;\nSELECT seq1.NEXTVAL, seq1.CURRVAL;"
    found = codes(lint(sql))
    assert found.count("SFDB009") >= 2


def test_autoincrement_and_identity():
    sql = "CREATE TABLE t (id INT AUTOINCREMENT, id2 NUMBER IDENTITY(1,1));"
    found = codes(lint(sql))
    assert "SFDB010" in found
    auto = _by_code(sql, "SFDB010")
    assert any(h.severity is Severity.ERROR for h in auto)


def test_transient_and_cluster():
    sql = "CREATE TRANSIENT TABLE t (id INT) CLUSTER BY (id);"
    found = set(codes(lint(sql)))
    assert "SFDB011" in found
    assert "SFDB012" in found


def test_transient_skips_header_comment_and_string():
    from sfdb_lint.rules.base import find_sql_snippet

    sql = (
        "-- Physical design that looks portable and is not: TRANSIENT, CLUSTER BY,\n"
        "SELECT 'TRANSIENT' AS kind;\n"
        "CREATE TRANSIENT TABLE t (id INT);\n"
    )
    idx = find_sql_snippet(sql, "TRANSIENT")
    assert idx == sql.rfind("TRANSIENT")
    assert sql.splitlines()[sql[:idx].count("\n")].startswith("CREATE TRANSIENT")

    commented = "-- TRANSIENT in a header comment\nCREATE TRANSIENT TABLE t (id INT);\n"
    hits = _by_code(commented, "SFDB011")
    assert hits
    assert all(f.line != 1 for f in hits)
    assert all("CREATE TRANSIENT" in commented.splitlines()[f.line - 1].upper() for f in hits)

    warehouse = (EXAMPLES / "warehouse_ddl.sql").read_text(encoding="utf-8")
    warehouse_hits = [
        f for f in lint_sql(warehouse, filename="warehouse_ddl.sql") if f.code == "SFDB011"
    ]
    assert warehouse_hits
    header = warehouse.splitlines()[0]
    assert "TRANSIENT" in header.upper()
    assert all(f.line != 1 for f in warehouse_hits)
    assert all(
        "CREATE TRANSIENT" in warehouse.splitlines()[f.line - 1].upper() for f in warehouse_hits
    )


def test_copy_and_stage():
    sql = """
    CREATE STAGE mystage URL='s3://bucket/data';
    COPY INTO t FROM @mystage/path FILE_FORMAT = (TYPE = PARQUET);
    """
    found = set(codes(lint(sql)))
    assert "SFDB013" in found


def test_stream_and_metadata():
    sql = """
    CREATE STREAM s ON TABLE t;
    SELECT * FROM s WHERE METADATA$ACTION = 'INSERT';
    """
    found = set(codes(lint(sql)))
    assert "SFDB014" in found


def test_task():
    sql = """
    CREATE TASK my_task WAREHOUSE = wh
      SCHEDULE = 'USING CRON 0 9 * * * UTC'
      AS INSERT INTO t SELECT 1;
    """
    assert "SFDB015" in codes(lint(sql))


def test_time_travel():
    sql = """
    SELECT * FROM t AT (TIMESTAMP => '2024-01-01'::TIMESTAMP);
    SELECT * FROM t BEFORE (STATEMENT => '01b2c3');
    SELECT * FROM t AT (OFFSET => -3600);
    """
    hits = _by_code(sql, "SFDB016")
    assert len(hits) >= 3
    assert all(h.severity is Severity.ERROR for h in hits)


def test_quoted_identifier_and_dollar():
    sql = 'SELECT "MixedCase", METADATA$ACTION FROM "MyTable";'
    found = set(codes(lint(sql)))
    assert "SFDB017" in found
    quoted = [f for f in lint(sql) if f.code == "SFDB017" and f.fix]
    assert quoted
    assert quoted[0].fix.replacement.startswith("`")


def test_null_ordering():
    sql = "SELECT * FROM t ORDER BY a, b DESC;"
    hits = _by_code(sql, "SFDB018")
    assert hits
    assert hits[0].fix is not None
    assert "NULLS LAST" in hits[0].fix.replacement
    assert "NULLS FIRST" in hits[0].fix.replacement

    sql2 = "SELECT * FROM t ORDER BY a NULLS LAST;"
    assert _by_code(sql2, "SFDB018") == []


def test_div0_and_integer_division():
    sql = "SELECT DIV0(a, b), 1/2, CAST(x AS NUMBER) / 3 FROM t;"
    hits = _by_code(sql, "SFDB019")
    assert any("DIV0" in h.message for h in hits)
    assert any(h.fix and "if(" in h.fix.replacement for h in hits)


def test_select_top():
    sql = "SELECT TOP 10 * FROM t;"
    hits = _by_code(sql, "SFDB020")
    assert hits
    assert hits[0].severity is Severity.ERROR


def test_object_and_array_construct():
    sql = "SELECT OBJECT_CONSTRUCT('a', 1), ARRAY_CONSTRUCT(1, 2) FROM t;"
    hits = _by_code(sql, "SFDB021")
    assert len(hits) == 2
    array = next(h for h in hits if h.fix and h.fix.replacement.startswith("array("))
    assert array.fix.replacement.startswith("array(")


def test_split_to_table():
    sql = "SELECT * FROM TABLE(SPLIT_TO_TABLE(csv, ','));"
    assert "SFDB022" in codes(lint(sql))


def test_generator_and_seq():
    sql = "SELECT SEQ8(), UNIFORM(1, 10, RANDOM()) FROM TABLE(GENERATOR(ROWCOUNT => 10));"
    found = codes(lint(sql))
    assert found.count("SFDB023") >= 2


def test_star_exclude():
    sql = "SELECT * EXCLUDE (secret, pii) FROM customers;"
    hits = _by_code(sql, "SFDB024")
    assert hits


def test_convert_timezone_two_arg():
    sql = "SELECT CONVERT_TIMEZONE('America/New_York', ts), CONVERT_TIMEZONE('UTC', 'America/New_York', ts) FROM t;"
    hits = _by_code(sql, "SFDB025")
    assert any("2-arg" in h.message or "session" in h.message.lower() for h in hits)


def test_clone():
    sql = "CREATE TABLE t2 CLONE t1;"
    hits = _by_code(sql, "SFDB026")
    assert hits
    assert any(h.fix and "DEEP CLONE" in h.fix.replacement for h in hits)


def test_result_scan():
    sql = "SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID()));"
    found = set(codes(lint(sql)))
    assert "SFDB027" in found


def test_connect_by():
    sql = "SELECT * FROM org START WITH id = 1 CONNECT BY PRIOR id = parent_id;"
    assert "SFDB028" in codes(lint(sql))


def test_hash_not_equivalent():
    sql = "SELECT HASH(user_id, event_ts) FROM events;"
    hits = _by_code(sql, "SFDB029")
    assert hits
    assert hits[0].severity is Severity.WARNING
    assert "32-bit" in hits[0].message or "Murmur" in hits[0].explanation


def test_equal_null_fix():
    sql = "SELECT EQUAL_NULL(a, b) FROM t;"
    hits = _by_code(sql, "SFDB030")
    assert hits
    assert hits[0].fix is not None
    assert "<=>" in hits[0].fix.replacement


def test_like_any_info():
    sql = "SELECT * FROM t WHERE name ILIKE ANY ('%foo%', '%bar%');"
    hits = _by_code(sql, "SFDB031")
    assert hits
    assert hits[0].severity is Severity.INFO


def test_dynamic_table():
    sql = """
    CREATE DYNAMIC TABLE dt
      TARGET_LAG = '20 minutes'
      WAREHOUSE = compute_wh
      AS SELECT * FROM src;
    """
    assert "SFDB032" in codes(lint(sql))


def test_javascript_udf():
    sql = """
    CREATE FUNCTION addone(x FLOAT)
      RETURNS FLOAT
      LANGUAGE JAVASCRIPT
      AS 'return X + 1;';
    """
    assert "SFDB033" in codes(lint(sql))


def test_ignore_and_select():
    sql = "SELECT IFF(true, 1, 0), HASH(a) FROM t;"
    assert "SFDB003" not in codes(lint_sql(sql, ignore=["SFDB003"]))
    selected = lint_sql(sql, select=["SFDB029"])
    assert set(codes(selected)) == {"SFDB029"}


def test_parse_error_is_reported():
    hits = _by_code("SELECT FROM WHERE", "SFDB000")
    assert hits
    assert hits[0].severity is Severity.ERROR


def test_clean_ansi_select_is_quiet():
    sql = """
    SELECT user_id, amount
    FROM sales
    WHERE amount > 0
    ORDER BY amount NULLS LAST;
    """
    # No Snowflake-only constructs; ORDER BY already names NULLS.
    assert codes(lint(sql)) == []
