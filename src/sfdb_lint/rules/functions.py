from __future__ import annotations

from sqlglot import exp

from sfdb_lint.models import Finding, Severity, TextEdit
from sfdb_lint.rules.base import LintContext, Rule
from sfdb_lint.rules.helpers import (
    DATE_UNITS_CALENDAR,
    DATE_UNITS_NANO,
    DATE_UNITS_WEEK,
    dtype_name,
    unit_from_node,
)
from sfdb_lint.tokens import find_calls, find_name_tokens, token_name


class IffRule(Rule):
    code = "SFDB003"
    name = "iff"
    severity = Severity.INFO
    message = "IFF is accepted in Databricks SQL as a synonym of IF; open-source Spark SQL does not implement IFF"
    explanation = (
        "Snowflake `IFF(cond, true_expr, false_expr)` is the two-branch conditional. "
        "Databricks SQL documents `iff()` as a synonym of `if()` and both compile. "
        "Apache Spark SQL only has `if` / `CASE`. sqlglot parses Snowflake `IFF` as an "
        "`If` node and emits `IF(...)` for Databricks, which is the portable form.\n\n"
        "This is informational for DBSQL warehouses. Treat it as a rewrite if the same "
        "SQL must run on OSS Spark, older DBR, or non-Photon SQL endpoints."
    )
    suggestion = "Rewrite `IFF(cond, a, b)` to `IF(cond, a, b)` (or CASE) for portability."
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/iff",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/iff",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, {"IFF"}):
            inner = ctx.text[site.open_paren.start : site.close_paren.end + 1]
            replacement = f"IF{inner}"
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    suggestion=f"Rewrite to `{replacement}`.",
                    fix=TextEdit(site.start, site.end, replacement),
                )
            )
        return findings


class DateAddRule(Rule):
    code = "SFDB004"
    name = "dateadd"
    severity = Severity.WARNING
    message = "DATEADD/TIMEADD/TIMESTAMPADD units or return types differ on Databricks"
    explanation = (
        "Snowflake `DATEADD(part, value, expr)` (aliases `TIMEADD`, `TIMESTAMPADD`) takes "
        "the unit first. Databricks SQL 10.4+ has a matching three-argument "
        "`dateadd(unit, value, expr)` / `timestampadd`, **and** the older two-argument "
        "`dateadd(startDate, numDays)` Hive form. Mixing those overloads is a common "
        "silent bug if a rewriter drops the unit.\n\n"
        "Units that do not port: `NANOSECOND` / `NS` (Databricks timestamp arithmetic "
        "stops at `MICROSECOND`). `WEEK` follows Snowflake `WEEK_START` / `WEEK_OF_YEAR` "
        "session parameters; Databricks weeks are Monday-based ISO-ish depending on "
        "the unit (`WEEK` vs `WEEK_ISO`) and do not honor `WEEK_START`.\n\n"
        "Return types: Snowflake `DATEADD(day, n, DATE)` stays DATE; adding `hour` or "
        "smaller to a DATE yields TIMESTAMP_NTZ at midnight plus the offset. Databricks "
        "`dateadd(unit, value, timestamp)` returns TIMESTAMP. End-of-month clamping "
        "(Jan 31 + 1 month) is similar but not guaranteed identical around DST."
    )
    suggestion = (
        "Keep the 3-arg form `dateadd(DAY, n, expr)` on DBSQL 10.4+. Replace "
        "nanoseconds with microseconds. For WEEK, set the Spark session timezone/"
        "week policy explicitly or rewrite with `date_add` + `dayofweek`."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/dateadd",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/dateadd",
    )

    _FUNCS = ("DATEADD", "TIMEADD", "TIMESTAMPADD", "DATE_ADD", "TIME_ADD", "TIMESTAMP_ADD")

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, self._FUNCS):
            args = site.arg_texts(ctx.source)
            unit = unit_from_node(args[0]) if args else ""
            severity = self.severity
            message = self.message
            suggestion = self.suggestion
            if unit in DATE_UNITS_NANO:
                severity = Severity.ERROR
                message = (
                    f"{site.name} unit {unit} is not supported by Databricks dateadd "
                    "(microsecond is the smallest unit)"
                )
                suggestion = (
                    "Use MICROSECOND and scale the value, or store epoch nanos in a BIGINT."
                )
            elif unit in DATE_UNITS_WEEK:
                message = (
                    f"{site.name} WEEK follows Snowflake WEEK_START; Databricks week "
                    "boundaries will not match unless you align calendars"
                )
            elif site.name in {"TIMEADD", "TIMESTAMPADD", "TIME_ADD", "TIMESTAMP_ADD"}:
                message = (
                    f"{site.name} is a Snowflake alias of DATEADD; call DATEADD/TIMESTAMPADD "
                    "on Databricks (DBR 10.4+ 3-arg form)"
                )
                if len(args) == 3:
                    suggestion = f"dateadd({args[0]}, {args[1]}, {args[2]})"
            elif len(args) == 2:
                severity = Severity.ERROR
                message = (
                    "Two-argument DATEADD is Hive/Databricks `dateadd(date, days)`, not "
                    "Snowflake. Snowflake DATEADD is always (unit, value, expr)"
                )
            else:
                # 3-arg day/month/year -- still worth a quiet note only for TIMEADD
                # aliases; skip vanilla DATEADD(day|month|year) to avoid noise.
                if (
                    site.name == "DATEADD"
                    and unit
                    and unit not in DATE_UNITS_NANO | DATE_UNITS_WEEK
                ):
                    continue
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    message=message,
                    suggestion=suggestion,
                    severity=severity,
                )
            )
        return findings


