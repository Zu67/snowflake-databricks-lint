import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";

import { applyOffsetEdit, findingsToDiagnostics, spanToRange } from "../src/map";
import { parseFindings } from "../src/parse";

const fixtures = path.join(__dirname, "fixtures");
const DBT_SQL =
  "{{ config(materialized='table') }}\nSELECT HASH(id), IFF(status = 'a', 1, 0) FROM {{ ref('t') }};\n";

describe("dbt / Jinja models", () => {
  it("does not surface SFDB000 parse errors for ordinary Jinja", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "dbt.sql.json"), "utf8"));
    assert.equal(findings.some((f) => f.code === "SFDB000"), false);
    assert.deepEqual(
      findings.map((f) => f.code).sort(),
      ["SFDB003", "SFDB029"],
    );
  });

  it("keeps line numbers on the SQL line after the Jinja config header", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "dbt.sql.json"), "utf8"));
    const hash = findings.find((f) => f.code === "SFDB029")!;
    const iff = findings.find((f) => f.code === "SFDB003")!;
    assert.equal(hash.line, 2);
    assert.equal(iff.line, 2);
    assert.equal(DBT_SQL.slice(hash.start, hash.end), "HASH(id)");
    assert.equal(DBT_SQL.slice(iff.start, iff.end), "IFF(status = 'a', 1, 0)");
    const hashRange = spanToRange(hash, DBT_SQL);
    assert.equal(hashRange.start.line, 1);
    const diags = findingsToDiagnostics(findings, { severityOverrides: {} }, DBT_SQL);
    assert.ok(diags.every((d) => d.range.start.line === 1));
  });

  it("applies the IFF rewrite without touching Jinja", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "dbt.sql.json"), "utf8"));
    const iff = findings.find((f) => f.code === "SFDB003")!;
    assert.ok(iff.fix);
    const rewritten = applyOffsetEdit(DBT_SQL, iff.fix!);
    assert.equal(rewritten.includes("{{ config(materialized='table') }}"), true);
    assert.equal(rewritten.includes("{{ ref('t') }}"), true);
    assert.equal(rewritten.includes("IFF("), false);
    assert.equal(rewritten.includes("IF(status = 'a', 1, 0)"), true);
  });

  it("ignores a trailing Jinja expression that is not SQL", () => {
    const sql = "{% if is_incremental() %}\nSELECT HASH(id) FROM t\n{% endif %}\n";
    const findings = parseFindings(
      JSON.stringify([
        {
          code: "SFDB029",
          name: "hash",
          severity: "warning",
          message: "hash",
          filename: "inc.sql",
          line: 2,
          col: 8,
          end_line: 2,
          end_col: 15,
          start: sql.indexOf("HASH"),
          end: sql.indexOf("HASH") + 8,
          explanation: "",
          suggestion: null,
          fix: null,
        },
      ]),
    );
    const range = spanToRange(findings[0], sql);
    assert.equal(range.start.line, 1);
    assert.equal(sql.slice(findings[0].start, findings[0].end), "HASH(id)");
  });
});
