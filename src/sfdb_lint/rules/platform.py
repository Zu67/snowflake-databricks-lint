from __future__ import annotations

from sqlglot import exp
from sqlglot.tokens import TokenType

from sfdb_lint.models import Finding, Severity
from sfdb_lint.rules.base import LintContext, Rule
from sfdb_lint.rules.helpers import is_keyword_command
from sfdb_lint.tokens import find_calls, find_name_tokens, token_name


class StreamRule(Rule):
    code = "SFDB014"
    name = "streams"
    severity = Severity.ERROR
    message = (
        "Snowflake STREAMS and METADATA$ACTION are CDC objects; Databricks uses Delta CDF / DLT"
    )
    explanation = (
        "Snowflake `CREATE STREAM ... ON TABLE` (standard / append-only / insert-only) "
        "exposes change rows with `METADATA$ACTION` (`INSERT`/`DELETE`), "
        "`METADATA$ISUPDATE`, and `METADATA$ROW_ID`. Consuming a stream advances an "
        "offset. `SELECT ... FROM t CHANGES (INFORMATION => APPEND_ONLY) AT (...)` is "
        "the related time-travel CDC form.\n\n"
        "Databricks has no STREAM object in SQL. Delta change data feed is "
        "`table_changes('t', start, end)` or `SELECT * FROM table_changes(...)` with "
        "`_change_type` / `_commit_version` / `_commit_timestamp`. Structured "
        "Streaming `readStream` + `skipChangeCommits` is a different model. sqlglot "
        "parses `CREATE STREAM` as an opaque Command and will not rewrite it."
    )
    suggestion = (
        "Replace STREAM reads with Delta CDF (`table_changes`) or a DLT/Lakeflow "
        "streaming table. Map METADATA$ACTION to `_change_type` "
        "(`insert`/`update_preimage`/`update_postimage`/`delete`)."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/sql/create-stream",
        "https://docs.databricks.com/aws/en/delta/delta-change-data-feed",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for stmt in ctx.statements:
            if is_keyword_command(
                stmt, "CREATE STREAM", "ALTER STREAM", "DROP STREAM", "SHOW STREAMS"
            ):
                findings.append(ctx.finding(self, ctx.span_node(stmt)))
            if isinstance(stmt, exp.Select) and stmt.find(exp.Changes):
                findings.append(
                    ctx.finding(
                        self,
                        ctx.span_node(stmt.find(exp.Changes) or stmt),
                        message="SELECT ... CHANGES is Snowflake CDC syntax; use table_changes() on Delta CDF",
                    )
                )
        for tok in find_name_tokens(
            ctx.tokens, {"METADATA$ACTION", "METADATA$ISUPDATE", "METADATA$ROW_ID"}
        ):
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_token(tok),
                    message=f"{tok.text} is a Snowflake stream metadata column",
                )
            )
        tokens = ctx.tokens
        for i, tok in enumerate(tokens):
            if (
                token_name(tok) == "STREAM"
                and i > 0
                and token_name(tokens[i - 1])
                in {
                    "CREATE",
                    "REPLACE",
                    "ALTER",
                    "DROP",
                    "SHOW",
                }
            ):
                if any(abs(f.span.start - tok.start) < 20 for f in findings):
                    continue
                findings.append(ctx.finding(self, ctx.span_token(tok)))
        return findings