class DateDiffRule(Rule):
    code = "SFDB005"
    name = "datediff"
    severity = Severity.WARNING
    message = (
        "Snowflake DATEDIFF subtracts calendar parts (and WEEK honors WEEK_START); "
        "Databricks 3-arg datediff counts elapsed units"
    )
    explanation = (
        "Snowflake `DATEDIFF(part, start, end)` returns `end - start` in the given unit "
        "by comparing **truncated calendar components**, not elapsed time. "
        "`DATEDIFF(month, '2021-01-31', '2021-02-01')` is 1 (February vs January) even "
        "though only one day has passed. `DATEDIFF(day, '2021-01-01 23:00', "
        "'2021-01-02 01:00')` is 1 because the DATE part changed.\n\n"
        "Databricks SQL 10.4+ added a three-argument `datediff(unit, start, end)` that "
        "looks identical. For `DAY` it counts whole 86400-second periods in UTC, so the "
        "23:00 → 01:00 example is **0**, not 1. Month/year/quarter use an elapsed-unit "
        "rule (calendar month increases **and** day-of-month/time has been reached). "
        "`WEEK` does not honor Snowflake `WEEK_START`. `NANOSECOND` does not exist "
        "(microsecond is the smallest unit).\n\n"
        "The two-argument Hive `datediff(end, start)` is days only and has **reversed** "
        "argument order versus Snowflake's `(start, end)` date arguments. Never drop "
        "the unit when porting. sqlglot preserves the 3-arg form but cannot fix the "
        "calendar-vs-elapsed semantics."
    )
    suggestion = (
        "Keep `datediff(DAY, start, end)` only after you verify boundary rows. For "
        "Snowflake-compatible calendar diffs use `datediff(unit, date_trunc(unit, start), "
        "date_trunc(unit, end))` (still not identical for WEEK). Nanoseconds cannot be "
        "ported 1:1."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/datediff",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/datediff3",
    )

    _FUNCS = ("DATEDIFF", "DATE_DIFF", "TIMEDIFF", "TIMESTAMPDIFF", "TIME_DIFF", "TIMESTAMP_DIFF")

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, self._FUNCS):
            args = site.arg_texts(ctx.source)
            unit = unit_from_node(args[0]) if args else ""
            severity = self.severity
            message = self.message
            suggestion = self.suggestion
            if unit in DATE_UNITS_NANO:
                severity = Severity.ERROR
                message = f"{site.name} unit {unit} is not supported on Databricks (no nanosecond datediff)"
                suggestion = "Cast timestamps to BIGINT unix micros, subtract, and scale."
            elif unit in DATE_UNITS_WEEK:
                message = (
                    f"{site.name} WEEK depends on Snowflake WEEK_START; Databricks week "
                    "diff will disagree around week boundaries"
                )
            elif unit in DATE_UNITS_CALENDAR or not unit:
                message = (
                    f"{site.name}({unit or 'part'}, start, end) uses Snowflake calendar-part "
                    "subtraction; Databricks 3-arg datediff counts elapsed units -- results "
                    "diverge at month/year/day boundaries"
                )
            if len(args) == 2:
                severity = Severity.ERROR
                message = (
                    "Two-argument datediff is Hive/Databricks `datediff(end, start)` in days "
                    "with reversed arguments. Snowflake always requires a unit"
                )
                suggestion = (
                    "Use `datediff(DAY, start, end)` on DBSQL 10.4+ and still re-check "
                    "time-of-day boundaries."
                )
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    message=message,
                    suggestion=suggestion,
                    severity=severity,
                )
            )
        return findings


