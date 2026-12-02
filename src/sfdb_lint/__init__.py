"""Lint Snowflake SQL for Databricks SQL / Spark SQL migration issues."""

from __future__ import annotations

from sfdb_lint.api import lint_path, lint_paths, lint_sql
from sfdb_lint.models import Finding, Severity, Span, TextEdit

__version__ = "0.1.0"
__all__ = [
    "Finding",
    "Severity",
    "Span",
    "TextEdit",
    "__version__",
    "lint_path",
    "lint_paths",
    "lint_sql",
]
