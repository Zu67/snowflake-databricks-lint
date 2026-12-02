from __future__ import annotations

from sqlglot import exp

from sfdb_lint.models import Finding, Severity
from sfdb_lint.rules.base import LintContext, Rule
from sfdb_lint.tokens import find_calls, find_name_tokens


class FlattenRule(Rule):
    code = "SFDB001"
    name = "flatten"
    severity = Severity.ERROR
    message = "FLATTEN / LATERAL FLATTEN is Snowflake-only; Databricks has no SEQ/KEY/PATH/INDEX/THIS schema"
    explanation = (
        "Snowflake `FLATTEN` (typically `LATERAL FLATTEN` or `TABLE(FLATTEN(...))`) unnests "
        "VARIANT/ARRAY/OBJECT values and always projects the columns SEQ, KEY, PATH, INDEX, "
        "VALUE, and THIS. Optional named arguments `input`, `path`, `outer`, `recursive`, and "
        "`mode` (`OBJECT` | `ARRAY` | `BOTH`) have no Databricks equivalent.\n\n"
        "Databricks / Spark SQL uses `EXPLODE` / `EXPLODE_OUTER` / `INLINE` / `POSEXPLODE`, "
        "usually via `LATERAL VIEW`. Those functions emit a single value column (plus "
        "position for `POSEXPLODE`), not the FLATTEN column set. sqlglot will happily "
        "rewrite `FLATTEN` to `EXPLODE(...)` with Snowflake kwargs still attached -- that "
        "SQL will not run on Databricks.\n\n"
        "Map `VALUE` to the exploded element, `INDEX`/`SEQ` to `POSEXPLODE`, `KEY` to "
        "`EXPLODE` of `MAP_ENTRIES` / `FROM_JSON` object keys, and `OUTER` to "
        "`EXPLODE_OUTER`. Recursive flatten has no one-line equivalent; walk nested "
        "arrays in a recursive CTE or higher-order function."
    )
    suggestion = (
        "Replace `LATERAL FLATTEN(INPUT => t.arr)` with "
        "`LATERAL VIEW OUTER EXPLODE(t.arr) AS _f(value)` (or `POSEXPLODE` if you need "
        "INDEX). Re-alias VALUE/KEY/SEQ explicitly; do not keep sqlglot's EXPLODE(input => ...) form."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/flatten",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/explode",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[int] = set()

        for site in find_calls(ctx.tokens, {"FLATTEN"}):
            seen.add(site.start)
            args = site.arg_texts(ctx.source)
            named = any("=>" in a for a in args)
            suggestion = (
                "Rewrite as LATERAL VIEW EXPLODE(...) / EXPLODE_OUTER / POSEXPLODE. "
                "Keep only the VALUE (and INDEX if needed); SEQ, KEY, PATH, and THIS "
                "must be rebuilt by hand."
            )
            if named:
                suggestion += (
                    " Named arguments path/outer/recursive/mode are Snowflake-only; "
                    "filter the exploded element instead of `path =>`."
                )
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    suggestion=suggestion,
                )
            )

        # TABLE(FLATTEN) already covered by find_calls; catch the keyword if it
        # was used without parentheses in unusual macro expansions.
        for tok in find_name_tokens(ctx.tokens, {"FLATTEN"}):
            if tok.start in seen:
                continue
            findings.append(ctx.finding(self, ctx.span_token(tok)))

        # sqlglot rewrites FLATTEN to Explode with Snowflake kwargs -- catch that
        # if the original keyword was already consumed / comments stripped.
        for stmt in ctx.statements:
            for node in stmt.find_all(exp.Explode):
                kwargs = []
                this = node.args.get("this")
                if isinstance(this, exp.Kwarg):
                    kwargs.append(this.name.upper() if this.name else this.sql())
                for item in node.args.get("expressions") or []:
                    if isinstance(item, exp.Kwarg):
                        kwargs.append((item.name or item.sql()).upper())
                if any(k in {"INPUT", "PATH", "OUTER", "RECURSIVE", "MODE"} for k in kwargs):
                    span = ctx.span_node(node)
                    if any(span.start == f.span.start for f in findings):
                        continue
                    findings.append(ctx.finding(self, span))
        return findings