class TimestampTzRule(Rule):
    code = "SFDB006"
    name = "timestamp-tz"
    severity = Severity.WARNING
    message = (
        "TIMESTAMP_TZ / TIMESTAMP_LTZ and TO_TIMESTAMP_TZ|LTZ do not port 1:1; "
        "Databricks has TIMESTAMP (session TZ) and TIMESTAMP_NTZ"
    )
    explanation = (
        "Snowflake has three timezone-aware types: `TIMESTAMP_NTZ` (wall clock, no zone), "
        "`TIMESTAMP_LTZ` (instant stored in UTC, displayed in the session timezone), and "
        "`TIMESTAMP_TZ` (instant **plus a per-row offset**). `TO_TIMESTAMP_NTZ`, "
        "`TO_TIMESTAMP_LTZ`, `TO_TIMESTAMP_TZ`, and the `TRY_TO_TIMESTAMP_*` variants "
        "follow those types. `CONVERT_TIMEZONE` interacts with all three.\n\n"
        "Databricks SQL has `TIMESTAMP` (session-timezone instant, closest to LTZ) and "
        "`TIMESTAMP_NTZ`. There is no `TIMESTAMP_TZ`: sqlglot emits `TIMESTAMP` for "
        "`TIMESTAMP_TZ`, which **drops the per-row offset** and is a silent semantic "
        "change. `TO_TIMESTAMP_TZ` is not a Databricks builtin. `TO_TIMESTAMP_NTZ` "
        "exists on recent DBSQL; `TO_TIMESTAMP_LTZ` does not.\n\n"
        "Default session timezone, `TIMESTAMP_INPUT_FORMAT`, and Snowflake's "
        "`TIMESTAMP_*_NTZ` / `_LTZ` / `_TZ` parameters have no equivalent. Values that "
        "look identical as strings can shift by hours after the move."
    )
    suggestion = (
        "Map NTZ → TIMESTAMP_NTZ, LTZ → TIMESTAMP, TZ → TIMESTAMP plus an explicit "
        "offset column if the offset matters. Replace TO_TIMESTAMP_TZ with "
        "`to_timestamp` / `to_timestamp_ntz` after deciding which semantics you need."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/data-types-datetime",
        "https://docs.databricks.com/aws/en/sql/language-manual/data-types/timestamp-type",
    )

    _FUNCS = (
        "TO_TIMESTAMP_TZ",
        "TO_TIMESTAMP_LTZ",
        "TO_TIMESTAMP_NTZ",
        "TRY_TO_TIMESTAMP_TZ",
        "TRY_TO_TIMESTAMP_LTZ",
        "TRY_TO_TIMESTAMP_NTZ",
        "CONVERT_TIMEZONE",
    )
    _TYPES = ("TIMESTAMPTZ", "TIMESTAMPLTZ", "TIMESTAMP_TZ", "TIMESTAMP_LTZ", "TIMESTAMPNTZ")

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[int] = set()
        for site in find_calls(
            ctx.tokens,
            {"TO_TIMESTAMP_TZ", "TO_TIMESTAMP_LTZ", "TRY_TO_TIMESTAMP_TZ", "TRY_TO_TIMESTAMP_LTZ"},
        ):
            seen.add(site.start)
            severity = (
                Severity.ERROR if "TZ" in site.name and "LTZ" not in site.name else self.severity
            )
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    message=f"{site.name} has no 1:1 Databricks builtin (no TIMESTAMP_TZ storage)",
                    severity=severity,
                )
            )
        for site in find_calls(ctx.tokens, {"TO_TIMESTAMP_NTZ", "TRY_TO_TIMESTAMP_NTZ"}):
            if site.start in seen:
                continue
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    message=(
                        f"{site.name} exists on recent Databricks SQL as to_timestamp_ntz; "
                        "confirm runtime and format-model strings (Snowflake FF/TZH vs Spark)"
                    ),
                    severity=Severity.INFO,
                )
            )

        for stmt in ctx.statements:
            for node in stmt.find_all(exp.DataType):
                name = dtype_name(node)
                if (
                    name in {"TIMESTAMPTZ", "TIMESTAMPLTZ"}
                    or name.startswith("TIMESTAMP_TZ")
                    or name.startswith("TIMESTAMP_LTZ")
                ):
                    span = ctx.span_node(node)
                    # sqlglot rewrites TIMESTAMP_TZ → TIMESTAMPTZ, so the node has
                    # no meta and no matching snippet. Token fallback below pins
                    # the type name; do not keep a file-start (0, 1) span.
                    if span.start == 0 and span.end <= 1:
                        continue
                    if span.start in seen:
                        continue
                    seen.add(span.start)
                    is_tz = "TZ" in name and "LTZ" not in name
                    findings.append(
                        ctx.finding(
                            self,
                            span,
                            message=(
                                "TIMESTAMP_TZ has no Databricks type; sqlglot will emit TIMESTAMP "
                                "and drop the per-row offset"
                                if is_tz
                                else "TIMESTAMP_LTZ maps roughly to Databricks TIMESTAMP (session TZ), not a stored offset"
                            ),
                            severity=Severity.ERROR if is_tz else self.severity,
                        )
                    )
        # Token fallback for type names sqlglot may have rewritten.
        for tok in find_name_tokens(
            ctx.tokens, {"TIMESTAMP_TZ", "TIMESTAMP_LTZ", "TIMESTAMPTZ", "TIMESTAMPLTZ"}
        ):
            if any(f.span.start == tok.start for f in findings):
                continue
            findings.append(ctx.finding(self, ctx.span_token(tok)))
        return findings