class TaskRule(Rule):
    code = "SFDB015"
    name = "tasks"
    severity = Severity.ERROR
    message = (
        "CREATE TASK / EXECUTE TASK is Snowflake orchestration; Databricks uses Jobs / Lakeflow"
    )
    explanation = (
        "Snowflake Tasks (`CREATE TASK ... WAREHOUSE = ... SCHEDULE = 'USING CRON ...' "
        "AS <sql>`, DAG `AFTER`, `EXECUTE TASK`, serverless tasks) are in-engine "
        "schedulers. Databricks SQL has no `CREATE TASK`. Port to Databricks Workflows "
        "/ Jobs, Lakeflow jobs, or a DBSQL alert/refresh schedule. `SYSTEM$TASK_*` "
        "helpers, task history, and `SHOW TASKS` go with it."
    )
    suggestion = (
        "Move the SQL body to a Databricks Job / Lakeflow pipeline and set the cron "
        "on the job, not in SQL DDL."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/sql/create-task",
        "https://docs.databricks.com/aws/en/jobs",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for stmt in ctx.statements:
            if is_keyword_command(
                stmt,
                "CREATE TASK",
                "ALTER TASK",
                "DROP TASK",
                "EXECUTE TASK",
                "SHOW TASKS",
            ):
                findings.append(ctx.finding(self, ctx.span_node(stmt)))
        tokens = ctx.tokens
        for i, tok in enumerate(tokens):
            if token_name(tok) != "TASK":
                continue
            prev = token_name(tokens[i - 1]) if i else ""
            if prev in {"CREATE", "REPLACE", "ALTER", "DROP", "EXECUTE", "SHOW"}:
                if any(abs(f.span.start - tok.start) < 20 for f in findings):
                    continue
                findings.append(ctx.finding(self, ctx.span_token(tok)))
        return findings


class TimeTravelRule(Rule):
    code = "SFDB016"
    name = "time-travel"
    severity = Severity.ERROR
    message = (
        "Snowflake AT (TIMESTAMP|OFFSET|STATEMENT) / BEFORE (STATEMENT) is not "
        "Databricks TIMESTAMP AS OF / VERSION AS OF"
    )
    explanation = (
        "Snowflake time travel is `FROM t AT (TIMESTAMP => expr)`, `AT (OFFSET => -n)` "
        "(seconds from now), `AT (STATEMENT => query_id)`, or `BEFORE (STATEMENT => ...)`. "
        "Clones and streams use the same clause.\n\n"
        "Databricks Delta time travel is `FROM t TIMESTAMP AS OF expr` or "
        "`VERSION AS OF n` (also `t@v123` / `t@yyyyMMddHHmmssSSS`). There is no "
        "statement-id time travel, and `OFFSET => -seconds` is not valid. sqlglot "
        "emits `AT (TIMESTAMP => ...)` unchanged, which Databricks will not parse.\n\n"
        "Retention is also different: Snowflake `DATA_RETENTION_TIME_IN_DAYS` vs "
        "Delta log retention + VACUUM. `AT (OFFSET => 0)` is not 'latest' on Delta."
    )
    suggestion = (
        "`t AT (TIMESTAMP => expr)` → `t TIMESTAMP AS OF expr`. "
        "`t AT (OFFSET => -3600)` → `t TIMESTAMP AS OF current_timestamp() - INTERVAL 1 HOUR`. "
        "STATEMENT ids cannot be auto-rewritten -- use VERSION AS OF from DESCRIBE HISTORY."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/constructs/at-before",
        "https://docs.databricks.com/aws/en/delta/history",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for stmt in ctx.statements:
            for node in stmt.find_all(exp.HistoricalData):
                kind = str(node.args.get("kind") or "").upper()
                which = str(node.args.get("this") or "AT").upper()
                expr = node.args.get("expression")
                expr_sql = expr.sql() if isinstance(expr, exp.Expression) else str(expr or "")
                suggestion = self.suggestion
                fix = None
                if kind == "TIMESTAMP":
                    suggestion = f"Rewrite to `TIMESTAMP AS OF {expr_sql}`"
                elif kind == "OFFSET":
                    suggestion = (
                        f"Rewrite to `TIMESTAMP AS OF current_timestamp() + INTERVAL {expr_sql} SECONDS` "
                        "(OFFSET is seconds from now; negative is the past)"
                    )
                elif kind == "STATEMENT":
                    suggestion = (
                        "No statement-id time travel on Delta. Look up the version with "
                        "DESCRIBE HISTORY and use VERSION AS OF."
                    )
                findings.append(
                    ctx.finding(
                        self,
                        ctx.span_node(node),
                        message=f"Snowflake time travel {which} ({kind or 'unknown'}) is not Databricks AS OF syntax",
                        suggestion=suggestion,
                        fix=fix,
                    )
                )
        return findings


class SplitToTableRule(Rule):
    code = "SFDB022"
    name = "split-to-table"
    severity = Severity.ERROR
    message = "SPLIT_TO_TABLE is a Snowflake table function; use EXPLODE(SPLIT(...)) on Databricks"
    explanation = (
        "Snowflake `SPLIT_TO_TABLE(text, delimiter)` returns a table with SEQ, INDEX, "
        "and VALUE (1-based index). It is typically wrapped in `TABLE(...)` or used as "
        "a flatten of CSV-like strings.\n\n"
        "Databricks has `split(str, regex)` (returns ARRAY<STRING>, **regex** delimiter) "
        "and `EXPLODE` / `POSEXPLODE`. sqlglot leaves `SPLIT_TO_TABLE` in place. Watch "
        "the delimiter: Snowflake treats it as a literal; Spark `split` treats it as a "
        "Java regex (`|` is 'alternation', not a pipe character)."
    )
    suggestion = (
        "`TABLE(SPLIT_TO_TABLE(col, ','))` → `POSEXPLODE(SPLIT(col, ','))` as (index, value). "
        "INDEX in Snowflake is 1-based; POSEXPLODE is 0-based. Escape regex metacharacters."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/split_to_table",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/split",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, {"SPLIT_TO_TABLE"}):
            args = site.arg_texts(ctx.source)
            text, delim = (args + ["col", "','"])[:2]
            suggestion = f"posexplode(split({text}, {delim}))  -- INDEX is 0-based; quote regex-safe delimiters"
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    suggestion=suggestion,
                )
            )
        return findings


