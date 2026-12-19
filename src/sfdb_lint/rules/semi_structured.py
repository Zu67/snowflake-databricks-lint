from __future__ import annotations

from sqlglot import exp
from sqlglot.tokens import TokenType

from sfdb_lint.models import Finding, Severity, TextEdit
from sfdb_lint.rules.base import LintContext, Rule
from sfdb_lint.tokens import find_calls, is_ident


class VariantColonRule(Rule):
    code = "SFDB002"
    name = "variant-colon"
    severity = Severity.WARNING
    message = (
        "Snowflake `:` path extraction and GET/GET_PATH implicitly parse JSON strings; "
        "Databricks `:` is VARIANT-only"
    )
    explanation = (
        "Snowflake's colon operator (`src:path`, `src:path[0].foo::TYPE`) walks VARIANT, "
        "OBJECT, and ARRAY values. It also accepts a VARCHAR that contains JSON and "
        "parses it on the fly. `GET`, `GET_PATH`, `GET_IGNORE_CASE`, and `:` combined "
        "with `::` casts (`col:foo::STRING`) are the idiomatic Snowflake semi-structured "
        "API.\n\n"
        "Databricks SQL now has a VARIANT type and a `:` operator, plus `parse_json`. "
        "The operator does **not** implicitly parse STRING/VARCHAR JSON -- you must "
        "`parse_json(col):path` (or `get_json_object` / `from_json` for STRING). "
        "`GET_IGNORE_CASE` has no builtin equivalent (VARIANT field names are "
        "case-sensitive). `::TYPE` casts after a path usually become "
        "`CAST(expr AS TYPE)` or `TRY_CAST`; silent NULL-on-failure differs from "
        "Snowflake's `TRY_PARSE_JSON` / `TRY_TO_*` family.\n\n"
        "sqlglot transpiles `col:foo` to Databricks `col:foo`, which is only correct "
        "when the column is already VARIANT."
    )
    suggestion = (
        "If the column is JSON text, wrap it: `parse_json(col):path` or "
        "`get_json_object(col, '$.path')`. If it is VARIANT, `col:path` is fine on "
        "DBSQL 2024.35+; still replace `GET_IGNORE_CASE` and verify `::` casts."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/data-types-semistructured",
        "https://docs.databricks.com/aws/en/semistructured/variant",
    )

    _FUNCS = ("GET_PATH", "GET_IGNORE_CASE", "JSON_EXTRACT_PATH_TEXT")

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[int] = set()
        tokens = ctx.tokens

        # sqlglot's JSONExtract nodes often have empty meta, so a colon token
        # plus its left-hand identifier is the reliable span (`payload:user`).
        # Skip bind variables (`:id`, `WHERE x = :id`) which have no ident on
        # the left of the colon.
        for i, tok in enumerate(tokens):
            if tok.token_type != TokenType.COLON:
                continue
            prev = tokens[i - 1] if i else None
            if prev is None:
                continue
            if not (is_ident(prev) or prev.token_type in {TokenType.R_PAREN, TokenType.R_BRACKET}):
                continue
            if tok.start in seen or prev.start in seen:
                continue
            seen.add(tok.start)
            seen.add(prev.start)
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(prev.start, tok.end + 1),
                    message=(
                        self.message + " This colon-path was parsed from Snowflake `:`. "
                        "Confirm the left-hand side is VARIANT on Databricks, not a JSON string."
                    ),
                )
            )

        def _overlaps(span_start: int, span_end: int) -> bool:
            return any(span_start < f.span.end and f.span.start < span_end for f in findings)

        for stmt in ctx.statements:
            for node in stmt.find_all(exp.JSONExtract, exp.JSONExtractScalar):
                span = ctx.span_node(node)
                if span.start in seen or _overlaps(span.start, span.end):
                    continue
                if span.start == 0 and span.end <= 1:
                    continue
                seen.add(span.start)
                requires_json = bool(
                    node.args.get("requires_json") or node.args.get("variant_extract")
                )
                extra = (
                    " This colon-path was parsed from Snowflake `:` / GET_PATH. "
                    "Confirm the left-hand side is VARIANT on Databricks, not a JSON string."
                    if requires_json
                    else ""
                )
                findings.append(
                    ctx.finding(
                        self,
                        span,
                        message=self.message + extra,
                    )
                )

        for site in find_calls(ctx.tokens, self._FUNCS):
            if site.start in seen:
                continue
            seen.add(site.start)
            suggestion = self.suggestion
            if site.name == "GET_IGNORE_CASE":
                suggestion = (
                    "Databricks VARIANT field access is case-sensitive. Normalize keys "
                    "on ingest, or explode `map_keys` and compare with `lower()`."
                )
            elif site.name == "GET_PATH":
                args = site.arg_texts(ctx.source)
                path = args[1] if len(args) > 1 else "'<path>'"
                suggestion = (
                    f"Prefer `{{col}}:path` on VARIANT or `get_json_object({{col}}, {path})` "
                    "on JSON strings. GET_PATH is not a Databricks builtin."
                )
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    suggestion=suggestion,
                )
            )

        for site in find_calls(ctx.tokens, {"GET"}):
            # GET(variant, field) -- also Spark GET for maps/arrays, so only flag
            # when a named Snowflake-style argument or string field is used in
            # combination with VARIANT idioms. Flag all 2-arg GET calls; Spark's
            # GET(array, index) is index-based and a likely semantic collision.
            if site.start in seen:
                continue
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    message=(
                        "GET() is overloaded: Snowflake GET(VARIANT, field) vs Spark "
                        "GET(array, index). Confirm you want Databricks `element_at` / `:` "
                        "rather than a positional array get"
                    ),
                    suggestion="VARIANT field: `col:field` or `col['field']`. Array element: `element_at(col, 1-based)` (Spark `element_at` is 1-based; Snowflake GET on arrays is 0-based).",
                )
            )
        return findings