class ConvertTimezoneRule(Rule):
    code = "SFDB025"
    name = "convert-timezone"
    severity = Severity.WARNING
    message = (
        "CONVERT_TIMEZONE 2-arg form treats TIMESTAMP_NTZ as UTC in Snowflake; "
        "Databricks 2-arg uses the session timezone as the source"
    )
    explanation = (
        "Snowflake `CONVERT_TIMEZONE(target_tz, source_ts)` (2-arg) interprets a "
        "`TIMESTAMP_NTZ` source as **UTC**, a `TIMESTAMP_TZ` using its stored offset, "
        "and a `TIMESTAMP_LTZ` using the session TZ. The 3-arg form "
        "`CONVERT_TIMEZONE(source_tz, target_tz, timestamp)` is wall-clock conversion "
        "and ignores any offset stored on the value.\n\n"
        "Databricks `convert_timezone([sourceTz,] targetTz, sourceTs)` (DBR 13.3+) takes "
        "the **source first** in the 3-arg form (same order as Snowflake) but the 2-arg "
        "form uses the **session timezone** as the source, not UTC. Return type is "
        "`TIMESTAMP_NTZ`. sqlglot emits `CONVERT_TIMEZONE` unchanged, which is "
        "syntactically legal and semantically wrong for NTZ inputs on the 2-arg path."
    )
    suggestion = (
        "Prefer the 3-arg form `convert_timezone('UTC', target_tz, ts)` whenever "
        "Snowflake 2-arg was used on NTZ data. Store TZ-aware values as TIMESTAMP "
        "(instant) plus an optional offset column."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/convert_timezone",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/convert_timezone",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, {"CONVERT_TIMEZONE"}):
            args = site.arg_texts(ctx.source)
            if len(args) == 2:
                findings.append(
                    ctx.finding(
                        self,
                        ctx.span_offsets(site.start, site.end),
                        message=(
                            "2-arg CONVERT_TIMEZONE: Snowflake treats TIMESTAMP_NTZ as UTC; "
                            "Databricks uses the session timezone as the source"
                        ),
                        suggestion=(
                            f"convert_timezone('UTC', {args[0]}, {args[1]})  -- if the Snowflake "
                            "source was NTZ wall-clock UTC; otherwise pass an explicit source TZ"
                        ),
                    )
                )
            else:
                findings.append(
                    ctx.finding(
                        self,
                        ctx.span_offsets(site.start, site.end),
                        message=(
                            "3-arg CONVERT_TIMEZONE argument order matches Databricks, but "
                            "Snowflake ignores the value's stored TZ offset; verify TIMESTAMP_TZ inputs"
                        ),
                        severity=Severity.INFO,
                    )
                )
        return findings


