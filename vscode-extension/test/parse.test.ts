import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";

import { parseFindings } from "../src/parse";
import { CliError } from "../src/types";

const fixtures = path.join(__dirname, "fixtures");

describe("parseFindings", () => {
  it("maps CLI JSON into findings with spans and fixes", () => {
    const stdout = readFileSync(path.join(fixtures, "plain.sql.json"), "utf8");
    const findings = parseFindings(stdout);
    assert.equal(findings.length, 2);
    const iff = findings[0];
    assert.equal(iff.code, "SFDB003");
    assert.equal(iff.name, "iff");
    assert.equal(iff.severity, "info");
    assert.equal(iff.line, 1);
    assert.equal(iff.col, 8);
    assert.equal(iff.end_col, 23);
    assert.equal(iff.start, 7);
    assert.equal(iff.end, 23);
    assert.ok(iff.fix);
    assert.equal(iff.fix?.replacement, "IF(a > 0, 1, 0)");
    assert.equal(findings[1].code, "SFDB029");
    assert.equal(findings[1].fix, null);
  });

  it("returns an empty list for blank stdout", () => {
    assert.deepEqual(parseFindings(""), []);
    assert.deepEqual(parseFindings("   \n"), []);
  });

  it("throws on non-array JSON (e.g. --summary)", () => {
    assert.throws(
      () => parseFindings('{"files_scanned": 1}'),
      (err: unknown) => err instanceof CliError && err.kind === "invalid-json",
    );
  });

  it("throws on malformed JSON", () => {
    assert.throws(
      () => parseFindings("not json"),
      (err: unknown) => err instanceof CliError && err.kind === "invalid-json",
    );
  });

  it("fills defaults when optional fields are missing", () => {
    const findings = parseFindings(
      JSON.stringify([{ code: "SFDB001", message: "flatten", severity: "error" }]),
    );
    assert.equal(findings[0].line, 1);
    assert.equal(findings[0].col, 1);
    assert.equal(findings[0].name, null);
    assert.equal(findings[0].fix, null);
  });
});