class ObjectArrayConstructRule(Rule):
    code = "SFDB021"
    name = "object-array-construct"
    severity = Severity.WARNING
    message = "OBJECT_CONSTRUCT / ARRAY_CONSTRUCT are Snowflake builders; Databricks uses named_struct / array / map"
    explanation = (
        "Snowflake `OBJECT_CONSTRUCT(k, v, ...)` builds an OBJECT (JSON object / map) and "
        "drops keys whose value is NULL. `OBJECT_CONSTRUCT_KEEP_NULL` keeps them. "
        "`ARRAY_CONSTRUCT` builds a VARIANT array (heterogeneous, NULL-preserving). "
        "`OBJECT_AGG` / `ARRAY_AGG` have related NULL-skipping defaults.\n\n"
        "sqlglot rewrites `OBJECT_CONSTRUCT('a', 1)` to `STRUCT(1 AS a)` and "
        "`ARRAY_CONSTRUCT` to `ARRAY(...)`. That is not a perfect mapping: Spark "
        "`STRUCT` is a typed row, not a map; `NAMED_STRUCT` / `MAP` / `FROM_JSON` "
        "are closer to OBJECT depending on whether keys are fixed. `ARRAY` is typed "
        "and homogeneous unless you use VARIANT. sqlglot also injects "
        "`ARRAY_AGG(...) FILTER (WHERE x IS NOT NULL)` for Snowflake `ARRAY_AGG`, "
        "then drops the filter when emitting Databricks `COLLECT_LIST` -- NULL "
        "handling can flip silently."
    )
    suggestion = (
        "Fixed keys: `named_struct('a', 1, 'b', 2)`. Open keys: `map('a', 1, 'b', 2)`. "
        "Arrays: `array(1, 2)` or `array(parse_json(...))`. Do not keep "
        "`STRUCT(1 AS a)` if downstream code expects map-style `obj:a` access."
    )
    references = (
        "https://docs.snowflake.com/en/sql-reference/functions/object_construct",
        "https://docs.databricks.com/aws/en/sql/language-manual/functions/named_struct",
    )

    _FUNCS = (
        "OBJECT_CONSTRUCT",
        "OBJECT_CONSTRUCT_KEEP_NULL",
        "ARRAY_CONSTRUCT",
        "ARRAY_CONSTRUCT_COMPACT",
        "OBJECT_AGG",
        "OBJECT_DELETE",
        "OBJECT_INSERT",
        "OBJECT_KEYS",
        "OBJECT_PICK",
    )

    def check(self, ctx: LintContext) -> list[Finding]:
        findings: list[Finding] = []
        for site in find_calls(ctx.tokens, self._FUNCS):
            suggestion = self.suggestion
            fix = None
            if site.name == "ARRAY_CONSTRUCT":
                inner = ctx.text[site.open_paren.start + 1 : site.close_paren.start]
                replacement = f"array({inner.strip()})"
                fix = TextEdit(site.start, site.end, replacement)
                suggestion = f"Rewrite to `{replacement}`."
            elif site.name == "OBJECT_CONSTRUCT":
                args = site.arg_texts(ctx.source)
                if args and all(args) and len(args) % 2 == 0:
                    pairs = ", ".join(f"{args[i]}, {args[i + 1]}" for i in range(0, len(args), 2))
                    suggestion = (
                        f"Try `named_struct({pairs})` if keys are string literals, "
                        f"or `map({pairs})` if you need map/VARIANT-style access. "
                        "OBJECT_CONSTRUCT drops NULL values; named_struct does not."
                    )
            findings.append(
                ctx.finding(
                    self,
                    ctx.span_offsets(site.start, site.end),
                    suggestion=suggestion,
                    fix=fix,
                )
            )
        return findings