class DivisionRule(Rule):
    code = "SFDB019"
    name = "division"
    severity = Severity.WARNING
    message = (
        "Snowflake `/` on NUMBER is exact decimal; Spark `/` is DOUBLE. "
        "DIV0 / DIV0NULL have no builtin equivalent"
    )
    explanation = (
        "Snowflake integer and `NUMBER(p,s)` division with `/` returns NUMBER (precise "
        "decimal). `1/2` is `0.5` with decimal scale, not a binary float. Division by "
        "zero errors unless you use `DIV0` (returns 0) or `DIV0NULL` (returns NULL).\n\n"
        "Spark / Databricks SQL: `/` always returns `DOUBLE`. That is close for many "
        "dashboards and wrong for money, keys, and long NUMBER(38) values (binary "
        "floating-point rounding). Integer truncation is `DIV`, not `/`. sqlglot "
        "rewrites `DIV0(a, b)` to `IF(b = 0 AND NOT a IS NULL, 0, a / b)` which is a "
        "reasonable sketch but still uses `DOUBLE` division and is not what `--fix` "
        "should apply blindly to financial SQL.\n\n"
        "This rule flags `DIV0` / `DIV0NULL` always, and `/` only when an operand looks "
        "integer-typed (integer literals or `::INT` / `::NUMBER` / `::BIGINT` casts)."
    )
    suggestion = (
        "For exact decimal: `CAST(a AS DECIMAL(38, 12)) / CAST(b AS DECIMAL(38, 12))`. "
        "For DIV0: `try_divide(a, b)` is NULL on /0 (like DIV0NULL), or "
        "`if(b = 0, 0, a / b)` to mimic DIV0 (still DOUBLE unless you cast)."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/operators-arithmetic",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/slash",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, {"DIV0", "DIV0NULL"}):
            args = site.arg_texts(ctx.source)
            a, b = (args + ["<n>", "<d>"])[:2]
            if site.name == "DIV0":
                replacement = f"if({b} = 0, 0, {a} / {b})"
            else:
                replacement = f"try_divide({a}, {b})"
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    message=f"{site.name} is Snowflake-only",
                    suggestion=f"Rewrite to `{replacement}` and cast to DECIMAL if you need exact scale.",
                    fix=TextEdit(site.start, site.end, replacement),
                    severity=Severity.ERROR,
                )
            )

        # Heuristic: integer_literal / integer_literal or cast-to-int division.
        for stmt in ctx.statements:
            for node in stmt.find_all(exp.Div):
                if _looks_exact_numeric(node.this) or _looks_exact_numeric(node.expression):
                    span = ctx.span_node(node)
                    if any(
                        f.span.start <= span.start < f.span.end and f.code == self.code
                        for f in findings
                    ):
                        continue
                    findings.append(
                        ctx.finding(
                            self,
                            span,
                            message=(
                                "Division involving NUMBER/INT is exact decimal in Snowflake "
                                "and DOUBLE in Spark -- rounding and /0 behavior change"
                            ),
                        )
                    )
        return findings


def _looks_exact_numeric(node: exp.Expression | None) -> bool:
    if node is None:
        return False
    if isinstance(node, exp.Literal) and not node.is_string:
        text = node.this if isinstance(node.this, str) else str(node.this)
        return "." not in text and "e" not in text.lower()
    if isinstance(node, exp.Cast):
        name = dtype_name(node.args.get("to"))
        return name in {
            "INT",
            "INTEGER",
            "BIGINT",
            "SMALLINT",
            "TINYINT",
            "DECIMAL",
            "NUMERIC",
            "NUMBER",
            "LONG",
        }
    return False


