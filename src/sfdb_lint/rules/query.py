from __future__ import annotations

from sqlglot import exp
from sqlglot.tokens import TokenType

from sfdb_lint.models import Finding, Severity, TextEdit
from sfdb_lint.rules.base import LintContext, Rule
from sfdb_lint.rules.helpers import ORDER_STOP, tokens_contain_nulls
from sfdb_lint.tokens import clause_end, token_name


class QualifyRule(Rule):
    code = "SFDB007"
    name = "qualify"
    severity = Severity.INFO
    message = "QUALIFY is supported in Databricks SQL (DBR 12.0+) but not in open-source Spark SQL"
    explanation = (
        "Snowflake `QUALIFY` filters on window-function results without a subquery. "
        "Databricks SQL and DBR 12.0+ accept `QUALIFY` with the same shape (at least "
        "one window function in the SELECT list or the QUALIFY predicate). Apache Spark "
        "SQL does not implement QUALIFY; the portable rewrite is a subquery / CTE:\n\n"
        "  SELECT * FROM (SELECT ..., ROW_NUMBER() OVER (...) AS rn FROM ...) WHERE rn = 1\n\n"
        "Default severity is info so DBSQL migrations are not flooded. Raise it to "
        "error if these files also have to run on OSS Spark."
    )
    suggestion = (
        "On Databricks SQL, QUALIFY can stay. For OSS Spark, wrap the window in a "
        "subquery and filter in WHERE."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/constructs/qualify",
        "https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-qry-select",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for tok in ctx.tokens:
            if token_name(tok) == "QUALIFY":
                findings.append(ctx.finding(self, ctx.span_token(tok)))
        return findings


class MergeRule(Rule):
    code = "SFDB008"
    name = "merge"
    severity = Severity.WARNING
    message = (
        "MERGE runs on Databricks only against Delta and errors when multiple source "
        "rows match one target row for UPDATE"
    )
    explanation = (
        "Snowflake `MERGE` is a general table operation. Databricks `MERGE INTO` is "
        "**Delta-only** (or UniForm/Iceberg tables that support merge) and is strict "
        "about cardinality: if more than one source row matches a target row and the "
        "action is UPDATE (or a conditional DELETE that is not an unconditional "
        "delete), the statement fails. Snowflake is similarly strict for updates, but "
        "pipelines that accidentally relied on non-deterministic 'last row wins' "
        "behavior, or that merge from a STREAM with duplicates, surface here.\n\n"
        "Other gaps: Databricks requires every `WHEN MATCHED` clause except the last "
        "to carry an `AND` predicate. `UPDATE SET *` / `INSERT *` match **by column "
        "name**, not position, and extra target columns become NULL (or, with schema "
        "evolution, new columns). Snowflake `MERGE` from a stream + `METADATA$ACTION` "
        "has no in-SQL equivalent -- use Delta change data feed. sqlglot will emit "
        "MERGE unchanged; that is necessary but not sufficient."
    )
    suggestion = (
        "Deduplicate the source on the merge key (`QUALIFY ROW_NUMBER() ... = 1`) "
        "before MERGE. Target a Delta table. Prefer explicit `UPDATE SET col = ...` "
        "over `SET *` until column names match 1:1."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/sql/merge",
        "https://docs.databricks.com/aws/en/sql/language-manual/delta-merge-into",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for stmt in ctx.statements:
            if not isinstance(stmt, exp.Merge):
                continue
            span = ctx.span_node(stmt, fallback=ctx.source.span(0, min(5, len(ctx.text))))
            matched = 0
            whens = stmt.args.get("whens")
            when_list = whens.expressions if whens is not None else []
            for when in when_list:
                if when.args.get("matched"):
                    matched += 1
            extra = ""
            if matched > 1:
                extra = (
                    f" This statement has {matched} WHEN MATCHED clauses; Databricks "
                    "requires an AND condition on every WHEN MATCHED except the last."
                )
            findings.append(
                ctx.finding(
                    self,
                    span,
                    message=self.message + extra,
                )
            )
        if not findings:
            for tok in ctx.tokens:
                if tok.token_type == TokenType.MERGE:
                    findings.append(ctx.finding(self, ctx.span_token(tok)))
        return findings


class SelectTopRule(Rule):
    code = "SFDB020"
    name = "select-top"
    severity = Severity.ERROR
    message = "SELECT TOP n is Snowflake/T-SQL syntax; Databricks uses LIMIT"
    explanation = (
        "Snowflake accepts `SELECT TOP n ...` (and `TOP n PERCENT` is **not** "
        "supported -- that is SQL Server). Spark / Databricks SQL use `LIMIT n` "
        "(optionally `LIMIT n OFFSET m` or `TABLESAMPLE`). sqlglot rewrites `TOP n` "
        "to `LIMIT n` internally, which is the correct Databricks form, but the "
        "source file will not parse on Databricks until you apply that rewrite."
    )
    suggestion = "Move `TOP n` to `LIMIT n` at the end of the query (or per branch of a UNION)."
    references = (
        "https://docs.snowflake.com/en/sql-reference/constructs/top-n",
        "https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-qry-select-limit",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for stmt in ctx.statements:
            limit = stmt.args.get("limit") if isinstance(stmt, exp.Select) else None
            if isinstance(stmt, exp.Union):
                continue
            if isinstance(limit, exp.Limit) and limit.meta.get("top"):
                span = ctx.span_node(limit)
                findings.append(
                    ctx.finding(
                        self,
                        span,
                        suggestion="Replace SELECT TOP n with LIMIT n at the end of the SELECT.",
                    )
                )
        # Token fallback: TOP after SELECT / SELECT DISTINCT
        tokens = ctx.tokens
        for i, tok in enumerate(tokens):
            if token_name(tok) != "TOP":
                continue
            prev = tokens[i - 1] if i else None
            nxt = tokens[i + 1] if i + 1 < len(tokens) else None
            if nxt is None or nxt.token_type not in {
                TokenType.NUMBER,
                TokenType.VAR,
                TokenType.L_PAREN,
            }:
                continue
            if prev is not None and token_name(prev) not in {"SELECT", "DISTINCT", "ALL"}:
                # TOP could still be a column; require SELECT ... TOP n pattern.
                if prev.token_type not in {TokenType.DISTINCT}:
                    continue
            findings.append(ctx.finding(self, ctx.span_token(tok)))
        # Dedupe by line
        uniq: dict[int, Finding] = {}
        for f in findings:
            uniq.setdefault(f.span.line, f)
        return list(uniq.values())


class StarExcludeRule(Rule):
    code = "SFDB024"
    name = "star-exclude"
    severity = Severity.WARNING
    message = "SELECT * EXCLUDE / RENAME / REPLACE is Snowflake syntax; Databricks uses * EXCEPT"
    explanation = (
        "Snowflake supports `SELECT * EXCLUDE (col, ...)`, `* RENAME (a AS b)`, and "
        "`* REPLACE (expr AS col)` (also `ILIKE` column globbing). Databricks SQL "
        "implements `* EXCEPT (col, ...)` -- note the keyword **EXCEPT**, not EXCLUDE -- "
        "and does not implement Snowflake `RENAME` / `REPLACE` on the star.\n\n"
        "sqlglot already rewrites `EXCLUDE` to `EXCEPT` in the AST, which is the right "
        "Databricks text. It will still fail if you also used `RENAME` or `REPLACE`. "
        "Do not confuse `* EXCEPT` with the set operator `EXCEPT`."
    )
    suggestion = (
        "`SELECT * EXCLUDE (secret)` → `SELECT * EXCEPT (secret)`. For RENAME/REPLACE, "
        "list columns explicitly or wrap in a subquery."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/sql/select",
        "https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-qry-select",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for stmt in ctx.statements:
            for star in stmt.find_all(exp.Star):
                extras = []
                if star.args.get("except_"):
                    extras.append("EXCLUDE/EXCEPT")
                if star.args.get("rename"):
                    extras.append("RENAME")
                if star.args.get("replace"):
                    extras.append("REPLACE")
                if not extras:
                    continue
                findings.append(
                    ctx.finding(
                        self,
                        ctx.span_node(star),
                        message=(
                            "SELECT * "
                            + " / ".join(extras)
                            + ": Databricks uses * EXCEPT (cols) and has no star RENAME/REPLACE"
                        ),
                    )
                )
        if findings:
            return findings
        # Token fallback when sqlglot failed to parse the star clause.
        for i, tok in enumerate(ctx.tokens):
            if token_name(tok) != "EXCLUDE":
                continue
            window = ctx.tokens[max(0, i - 6) : i]
            if not any(t.token_type == TokenType.STAR for t in window):
                continue
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_token(tok),
                    message="SELECT * EXCLUDE: Databricks uses * EXCEPT (col, ...)",
                )
            )
        return findings


class NullOrderingRule(Rule):
    code = "SFDB018"
    name = "null-ordering"
    severity = Severity.WARNING
    message = (
        "ORDER BY without NULLS FIRST/LAST: Snowflake defaults NULLS LAST for ASC; "
        "Spark defaults NULLS FIRST"
    )
    explanation = (
        "Snowflake's default (`DEFAULT_NULL_ORDERING = LAST`) treats NULLs as higher "
        "than any non-NULL: `ORDER BY x ASC` is `NULLS LAST`, `ORDER BY x DESC` is "
        "`NULLS FIRST`. Spark SQL / Databricks default the opposite of that for ASC "
        "(`NULLS FIRST` on ASC, `NULLS LAST` on DESC).\n\n"
        "This flips the first/last rows of every sort that does not name NULLS "
        "explicitly -- including `ROW_NUMBER() OVER (ORDER BY ...)`, `QUALIFY`, `TOP`/"
        "`LIMIT` 'latest row' patterns, and `MERGE` dedup. sqlglot's Snowflake parser "
        "injects `NULLS LAST/FIRST` into the AST to preserve Snowflake semantics; "
        "emitting that Databricks SQL is the correct fix. Blind transpile of the rest "
        "of the statement is not."
    )
    suggestion = (
        "Write `ORDER BY col ASC NULLS LAST` / `DESC NULLS FIRST` explicitly (Snowflake "
        "defaults) so both engines agree."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/constructs/order-by",
        "https://spark.apache.org/docs/latest/sql-ref-syntax-qry-select-orderby.html",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        tokens = ctx.tokens
        for i, tok in enumerate(tokens):
            # sqlglot lexes `ORDER BY` as a single ORDER_BY token.
            if tok.token_type != TokenType.ORDER_BY:
                continue
            end = clause_end(tokens, i + 1, ORDER_STOP)
            clause = list(tokens[i:end])
            if tokens_contain_nulls(clause):
                continue
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_token(tok),
                    suggestion=(
                        "Add NULLS LAST to each ASC key and NULLS FIRST to each DESC key "
                        "(Snowflake defaults)."
                    ),
                    fix=_nulls_fix_for_clause(ctx, i, end),
                )
            )
        return findings


def _nulls_fix_for_clause(ctx: LintContext, order_idx: int, end_idx: int) -> TextEdit | None:
    """Insert Snowflake-default NULLS markers into a simple ORDER BY clause."""
    tokens = ctx.tokens[order_idx:end_idx]
    if not tokens:
        return None
    # Only auto-fix a single identifier/column list without function calls, so we
    # don't split on commas inside expressions we don't understand.
    depth = 0
    for tok in tokens:
        if tok.token_type == TokenType.L_PAREN:
            depth += 1
        elif tok.token_type == TokenType.R_PAREN:
            depth -= 1
        if depth < 0:
            return None
    if depth != 0:
        return None
    start = tokens[0].start
    end = tokens[-1].end + 1
    original = ctx.text[start:end]
    # Work on the text after ORDER BY.
    try:
        by_at = original.upper().index("BY")
    except ValueError:
        return None
    prefix = original[: by_at + 2]
    rest = original[by_at + 2 :]
    parts = _split_top_level(rest)
    rewritten: list[str] = []
    for part in parts:
        stripped = part.strip()
        upper = stripped.upper()
        if "NULLS" in upper:
            rewritten.append(part)
            continue
        desc = upper.endswith(" DESC") or " DESC " in upper
        nulls = "NULLS FIRST" if desc else "NULLS LAST"
        rewritten.append(f"{part.rstrip()} {nulls}")
    return TextEdit(start, end, prefix + ",".join(rewritten))


def _split_top_level(text: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_single = False
    in_double = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
        elif ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
        elif ch == "(" and not in_single and not in_double:
            depth += 1
            buf.append(ch)
        elif ch == ")" and not in_single and not in_double:
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0 and not in_single and not in_double:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


class IdentifierCaseRule(Rule):
    code = "SFDB017"
    name = "identifier-case"
    severity = Severity.INFO
    message = (
        "Quoted identifiers: Snowflake stores unquoted names UPPER and quoted names "
        "verbatim; Spark lowercases unquoted names and uses backticks"
    )
    explanation = (
        "Snowflake folds **unquoted** identifiers to UPPERCASE for storage and lookup. "
        "Double-quoted identifiers are case-sensitive and can contain spaces, `$`, and "
        'punctuation (`"MixedCase"`, `"col name"`). Spark SQL folds unquoted '
        "identifiers to lowercase and delimits with backticks. Double quotes are "
        "string literals unless ANSI mode is on.\n\n"
        'A table created in Snowflake as `"SalesData"` (or migrated via Parquet with '
        "that name) will not resolve from unquoted `salesdata` the same way on both "
        "engines. `$` is legal in Snowflake unquoted identifiers (`METADATA$ACTION`) "
        "and illegal in Spark regular identifiers.\n\n"
        "This rule flags double-quoted identifiers that are not all-uppercase (the "
        "ones that actually depend on case) and `$` in names. Unquoted identifiers are "
        "not flagged -- that would be every column."
    )
    suggestion = (
        'Replace `"MixedCase"` with `` `MixedCase` `` and enable ANSI mode, or fold '
        "everything to lowercase during the table move. Rename `METADATA$ACTION` to "
        "a Spark-legal column (`_change_type` on CDF)."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/identifiers-syntax",
        "https://spark.apache.org/docs/latest/sql-ref-identifier.html",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for stmt in ctx.statements:
            for ident in stmt.find_all(exp.Identifier):
                name = ident.this if isinstance(ident.this, str) else str(ident.this)
                if ident.quoted and name != name.upper():
                    span = ctx.span_node(ident)
                    quoted = ctx.text[span.start : span.end]
                    replacement = None
                    if quoted.startswith('"') and quoted.endswith('"') and len(quoted) >= 2:
                        inner = quoted[1:-1].replace("`", "``")
                        replacement = f"`{inner}`"
                    findings.append(
                        ctx.finding(
                            self,
                            span,
                            message=(
                                f'Quoted identifier "{name}" is case-sensitive in Snowflake; '
                                "use backticks on Databricks and keep the exact case"
                            ),
                            suggestion=(
                                f"Rewrite to `{replacement}`." if replacement else self.suggestion
                            ),
                            fix=(
                                TextEdit(span.start, span.end, replacement) if replacement else None
                            ),
                        )
                    )
                elif "$" in name:
                    findings.append(
                        ctx.finding(
                            self,
                            ctx.span_node(ident),
                            message=(
                                f"Identifier `{name}` contains `$`, which is legal in Snowflake "
                                "and not in Spark regular identifiers"
                            ),
                            severity=Severity.WARNING,
                        )
                    )
        return findings
