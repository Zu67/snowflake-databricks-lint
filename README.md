# sfdb-lint

[![CI](https://github.com/Zu67/snowflake-databricks-lint/actions/workflows/ci.yml/badge.svg)](https://github.com/Zu67/snowflake-databricks-lint/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/sfdb-lint.svg)](https://pypi.org/project/sfdb-lint/)
[![Python versions](https://img.shields.io/pypi/pyversions/sfdb-lint.svg)](https://pypi.org/project/sfdb-lint/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](https://github.com/Zu67/snowflake-databricks-lint/blob/main/LICENSE)

A SQL linter for teams moving **Snowflake** workloads — including **dbt** models — to **Databricks SQL**.

It parses Snowflake SQL with [sqlglot](https://github.com/tobymao/sqlglot), then flags constructs that will not run on Databricks, or that will run and **quietly return different results**. dbt Jinja (`{{ ref() }}`, `{{ config() }}`, `{% if %}`, macros) is masked automatically, so ordinary models lint in CI instead of failing with a parse error.

This is a review aid, not a warehouse migrator. It will not move data, rewrite whole ETL graphs, or invent Lakeflow pipelines from Snowflake tasks.

## Silent Semantic Diffs Caught

Syntax translation is the easy part of a Snowflake → Databricks move. The expensive failures are queries that **run and return the wrong answer**:

| Snowflake SQL | Databricks silently returns | Rule |
| --- | --- | --- |
| `DATEDIFF(month, '2021-01-31', '2021-02-01')` → **1** (calendar parts) | 3-arg `datediff` elapsed months → **0** | [`SFDB005`](#rules) |
| `ORDER BY ts` ASC (Snowflake `NULLS LAST`) | Spark ASC is `NULLS FIRST` — `QUALIFY … = 1` “latest row” flips | [`SFDB018`](#rules) |
| `HASH(customer_id, email)` 64-bit stable | Spark `hash()` is 32-bit Murmur3 — every SCD2 key changes | [`SFDB029`](#rules) |
| `payload:user.id::string` on VARCHAR JSON | `:` is VARIANT-only — runtime error, or NULLs | [`SFDB002`](#rules) |
| `FLATTEN` / `LATERAL FLATTEN` | No `SEQ`/`KEY`/`PATH`/`INDEX`/`THIS` schema — will not run | [`SFDB001`](#rules) |
| `TIMESTAMP_TZ` (per-row offset) | sqlglot emits `TIMESTAMP` and **drops the offset** | [`SFDB006`](#rules) |

`sfdb-lint examples/dbt --dbt --summary` on a real incremental dbt project (Jinja `config` / `ref` / `source` / `{% for %}` / `{% if is_incremental() %}` included):

![sfdb-lint --dbt --summary on examples/dbt](https://raw.githubusercontent.com/Zu67/snowflake-databricks-lint/main/docs/demo.svg)

Regenerate the visual with `python scripts/render_demo.py`.

## Install

```bash
pip install sfdb-lint
# or, no install:
uvx sfdb-lint --help
```

Requires Python 3.10+. sqlglot 26+ is pulled in as a dependency.

## VS Code / Cursor

The editor extension lives in [`vscode-extension/`](https://github.com/Zu67/snowflake-databricks-lint/tree/main/vscode-extension) and is Open VSX compatible (Cursor, VSCodium). It does not reimplement rules: it runs `sfdb-lint --format json` (stdin for the buffer, paths for **Run on Workspace**) and maps findings to squiggles, hover, and Quick Fix.

```bash
pip install sfdb-lint
# then install the extension from the Marketplace, Open VSX, or a .vsix from CI
```

If the CLI is missing, the extension notifies you and offers **Install instructions** or **Configure Path** (`sfdbLint.executablePath`). Settings also cover `runOnSave`, `runOnType`, `extraArgs`, `severityOverrides`, and dbt (`sfdbLint.dialect`).

Packaging from a checkout:

```bash
cd vscode-extension
npm install && npm test && npm run package
code --install-extension sfdb-lint-0.1.0.vsix
```

## 60-second example (no warehouse)

After `pip install sfdb-lint`:

```bash
echo "SELECT DATEDIFF(month, '2021-01-31', '2021-02-01'), HASH(id) FROM t" | sfdb-lint -
```

From a checkout of this repo, lint the bundled Snowflake SQL and dbt models:

```bash
pip install -e .
sfdb-lint examples examples/dbt --summary
```

That last command is the migration-backlog view: findings grouped by rule and by file, zero warehouse required. `examples/dbt/` is ordinary Jinja (`config`, `ref`, `source`, incremental `{% if %}`, loops, macros) mixed with the traps above — none of it should emit `SFDB000`.

## Quickstart

```bash
sfdb-lint path/to/sql/          # directory, recursive *.sql
sfdb-lint models/               # dbt models; Jinja is handled automatically
sfdb-lint models --summary      # triage hundreds of models
sfdb-lint models --dbt          # same, explicit --dialect dbt
echo "SELECT IFF(a,1,0)" | sfdb-lint - --stdin-filename snippet.sql
```

Python, including notebooks:

```python
from sfdb_lint import lint_sql

sql = """
{{ config(materialized='table') }}
SELECT IFF(status = 'active', 1, 0) AS is_active,
       DATEDIFF(month, start_date, CURRENT_DATE()) AS tenure
FROM {{ ref('subscriptions') }}
QUALIFY ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY start_date DESC) = 1;
"""

for finding in lint_sql(sql, filename="subscriptions.sql"):
    print(f"{finding.line}:{finding.col} {finding.code} {finding.severity}: {finding.message}")
    if finding.suggestion:
        print("  ", finding.suggestion)
```

`lint_path("models/")` does the same over a directory. Line numbers in findings point at the original file, including through Jinja.

JSON (`--format json`) is a list of finding objects (code, severity, span, explanation, optional fix). SARIF (`--format sarif`) is SARIF 2.1.0 for GitHub code scanning. `--summary --format json` is a backlog object (`by_rule`, `by_file`).

Exit codes: `0` if there are no findings at or above `--fail-on` (default `error`), `1` otherwise. `--exit-zero` is available for report-only jobs.

## How it compares

Fair, not marketing. Use the tool that matches the job.

| | **sfdb-lint** | **sqlglot** | **Databricks Lakebridge** |
| --- | --- | --- | --- |
| Job | CI linter for Snowflake → Databricks traps | Parser / transpiler library | Migration toolkit (analyze, transpile, recon) |
| Silent semantic diffs (`HASH`, `DATEDIFF`, `NULLS`, `:` on VARCHAR, …) | First-class rules with explanations | Transpile can emit SQL that runs with **different results** (`HASH` left in place, `TIMESTAMP_TZ` → `TIMESTAMP`, `FLATTEN` → `EXPLODE(input => ...)`) | Conversion-oriented; optional warehouse validation of transpiled SQL |
| Ordinary dbt Jinja models | Masked automatically (`--dbt` / `--dialect dbt` if you want it explicit) | No templating | dbt repointing is a conversion step, not a CI lint |
| `--fix` | Only mechanical, reviewable rewrites | Whole-file `transpile(..., write="databricks")` | Full conversion pipeline |
| GitHub Action / SARIF / pre-commit | Yes | Library only | Not a drop-in CI linter |
| Warehouse required | No | No | Optional for validation; typical install is workspace-oriented |

sqlglot is a dependency, not a competitor: `sfdb-lint` parses with it, then refuses to pretend its Snowflake → Databricks transpile is a safe `--fix`. Lakebridge is the right tool to **convert** a warehouse. `sfdb-lint` is the right tool to **keep converted (and still-templated dbt) SQL honest in CI**.

## Example output

```
examples/scd2_customers.sql:4:8: SFDB009 error: CREATE SEQUENCE / .NEXTVAL / .CURRVAL have no Databricks equivalent
   4 | CREATE SEQUENCE customer_sk_seq START = 1 INCREMENT = 1;
     |        ^^^^^^^^
  help: Replace sequence-backed keys with BIGINT GENERATED BY DEFAULT AS IDENTITY on a Delta table

examples/scd2_customers.sql:21:12: SFDB029 warning: Snowflake HASH() is a 64-bit stable function; Spark hash() is a 32-bit Murmur3 and will not match
  21 |         HASH(customer_id, email, status) AS row_hash
     |         ^^^^
  help: Do not replace HASH() expecting equal values. For new fingerprints use xxhash64 ...
```

`--summary` collapses that into a backlog:

```
Migration backlog
=================
Files scanned: 412
Files with findings: 87
Findings: 214 (12 error, 180 warning, 22 info)

By rule
-------
SFDB005    64  warning   datediff  (40 files)
SFDB018    41  warning   null-ordering  (28 files)
SFDB029    28  warning   hash  (19 files)
...

By file
-------
models/marts/fct_orders.sql  8 (2 error, 6 warning)  SFDB001, SFDB005x3, ...
```

## Rules

Codes are stable. Severity:

- **error** — Databricks SQL will reject the statement, or there is no honest 1:1 builtin.
- **warning** — the statement is likely to run and return different results, drop type information, or depend on a Snowflake session parameter.
- **info** — valid on current Databricks SQL, not portable to open-source Spark SQL, or worth a human look.

`--select SFDB005,SFDB018` and `--ignore SFDB017,SFDB007` subset the catalog. `sfdb-lint --explain SFDB005` prints the long-form note.

<!-- begin-rule-table -->

| Code | Name | Severity | What it catches |
| --- | --- | --- | --- |
| `SFDB000` | `parse-error` | error | Snowflake SQL could not be fully parsed; later rules may have missed issues in this statement |
| `SFDB001` | `flatten` | error | FLATTEN / LATERAL FLATTEN is Snowflake-only; Databricks has no SEQ/KEY/PATH/INDEX/THIS schema |
| `SFDB002` | `variant-colon` | warning | Snowflake `:` path extraction and GET/GET_PATH implicitly parse JSON strings; Databricks `:` is VARIANT-only |
| `SFDB003` | `iff` | info | IFF is accepted in Databricks SQL as a synonym of IF; open-source Spark SQL does not implement IFF |
| `SFDB004` | `dateadd` | warning | DATEADD/TIMEADD/TIMESTAMPADD units or return types differ on Databricks |
| `SFDB005` | `datediff` | warning | Snowflake DATEDIFF subtracts calendar parts (and WEEK honors WEEK_START); Databricks 3-arg datediff counts elapsed units |
| `SFDB006` | `timestamp-tz` | warning | TIMESTAMP_TZ / TIMESTAMP_LTZ and TO_TIMESTAMP_TZ|LTZ do not port 1:1; Databricks has TIMESTAMP (session TZ) and TIMESTAMP_NTZ |
| `SFDB007` | `qualify` | info | QUALIFY is supported in Databricks SQL (DBR 12.0+) but not in open-source Spark SQL |
| `SFDB008` | `merge` | warning | MERGE runs on Databricks only against Delta and errors when multiple source rows match one target row for UPDATE |
| `SFDB009` | `sequences` | error | CREATE SEQUENCE / .NEXTVAL / .CURRVAL have no Databricks equivalent |
| `SFDB010` | `autoincrement` | warning | AUTOINCREMENT is Snowflake syntax; Databricks uses GENERATED [ALWAYS|BY DEFAULT] AS IDENTITY on Delta |
| `SFDB011` | `transient-table` | warning | TRANSIENT tables are a Snowflake durability class; Databricks/Delta has no TRANSIENT keyword |
| `SFDB012` | `cluster-by` | warning | Snowflake CLUSTER BY is automatic reclustering; Databricks CLUSTER BY is liquid clustering (or Hive-style clustering on non-Delta) |
| `SFDB013` | `copy-stage` | error | COPY INTO from `@stage` / CREATE STAGE / LIST @ / PUT / GET are Snowflake stage objects; Databricks COPY INTO reads cloud URIs |
| `SFDB014` | `streams` | error | Snowflake STREAMS and METADATA$ACTION are CDC objects; Databricks uses Delta CDF / DLT |
| `SFDB015` | `tasks` | error | CREATE TASK / EXECUTE TASK is Snowflake orchestration; Databricks uses Jobs / Lakeflow |
| `SFDB016` | `time-travel` | error | Snowflake AT (TIMESTAMP|OFFSET|STATEMENT) / BEFORE (STATEMENT) is not Databricks TIMESTAMP AS OF / VERSION AS OF |
| `SFDB017` | `identifier-case` | info | Quoted identifiers: Snowflake stores unquoted names UPPER and quoted names verbatim; Spark lowercases unquoted names and uses backticks |
| `SFDB018` | `null-ordering` | warning | ORDER BY without NULLS FIRST/LAST: Snowflake defaults NULLS LAST for ASC; Spark defaults NULLS FIRST |
| `SFDB019` | `division` | warning | Snowflake `/` on NUMBER is exact decimal; Spark `/` is DOUBLE. DIV0 / DIV0NULL have no builtin equivalent |
| `SFDB020` | `select-top` | error | SELECT TOP n is Snowflake/T-SQL syntax; Databricks uses LIMIT |
| `SFDB021` | `object-array-construct` | warning | OBJECT_CONSTRUCT / ARRAY_CONSTRUCT are Snowflake builders; Databricks uses named_struct / array / map |
| `SFDB022` | `split-to-table` | error | SPLIT_TO_TABLE is a Snowflake table function; use EXPLODE(SPLIT(...)) on Databricks |
| `SFDB023` | `generator` | error | GENERATOR() / SEQ4 / SEQ8 / UNIFORM are Snowflake row generators |
| `SFDB024` | `star-exclude` | warning | SELECT * EXCLUDE / RENAME / REPLACE is Snowflake syntax; Databricks uses * EXCEPT |
| `SFDB025` | `convert-timezone` | warning | CONVERT_TIMEZONE 2-arg form treats TIMESTAMP_NTZ as UTC in Snowflake; Databricks 2-arg uses the session timezone as the source |
| `SFDB026` | `clone` | warning | CREATE ... CLONE is Snowflake zero-copy clone; Databricks needs SHALLOW CLONE or DEEP CLONE |
| `SFDB027` | `result-scan` | error | RESULT_SCAN / LAST_QUERY_ID are Snowflake session result objects |
| `SFDB028` | `connect-by` | error | START WITH ... CONNECT BY is Snowflake/Oracle hierarchy syntax; use a recursive CTE |
| `SFDB029` | `hash` | warning | Snowflake HASH() is a 64-bit stable function; Spark hash() is a 32-bit Murmur3 and will not match |
| `SFDB030` | `equal-null` | error | EQUAL_NULL is Snowflake-only; Databricks uses `<=>` or `IS NOT DISTINCT FROM` |
| `SFDB031` | `like-any` | info | LIKE ANY / ILIKE ANY / LIKE ALL are supported in Databricks SQL; they are not portable to open-source Spark SQL |
| `SFDB032` | `dynamic-table` | error | CREATE DYNAMIC TABLE ... TARGET_LAG is Snowflake; Databricks uses materialized views / Lakeflow |
| `SFDB033` | `javascript-udf` | error | JavaScript UDFs / Snowflake Scripting stored procedures will not run on Databricks |

<!-- end-rule-table -->

Regenerate the table from the registry (CI checks it stays in sync):

```bash
python -c "from pathlib import Path; from sfdb_lint.docs import sync_readme_table; p=Path('README.md'); p.write_text(sync_readme_table(p.read_text()))"
```

### What we deliberately do not flag (by default)

Databricks SQL has grown a lot of Snowflake surface area. On a current DBSQL warehouse these are accepted, so they are **info** rather than errors, or not flagged at all:

| Construct | Status on Databricks SQL |
| --- | --- |
| `IFF` | Synonym of `IF` (info: not in OSS Spark) |
| `ILIKE ANY` / `LIKE ANY` | Supported (info: not in OSS Spark) |
| `QUALIFY` | DBR 12.0+ / DBSQL (info: not in OSS Spark) |
| 3-arg `DATEADD(unit, n, expr)` | DBR 10.4+ — flagged only for `WEEK` / `NANOSECOND` |
| 3-arg `DATEDIFF(unit, start, end)` | Parsed, **always warned**: calendar-part vs elapsed units |
| `:` on **VARIANT** | Supported since VARIANT GA; warned because Snowflake also applies `:` to JSON strings |
| `LISTAGG` | Supported on current DBSQL; not a rule |
| `MINUS` | Alias of `EXCEPT`; not a rule |

If the same files must also run on OSS Spark, promote the info rules:

```bash
sfdb-lint models --select SFDB003,SFDB007,SFDB031 --fail-on info
```

## Auto-fix

`sfdb-lint --fix path/` rewrites files in place for findings that carry a `TextEdit`. Only mechanical, reviewable substitutions are applied:

| Rule | Rewrite |
| --- | --- |
| SFDB003 | `IFF(...)` → `IF(...)` |
| SFDB010 | `AUTOINCREMENT` → `GENERATED BY DEFAULT AS IDENTITY` |
| SFDB011 | drop the `TRANSIENT` keyword |
| SFDB017 | `"MixedCase"` → `` `MixedCase` `` |
| SFDB018 | inject `NULLS LAST` / `NULLS FIRST` (Snowflake defaults) |
| SFDB019 | `DIV0(a,b)` → `if(b = 0, 0, a / b)`; `DIV0NULL` → `try_divide` |
| SFDB021 | `ARRAY_CONSTRUCT(...)` → `array(...)` |
| SFDB026 | `CLONE` → `DEEP CLONE` |
| SFDB030 | `EQUAL_NULL(a, b)` → `(a <=> b)` |

`--fix` is **not** `sqlglot.transpile(..., write="databricks")` on the whole file. That path silently maps `TIMESTAMP_TZ` → `TIMESTAMP`, `FLATTEN` → `EXPLODE(input => ...)`, and `HASH` → `HASH`. Those are reported, not applied. Jinja in the file is left intact.

## Configuration

`pyproject.toml`:

```toml
[tool.sfdb-lint]
select = ["ALL"]
ignore = ["SFDB017"]      # identifier-case, if you already lowercase everything
fail-on = "error"         # error | warning | info | none
dialect = "dbt"           # optional; default snowflake with automatic Jinja masking
jinja = "auto"            # auto | on | off
```

CLI flags override the file: `--select`, `--ignore`, `--fail-on`, `--dbt` / `--dialect dbt`, `--no-jinja`, `--config path/to/pyproject.toml`.

Walking a directory skips `target/` and `dbt_packages/` (dbt compile/deps output). Pass an explicit file to lint something in those trees.

## CI

Reusable GitHub Action (this repository **is** the action):

```yaml
- uses: actions/checkout@v4
- uses: Zu67/snowflake-databricks-lint@v0.1.0
  with:
    path: models
    extra-args: --summary
```

SARIF for GitHub code scanning:

```yaml
- uses: Zu67/snowflake-databricks-lint@v0.1.0
  with:
    path: models
    format: sarif
    extra-args: -o sfdb-lint.sarif
- uses: github/codeql-action/upload-sarif@v3
  with:
    sarif_file: sfdb-lint.sarif
```

A full copy lives in [`examples/github-action.yml`](https://github.com/Zu67/snowflake-databricks-lint/blob/main/examples/github-action.yml). This repo's workflow runs ruff + pytest + a CLI smoke on `examples/` and `examples/dbt/`, and builds the VS Code `.vsix` on pull requests.

### pre-commit

This repository ships [`.pre-commit-hooks.yaml`](https://github.com/Zu67/snowflake-databricks-lint/blob/main/.pre-commit-hooks.yaml). In a warehouse repo:

```yaml
repos:
  - repo: https://github.com/Zu67/snowflake-databricks-lint
    rev: v0.1.0
    hooks:
      - id: sfdb-lint
```

## Project layout

```
src/sfdb_lint/          # library + CLI
  jinja.py              # length-preserving dbt/Jinja masker
  rules/                # one class per SFDB code, registered in rules/__init__.py
  formatters/           # text (ruff-like), JSON, SARIF, --summary
vscode-extension/       # VS Code / Cursor (Open VSX) extension
examples/               # realistic Snowflake SQL used as a smoke target
examples/dbt/           # ordinary dbt models (Jinja + real traps)
docs/demo.svg           # generated `sfdb-lint --dbt --summary` terminal visual
tests/fixtures/         # one .sql file per rule
action.yml              # reusable GitHub Action
```

## Accuracy notes (read before you trust a clean report)

- Parsing is Snowflake-dialect sqlglot. dbt Jinja is masked in place (same length, same newlines) so line numbers stay honest; both branches of a statement-level `{% if %}/{% else %}` are linted. `--no-jinja` disables that. Snowflake Scripting (`BEGIN … END`, `LET`, `LOOP`) will still produce `SFDB000` or be only partially analyzed. Token-based rules still run on the text.
- `GET(array, i)` is 0-based in Snowflake and `element_at` is 1-based in Spark. SFDB002 warns; it cannot see types.
- `SPLIT` on Databricks is a Java regex. `SPLIT_TO_TABLE` delimiters are literals. SFDB022 mentions this; it cannot rewrite `|` safely.
- Identity columns on Databricks are Delta/UC-only and may gap. SFDB010 is a warning for `IDENTITY`, an error for `AUTOINCREMENT`.
- Liquid clustering (`CLUSTER BY` on Delta) is the closest port of Snowflake clustering keys and is **not** automatic reclustering and **not** `ZORDER`.

When a finding's rewrite is unsafe, the explanation says so. Please file an issue if you have a counter-example from production SQL — false positives and missed silent diffs are both bugs.

## Contributing

1. Python 3.10+, then `pip install -e ".[dev]"`.
2. Add a rule class, register it in `src/sfdb_lint/rules/__init__.py` (keep codes stable; do not reuse retired numbers).
3. Add `tests/fixtures/SFDB0xx_short_name.sql` plus assertions in `tests/test_rules.py`.
4. Run `ruff check src tests && ruff format src tests && pytest`.
5. Refresh the README table with the snippet in the Rules section.
6. Prefer a precise warning over a noisy one. A rule that fires on every `SELECT` will be ignored.

Rule design bar: quote the Snowflake behavior, quote the Databricks behavior, say whether sqlglot's transpile is trustworthy, and only attach a `TextEdit` when applying it cannot change decimal scale, hash values, timestamps, or row counts.

## License

Apache License 2.0. See [LICENSE](https://github.com/Zu67/snowflake-databricks-lint/blob/main/LICENSE).