class GeneratorRule(Rule):
    code = "SFDB023"
    name = "generator"
    severity = Severity.ERROR
    message = "GENERATOR() / SEQ4 / SEQ8 / UNIFORM are Snowflake row generators"
    explanation = (
        "Snowflake `TABLE(GENERATOR(ROWCOUNT => n))` (or `TIMELIMIT`) plus `SEQ4()` / "
        "`SEQ8()` / `UNIFORM(min, max, RANDOM())` is the standard way to build a numbers "
        "table. `ROWCOUNT` is an upper bound, not an exact cardinality when combined "
        "with `TIMELIMIT`.\n\n"
        "Databricks: `EXPLODE(SEQUENCE(start, end))` (or `SEQUENCE` + `LATERAL VIEW`) "
        "and `RAND()` / `RANDOM()`. There is no `GENERATOR` table function and no "
        "`SEQ4`. sqlglot rewrites `UNIFORM(..., RANDOM())` into a scaled `RAND()` "
        "expression and leaves `SEQ8()` / `GENERATOR()` in place -- mixed correctness."
    )
    suggestion = (
        "`TABLE(GENERATOR(ROWCOUNT => 10))` → `EXPLODE(SEQUENCE(1, 10))`. "
        "`SEQ8()` → the sequence value itself. `UNIFORM(a,b,RANDOM())` → "
        "`a + (b-a)*RAND()`."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/generator",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/sequence",
    )

    _FUNCS = ("GENERATOR", "SEQ1", "SEQ2", "SEQ4", "SEQ8", "UNIFORM")

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, self._FUNCS):
            suggestion = self.suggestion
            if site.name == "GENERATOR":
                args = site.arg_texts(ctx.source)
                n = "n"
                for a in args:
                    if "=>" in a:
                        n = a.split("=>", 1)[1].strip()
                    else:
                        n = a
                suggestion = f"explode(sequence(1, {n}))"
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    suggestion=suggestion,
                )
            )
        return findings


class ResultScanRule(Rule):
    code = "SFDB027"
    name = "result-scan"
    severity = Severity.ERROR
    message = "RESULT_SCAN / LAST_QUERY_ID are Snowflake session result objects"
    explanation = (
        "Snowflake `TABLE(RESULT_SCAN(LAST_QUERY_ID()))` (or a query id) rereads the "
        "result of a previous statement, including `SHOW` / `DESCRIBE` output. This is "
        "a session/account result cache, not a table.\n\n"
        "Databricks has no `RESULT_SCAN`. `SHOW` / `DESCRIBE` output can be captured in "
        "notebooks (`spark.sql(...).collect()`) or persisted explicitly. Query history "
        "is `system.query.history` / the query profile UI, not a SQL table function."
    )
    suggestion = (
        "Persist the previous result into a temp view or Delta table, then SELECT from "
        "that. For SHOW-style metadata, query `information_schema` / `system.information_schema`."
    )
    references = ("https://docs.snowflake.com/en/sql-reference/functions/result_scan",)

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, {"RESULT_SCAN", "LAST_QUERY_ID"}):
            findings.append(ctx.finding(self, ctx.span_offsets(site.start, site.end)))
        return findings