class HashRule(Rule):
    code = "SFDB029"
    name = "hash"
    severity = Severity.WARNING
    message = (
        "Snowflake HASH() is a 64-bit stable function; Spark hash() is a 32-bit "
        "Murmur3 and will not match"
    )
    explanation = (
        "Snowflake `HASH(*exprs)` returns a signed 64-bit NUMBER. It is widely used as "
        "a cheap surrogate key, change-data fingerprint, and `ORDER BY HASH(id)` "
        "shuffle. The algorithm is Snowflake-specific and stable across Snowflake "
        "releases, **not** Murmur, xxhash, or MD5.\n\n"
        "Databricks / Spark `hash()` returns a 32-bit INT Murmur3-32 of the UTF-8/"
        "binary representation and is **not stable across types** (`hash(1::INT)` ≠ "
        "`hash(1::BIGINT)`). `xxhash64` is closer in width but still a different "
        "algorithm -- values will not match Snowflake `HASH`. sqlglot leaves `HASH(...)` "
        "unchanged, so the SQL runs and every key changes.\n\n"
        "If the hash was persisted (SCD2 keys, dedup tables, incrementals), you must "
        "either keep Snowflake hashes as data or rebuild downstream keys, not transpile "
        "the function."
    )
    suggestion = (
        "Do not replace HASH() expecting equal values. For new fingerprints use "
        "`xxhash64` or `sha2(concat_ws('||', ...), 256)` and backfill. For joins to "
        "existing Snowflake-hashed keys, export the hash column as data."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/hash",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/hash",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, {"HASH"}):
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                )
            )
        return findings


class EqualNullRule(Rule):
    code = "SFDB030"
    name = "equal-null"
    severity = Severity.ERROR
    message = "EQUAL_NULL is Snowflake-only; Databricks uses `<=>` or `IS NOT DISTINCT FROM`"
    explanation = (
        "Snowflake `EQUAL_NULL(a, b)` is a null-safe equality: `NULL` equals `NULL` "
        "and returns TRUE/FALSE, never NULL. Databricks SQL does not implement "
        "`EQUAL_NULL`. The portable forms are `a <=> b` (Spark null-safe equal) and "
        "the ANSI `a IS NOT DISTINCT FROM b`.\n\n"
        "sqlglot currently emits `EQUAL_NULL` for Databricks, which will fail to parse "
        "or resolve. `EQUAL_NULL` is not the same as `COALESCE(a = b, FALSE)` because "
        "that form treats `NULL = NULL` as FALSE."
    )
    suggestion = "Rewrite `EQUAL_NULL(a, b)` to `a <=> b` or `a IS NOT DISTINCT FROM b`."
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/equal_null",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/eqnullsafe",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, {"EQUAL_NULL"}):
            args = site.arg_texts(ctx.source)
            if len(args) >= 2:
                replacement = f"({args[0]} <=> {args[1]})"
            else:
                replacement = None
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    suggestion=f"Rewrite to `{replacement}`." if replacement else self.suggestion,
                    fix=TextEdit(site.start, site.end, replacement) if replacement else None,
                    severity=Severity.ERROR,
                )
            )
        # AST fallback if sqlglot folded it.
        for stmt in ctx.statements:
            for node in stmt.find_all(exp.Anonymous):
                if str(node.this).upper() == "EQUAL_NULL":
                    span = ctx.span_node(node)
                    if any(f.span.start == span.start for f in findings):
                        continue
                    findings.append(ctx.finding(self, span, severity=Severity.ERROR))
        return findings


class LikeAnyRule(Rule):
    code = "SFDB031"
    name = "like-any"
    severity = Severity.INFO
    message = (
        "LIKE ANY / ILIKE ANY / LIKE ALL are supported in Databricks SQL; they are "
        "not portable to open-source Spark SQL"
    )
    explanation = (
        "Snowflake `expr ILIKE ANY ('%a%', '%b%')` (also `LIKE ANY`, `LIKE ALL`, "
        "`ILIKE ALL`, `SOME`) is a quantified predicate. Databricks SQL implements the "
        "same quantified `LIKE` / `ILIKE` forms. Apache Spark SQL does not: you must "
        "expand to `OR` / `AND` chains or `exists` over an array of patterns.\n\n"
        "Flagged as info so DBSQL migrations are not noisy; select this rule as error "
        "if the same files must run on OSS Spark."
    )
    suggestion = (
        "`col ILIKE ANY ('%a%', '%b%')` → `col ILIKE '%a%' OR col ILIKE '%b%'` "
        "(or `aggregate(array('%a%','%b%'), false, (acc, p) -> acc OR col ILIKE p)`)."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/like_any",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/ilike",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        tokens = ctx.tokens
        for i, tok in enumerate(tokens):
            name = token_name(tok)
            if name not in {"LIKE", "ILIKE"}:
                continue
            nxt = tokens[i + 1] if i + 1 < len(tokens) else None
            if nxt is None or token_name(nxt) not in {"ANY", "ALL", "SOME"}:
                continue
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_token(tok),
                    message=f"{name} {token_name(nxt)} is Databricks SQL-only among Spark engines",
                )
            )
        return findings
