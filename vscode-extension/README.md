# sfdb-lint for VS Code and Cursor

Real-time **Snowflake → Databricks** SQL diagnostics in the editor. The extension shells out to the same [`sfdb-lint`](https://pypi.org/project/sfdb-lint/) CLI used in CI, so squiggles, hover text, and quick-fixes match `sfdb-lint --format json`.

Works in **VS Code** (Marketplace) and **Cursor** / other Open VSX editors.

## Install

1. Install the CLI (Python 3.10+):

   ```bash
   pip install sfdb-lint
   sfdb-lint --version
   ```

2. Install this extension from the VS Code Marketplace, [Open VSX](https://open-vsx.org/), or a `.vsix`:

   ```bash
   # from this repo
   cd vscode-extension
   npm install
   npm run package
   code --install-extension sfdb-lint-0.1.0.vsix
   # Cursor:
   cursor --install-extension sfdb-lint-0.1.0.vsix
   ```

If `sfdb-lint` is not on `PATH`, the extension shows a notification with **Install instructions** and **Configure Path** (`sfdbLint.executablePath`).

## What you get

- Inline diagnostics on `.sql` files (including dbt Jinja models) on open, save, and optionally as you type
- Hover: rule ID, severity, explanation, and suggested rewrite
- Quick Fix for rules that ship a safe deterministic `TextEdit` (`IFF` → `IF`, `EQUAL_NULL` → `<=>`, …)
- Command **sfdb-lint: Run on Workspace**
- Output channel **sfdb-lint** for the exact CLI invocation

dbt Jinja (`{{ ref() }}`, `{{ config() }}`, `{% if %}`) is masked by the CLI, so line numbers stay honest and you should not see `SFDB000` parse errors on ordinary models.

## Settings

| Setting | Default | Purpose |
| --- | --- | --- |
| `sfdbLint.enable` | `true` | Master switch |
| `sfdbLint.executablePath` | `""` (use `sfdb-lint` on PATH) | Full path to the CLI |
| `sfdbLint.interpreterPath` | `""` | Run `python -m sfdb_lint` instead |
| `sfdbLint.configPath` | `""` | `--config` pyproject.toml |
| `sfdbLint.extraArgs` | `[]` | Extra CLI flags (`--ignore`, `--select`, …) |
| `sfdbLint.runOnSave` | `true` | Lint on save |
| `sfdbLint.runOnType` | `true` | Debounced lint on edit |
| `sfdbLint.runOnOpen` | `true` | Lint when a SQL file opens |
| `sfdbLint.debounceMs` | `400` | `runOnType` delay |
| `sfdbLint.dialect` | `auto` | `auto` / `snowflake` / `dbt` (`--dbt`) |
| `sfdbLint.severityOverrides` | `{}` | Per-rule `error` / `warning` / `info` / `hint` / `off` |

Example:

```json
{
  "sfdbLint.extraArgs": ["--ignore", "SFDB017"],
  "sfdbLint.severityOverrides": {
    "SFDB003": "off",
    "SFDB007": "warning"
  },
  "sfdbLint.dialect": "dbt"
}
```

## Develop

```bash
cd vscode-extension
npm install
npm test
npm run compile
npm run build
npx vsce package --no-dependencies
```

Linting logic lives in the Python package, not here. Keep editor mapping tests in `test/` in sync with `sfdb-lint --format json`.

## License

Apache License 2.0. Same as [sfdb-lint](https://github.com/Zu67/snowflake-databricks-lint).
