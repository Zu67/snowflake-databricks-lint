from __future__ import annotations

import fnmatch
from pathlib import Path

from sfdb_lint.config import Config
from sfdb_lint.jinja import contains_jinja, mask_jinja
from sfdb_lint.models import SEVERITY_RANK, Finding, Severity, TextEdit
from sfdb_lint.parse import parse_snowflake
from sfdb_lint.rules import all_rules
from sfdb_lint.rules.base import LintContext
from sfdb_lint.source import Source
from sfdb_lint.tokens import tokenize

# Directory names skipped when walking a tree. `target/` and `dbt_packages/`
# are dbt compile/deps output and would otherwise drown a migration lint.
DEFAULT_EXCLUDE_DIRS = frozenset(
    {
        "target",
        "dbt_packages",
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".tox",
        "dist",
        "build",
    }
)


def _apply_edits(text: str, edits: list[TextEdit]) -> str:
    """Apply non-overlapping edits from the end of the file so offsets stay valid."""
    ordered = sorted(edits, key=lambda e: (e.start, e.end))
    kept: list[TextEdit] = []
    last_end = -1
    for edit in ordered:
        if edit.start < last_end:
            continue
        kept.append(edit)
        last_end = edit.end
    pieces: list[str] = []
    cursor = 0
    for edit in kept:
        pieces.append(text[cursor : edit.start])
        pieces.append(edit.replacement)
        cursor = edit.end
    pieces.append(text[cursor:])
    return "".join(pieces)


def prepare_source(source: Source, config: Config | None = None) -> Source:
    """Attach a Jinja-masked ``parse_text`` when templating should be handled."""
    cfg = config or Config()
    if cfg.jinja == "off":
        return source
    if cfg.jinja == "auto" and not contains_jinja(source.text):
        return source
    result = mask_jinja(source.text)
    if not result.masked:
        return source
    return Source(filename=source.filename, text=source.text, parse_text=result.text)


def lint_source(source: Source, config: Config | None = None) -> list[Finding]:
    cfg = config or Config()
    source = prepare_source(source, cfg)
    parsed = parse_snowflake(source)
    tokens = tokenize(source.lint_text)
    ctx = LintContext(parsed=parsed, config=cfg, tokens=tokens)
    findings: list[Finding] = []
    for rule in all_rules():
        if not cfg.allows(rule.code):
            continue
        try:
            findings.extend(rule.check(ctx))
        except Exception as exc:
            span = source.span(0, min(1, len(source.text)))
            findings.append(
                Finding(
                    code=rule.code,
                    severity=Severity.ERROR,
                    message=f"internal rule error: {type(exc).__name__}: {exc}",
                    filename=source.filename,
                    span=span,
                    explanation="This is a bug in sfdb-lint, not in your SQL.",
                )
            )
    findings.sort(key=lambda f: f.sort_key())
    return findings


def apply_fixes(source: Source, findings: list[Finding]) -> tuple[str, int]:
    edits = [f.fix for f in findings if f.fix is not None]
    if not edits:
        return source.text, 0
    new_text = _apply_edits(source.text, edits)
    return new_text, 0 if new_text == source.text else len(edits)


def _is_excluded(path: Path, extra: tuple[str, ...]) -> bool:
    if any(part in DEFAULT_EXCLUDE_DIRS for part in path.parts):
        return True
    posix = path.as_posix()
    return any(fnmatch.fnmatch(posix, pat) or fnmatch.fnmatch(path.name, pat) for pat in extra)


def collect_sql_files(paths: list[Path], config: Config) -> list[Path]:
    files: list[Path] = []
    extra = config.exclude
    for raw in paths:
        path = raw.expanduser()
        if path.is_file():
            files.append(path)
            continue
        if path.is_dir():
            found = sorted(p for p in path.rglob("*.sql") if not _is_excluded(p, extra))
            files.extend(found)
            continue
        # glob
        files.extend(sorted(p for p in Path().glob(str(path)) if not _is_excluded(p, extra)))
    # De-dupe while preserving order
    seen: set[Path] = set()
    unique: list[Path] = []
    for file in files:
        resolved = file.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(file)
    return unique


def lint_files(paths: list[Path], config: Config | None = None) -> list[Finding]:
    cfg = config or Config()
    findings: list[Finding] = []
    for path in collect_sql_files(paths, cfg):
        text = path.read_text(encoding="utf-8")
        source = Source(filename=str(path), text=text)
        findings.extend(lint_source(source, cfg))
    return findings


def should_fail(findings: list[Finding], fail_on: str) -> bool:
    if fail_on == "none":
        return False
    threshold = {
        "error": SEVERITY_RANK[Severity.ERROR],
        "warning": SEVERITY_RANK[Severity.WARNING],
        "info": SEVERITY_RANK[Severity.INFO],
    }.get(fail_on, SEVERITY_RANK[Severity.ERROR])
    return any(SEVERITY_RANK[f.severity] >= threshold for f in findings)