class ConnectByRule(Rule):
    code = "SFDB028"
    name = "connect-by"
    severity = Severity.ERROR
    message = "START WITH ... CONNECT BY is Snowflake/Oracle hierarchy syntax; use a recursive CTE"
    explanation = (
        "Snowflake supports Oracle-style hierarchical queries: `START WITH ... CONNECT "
        "BY [PRIOR] ...`, `LEVEL`, `CONNECT_BY_ROOT`, `SYS_CONNECT_BY_PATH`, "
        "`NOCYCLE`. Spark / Databricks SQL do not. The replacement is a recursive CTE "
        "(`WITH RECURSIVE` is not required -- Spark uses `WITH walk AS (... UNION ALL "
        "SELECT ... FROM walk JOIN ...)`).\n\n"
        "sqlglot leaves `CONNECT BY` in the tree and emits it for Databricks, where it "
        "will not parse. Watch for cycles (`NOCYCLE`) and `LEVEL` filters -- those need "
        "an explicit depth column in the CTE."
    )
    suggestion = (
        "Rewrite as a recursive CTE with a depth column. There is no mechanical "
        "1:1 mapping for CONNECT_BY_ROOT / SYS_CONNECT_BY_PATH."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/constructs/connect-by",
        "https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-qry-select-cte",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for stmt in ctx.statements:
            for node in stmt.find_all(exp.Connect):
                findings.append(ctx.finding(self, ctx.span_node(node)))
        for tok in ctx.tokens:
            if tok.token_type == TokenType.CONNECT_BY:
                if any(abs(f.span.start - tok.start) < 15 for f in findings):
                    continue
                findings.append(ctx.finding(self, ctx.span_token(tok)))
            if token_name(tok) in {"CONNECT_BY_ROOT", "SYS_CONNECT_BY_PATH"}:
                findings.append(ctx.finding(self, ctx.span_token(tok)))
        return findings


class JavascriptUdfRule(Rule):
    code = "SFDB033"
    name = "javascript-udf"
    severity = Severity.ERROR
    message = "JavaScript UDFs / Snowflake Scripting stored procedures will not run on Databricks"
    explanation = (
        "Snowflake `CREATE FUNCTION ... LANGUAGE JAVASCRIPT` and `LANGUAGE SQL` "
        "JavaScript stored procedures (`CREATE PROCEDURE ... LANGUAGE JAVASCRIPT`) "
        "plus Snowflake Scripting (`BEGIN ... END;` blocks with `LET`, `LOOP`, "
        "`EXECUTE IMMEDIATE`) are engine-specific. Databricks UDFs are SQL, Python, "
        "or Scala; Unity Catalog Python UDFs have a different sandbox and type system. "
        "There is no JavaScript UDF runtime.\n\n"
        "sqlglot keeps `LANGUAGE JAVASCRIPT` in the CREATE FUNCTION AST; Databricks "
        "will reject it."
    )
    suggestion = (
        "Rewrite JS UDFs as SQL expressions where possible, otherwise as Unity Catalog "
        "Python UDFs. Move Snowflake Scripting control flow into the job/orchestrator."
    )
    references = (
        "https://docs.snowflake.com/en/developer-guide/udf/javascript/udf-javascript",
        "https://docs.databricks.com/aws/en/udf/unity-catalog",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for tok in find_name_tokens(ctx.tokens, {"JAVASCRIPT", "JAVASCRIPT_UDF"}):
            findings.append(ctx.finding(self, ctx.span_token(tok)))
        for stmt in ctx.statements:
            if isinstance(stmt, exp.Create) and str(stmt.args.get("kind") or "").upper() in {
                "FUNCTION",
                "PROCEDURE",
            }:
                sql = stmt.sql().upper()
                if "JAVASCRIPT" in sql:
                    findings.append(ctx.finding(self, ctx.span_node(stmt)))
        uniq: dict[int, Finding] = {}
        for f in findings:
            uniq.setdefault(f.span.line, f)
        return list(uniq.values())
