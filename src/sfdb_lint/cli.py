from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sfdb_lint import __version__
from sfdb_lint.config import Config, Dialect, FailOn, JinjaMode, OutputFormat, load_config
from sfdb_lint.docs import (
    render_rule_catalog_json,
    render_rule_help,
    render_rule_help_json,
    render_rule_list,
    render_rule_table,
)
from sfdb_lint.engine import apply_fixes, collect_sql_files, lint_source, should_fail
from sfdb_lint.formatters import format_findings
from sfdb_lint.models import Finding
from sfdb_lint.source import Source


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sfdb-lint",
        description="Lint Snowflake SQL for Databricks SQL / Spark SQL migration issues.",
    )
    parser.add_argument("--version", action="version", version=f"sfdb-lint {__version__}")
    parser.add_argument(
        "paths",
        nargs="*",
        help="SQL files or directories (default: current directory). Use '-' to read stdin.",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "sarif", "markdown"),
        default=None,
        help="Output format: text (default), json, sarif. markdown is for --list-rules.",
    )
    parser.add_argument("-o", "--output", dest="output_path", help="Write the report to a file")
    parser.add_argument("--select", help="Comma-separated rule codes to enable (default: ALL)")
    parser.add_argument("--ignore", help="Comma-separated rule codes to disable")
    parser.add_argument(
        "--fail-on",
        dest="fail_on",
        choices=("error", "warning", "info", "none"),
        default=None,
        help="Minimum severity that produces a non-zero exit (default: error)",
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="Apply safe in-place rewrites for findings that have an auto-fix",
    )
    parser.add_argument(
        "--config",
        dest="config_path",
        help="Path to a pyproject.toml containing [tool.sfdb-lint]",
    )
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI colors")
    parser.add_argument(
        "--no-source",
        action="store_true",
        help="Do not print source snippets in text output",
    )
    parser.add_argument(
        "--stdin-filename",
        default="<stdin>",
        help="Filename to use when reading SQL from stdin",
    )
    parser.add_argument("--exit-zero", action="store_true", help="Always exit 0")
    parser.add_argument(
        "--list-rules",
        action="store_true",
        help="Print the rule catalog and exit",
    )
    parser.add_argument(
        "--explain",
        metavar="CODE",
        help="Print the full description of a rule and exit",
    )
    parser.add_argument(
        "--dialect",
        choices=("snowflake", "dbt"),
        default=None,
        help="snowflake (default) or dbt (always apply Jinja masking)",
    )
    parser.add_argument(
        "--dbt",
        action="store_true",
        help="Treat inputs as dbt models: Jinja-aware (alias for --dialect dbt)",
    )
    parser.add_argument(
        "--no-jinja",
        action="store_true",
        help="Do not mask Jinja/dbt templating (Jinja will produce SFDB000 parse errors)",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Print a backlog report grouped by rule and by file instead of per-finding output",
    )
    return parser


def _csv(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [part.strip() for part in value.split(",") if part.strip()]


def _load_cfg(args: argparse.Namespace) -> Config:
    explicit = Path(args.config_path) if args.config_path else None
    start = Path(args.paths[0]) if args.paths else Path.cwd()
    cfg = load_config(start=start, explicit=explicit)
    dialect: Dialect | None = args.dialect
    if args.dbt:
        dialect = "dbt"
    jinja: JinjaMode | None = None
    if args.no_jinja:
        jinja = "off"
    elif dialect == "dbt":
        jinja = "on"
    return cfg.merge(
        select=_csv(args.select),
        ignore=_csv(args.ignore),
        fail_on=args.fail_on,
        dialect=dialect,
        jinja=jinja,
    )


def _lint_paths(args: argparse.Namespace, cfg: Config) -> tuple[list[Finding], int, int]:
    raw_paths = args.paths or ["."]
    if raw_paths == ["-"]:
        sql = sys.stdin.read()
        source = Source(filename=args.stdin_filename, text=sql)
        return lint_source(source, cfg), 0, 1

    files = collect_sql_files([Path(p) for p in raw_paths], cfg)
    findings: list[Finding] = []
    fixed = 0
    for path in files:
        text = path.read_text(encoding="utf-8")
        source = Source(filename=str(path), text=text)
        file_findings = lint_source(source, cfg)
        if args.fix:
            new_text, _n = apply_fixes(source, file_findings)
            if new_text != text:
                path.write_text(new_text, encoding="utf-8")
                fixed += 1
                file_findings = lint_source(Source(filename=str(path), text=new_text), cfg)
        findings.extend(file_findings)
    findings.sort(key=lambda f: f.sort_key())
    return findings, fixed, len(files)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.explain:
        try:
            if args.output_format == "json":
                sys.stdout.write(render_rule_help_json(args.explain))
            else:
                sys.stdout.write(render_rule_help(args.explain))
        except KeyError:
            sys.stderr.write(f"unknown rule: {args.explain}\n")
            return 2
        return 0

    if args.list_rules:
        if args.output_format == "markdown":
            sys.stdout.write(render_rule_table())
        elif args.output_format == "json":
            sys.stdout.write(render_rule_catalog_json())
        else:
            sys.stdout.write(render_rule_list() + "\n")
        return 0

    cfg = _load_cfg(args)
    fmt: OutputFormat = args.output_format or "text"
    if fmt == "markdown":
        parser.error("--format markdown is only valid with --list-rules")
    if args.summary and fmt == "sarif":
        parser.error("--summary is not valid with --format sarif")
    findings, fixed, files_scanned = _lint_paths(args, cfg)
    report = format_findings(
        findings,
        fmt,
        color=not args.no_color,
        show_source=not args.no_source,
        summary=args.summary,
        files_scanned=files_scanned,
    )
    if args.output_path:
        Path(args.output_path).write_text(report, encoding="utf-8")
        if fmt == "text":
            sys.stdout.write(report)
    else:
        sys.stdout.write(report)

    if args.fix and fixed and fmt == "text":
        sys.stderr.write(f"Applied fixes in {fixed} file{'s' if fixed != 1 else ''}\n")

    if args.exit_zero:
        return 0
    fail_on: FailOn = cfg.fail_on
    return 1 if should_fail(findings, fail_on) else 0
