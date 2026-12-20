from __future__ import annotations

import json
from importlib.metadata import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_installed_package_metadata() -> None:
    meta = metadata("sfdb-lint")
    assert meta["Name"] == "sfdb-lint"
    assert meta["Version"] == "0.1.1"
    license_val = meta.get("License-Expression") or meta.get("License") or ""
    assert "Apache" in license_val


def test_pre_commit_hook_definition() -> None:
    text = (ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    assert "id: sfdb-lint" in text
    assert "entry: sfdb-lint" in text
    assert "language: python" in text
    assert "types: [sql]" in text
    assert "pass_filenames: true" in text


def test_github_action_definition() -> None:
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    assert "name: sfdb-lint" in text or text.lstrip().startswith("name:")
    assert "using: composite" in text
    assert "sfdb-lint" in text
    assert "github.action_path" in text


def test_pyproject_has_pypi_launch_metadata() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "sfdb-lint"' in text
    assert 'version = "0.1.1"' in text
    assert 'sfdb-lint = "sfdb_lint.cli:main"' in text
    assert "Programming Language :: Python :: 3.10" in text
    assert "License :: OSI Approved :: Apache Software License" in text
    assert "Homepage" in text
    assert "https://github.com/Zu67/snowflake-databricks-lint" in text


def test_vscode_extension_manifest_is_marketplace_ready() -> None:
    pkg = json.loads((ROOT / "vscode-extension" / "package.json").read_text(encoding="utf-8"))
    assert pkg["name"] == "sfdb-lint"
    assert pkg["publisher"] == "zu67"
    assert pkg["license"] == "Apache-2.0"
    assert pkg["engines"]["vscode"].startswith("^1.")
    assert "Linters" in pkg["categories"]
    assert pkg["main"] == "./dist/extension.js"
    assert pkg["icon"] == "media/icon.png"
    assert (ROOT / "vscode-extension" / "media" / "icon.png").is_file()
    assert (ROOT / "vscode-extension" / "LICENSE").is_file()
    properties = pkg["contributes"]["configuration"]["properties"]
    for key in (
        "sfdbLint.executablePath",
        "sfdbLint.runOnSave",
        "sfdbLint.runOnType",
        "sfdbLint.extraArgs",
        "sfdbLint.severityOverrides",
    ):
        assert key in properties
    commands = {c["command"] for c in pkg["contributes"]["commands"]}
    assert "sfdbLint.lintWorkspace" in commands
    assert "sfdbLint.installInstructions" in commands
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "vscode-extension" in ci
    assert "vsce package --no-dependencies" in ci


def test_publish_workflow_is_trusted_publishing() -> None:
    text = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    assert "pypa/gh-action-pypi-publish@release/v1" in text
    assert "id-token: write" in text
    assert "secrets.PYPI_TOKEN" not in text
    assert "password:" not in text
    assert "name: pypi" in text
    assert "https://pypi.org/p/sfdb-lint" in text
    assert "tags:" in text
    assert '"v*"' in text
    assert "ruff check" in text
    assert "pytest" in text
    assert "python -m build" in text
    assert "twine check dist/*" in text
    assert "${GITHUB_REF_NAME#v}" in text
    assert "tomllib" in text
    assert "workflow_dispatch:" in text
    assert "startsWith(github.ref, 'refs/tags/v')" in text
