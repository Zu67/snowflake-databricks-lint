import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";

import {
  applyOffsetEdit,
  applySeverityOverride,
  codeActionsForFindings,
  findingToDiagnostic,
  findingsToDiagnostics,
  hoverMarkdown,
  offsetToPosition,
  spanToRange,
} from "../src/map";
import { parseFindings } from "../src/parse";
import { DiagnosticSeverity } from "../src/types";

const fixtures = path.join(__dirname, "fixtures");
const PLAIN_SQL = "SELECT IFF(a > 0, 1, 0), HASH(a) FROM t;\n";

describe("offsetToPosition", () => {
  it("maps offsets across newlines", () => {
    const text = "abc\ndef\n";
    assert.deepEqual(offsetToPosition(text, 0), { line: 0, character: 0 });
    assert.deepEqual(offsetToPosition(text, 3), { line: 0, character: 3 });
    assert.deepEqual(offsetToPosition(text, 4), { line: 1, character: 0 });
    assert.deepEqual(offsetToPosition(text, text.length), { line: 2, character: 0 });
  });
});

describe("spanToRange", () => {
  it("prefers character offsets from the CLI JSON", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "plain.sql.json"), "utf8"));
    const iff = findings[0];
    const range = spanToRange(iff, PLAIN_SQL);
    assert.equal(PLAIN_SQL.slice(iff.start, iff.end), "IFF(a > 0, 1, 0)");
    assert.deepEqual(range.start, { line: 0, character: 7 });
    assert.deepEqual(range.end, { line: 0, character: 23 });
  });

  it("falls back to line/col when sourceText is empty even if offsets exist", () => {
    const range = spanToRange(
      {
        code: "SFDB001",
        name: "flatten",
        severity: "error",
        message: "flatten",
        filename: "x.sql",
        line: 4,
        col: 2,
        end_line: 4,
        end_col: 8,
        start: 40,
        end: 48,
        explanation: "",
        suggestion: null,
        fix: null,
      },
      "",
    );
    assert.deepEqual(range.start, { line: 3, character: 1 });
    assert.deepEqual(range.end, { line: 3, character: 8 });
  });

  it("falls back to 1-based inclusive line/col", () => {
    const range = spanToRange(
      {
        code: "SFDB001",
        name: "flatten",
        severity: "error",
        message: "flatten",
        filename: "x.sql",
        line: 2,
        col: 3,
        end_line: 2,
        end_col: 9,
        start: 0,
        end: 0,
        explanation: "",
        suggestion: null,
        fix: null,
      },
      "",
    );
    assert.deepEqual(range.start, { line: 1, character: 2 });
    assert.deepEqual(range.end, { line: 1, character: 9 });
  });
});

describe("diagnostics mapping", () => {
  it("maps severity and attaches the finding", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "plain.sql.json"), "utf8"));
    const diags = findingsToDiagnostics(findings, { severityOverrides: {} }, PLAIN_SQL);
    assert.equal(diags.length, 2);
    assert.equal(diags[0].code, "SFDB003");
    assert.equal(diags[0].severity, DiagnosticSeverity.Information);
    assert.equal(diags[0].source, "sfdb-lint");
    assert.equal(diags[1].code, "SFDB029");
    assert.equal(diags[1].severity, DiagnosticSeverity.Warning);
    assert.match(diags[1].message, /HASH/);
  });

  it("applies severityOverrides including off", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "plain.sql.json"), "utf8"));
    const diags = findingsToDiagnostics(
      findings,
      { severityOverrides: { SFDB003: "off", SFDB029: "error" } },
      PLAIN_SQL,
    );
    assert.equal(diags.length, 1);
    assert.equal(diags[0].code, "SFDB029");
    assert.equal(diags[0].severity, DiagnosticSeverity.Error);
  });

  it("maps override aliases", () => {
    assert.equal(applySeverityOverride("warning", "hint"), DiagnosticSeverity.Hint);
    assert.equal(applySeverityOverride("error", "off"), "off");
  });
});

describe("quick-fix mapping", () => {
  it("emits an apply-fix action for IFF and not for HASH", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "plain.sql.json"), "utf8"));
    const whole = {
      start: { line: 0, character: 0 },
      end: { line: 0, character: PLAIN_SQL.length },
    };
    const actions = codeActionsForFindings(findings, whole, PLAIN_SQL);
    const fix = actions.find((a) => a.edit);
    assert.ok(fix);
    assert.match(fix.title, /SFDB003/);
    assert.equal(fix.kind, "quickfix");
    assert.equal(fix.edit?.replacement, "IF(a > 0, 1, 0)");
    const rewritten = applyOffsetEdit(PLAIN_SQL, fix.edit!);
    assert.equal(rewritten.includes("IFF("), false);
    assert.equal(rewritten.includes("IF(a > 0, 1, 0)"), true);
    assert.equal(rewritten.includes("HASH(a)"), true);
    const hashAction = actions.find((a) => a.code === "SFDB029");
    assert.ok(hashAction);
    assert.equal(hashAction.edit, undefined);
    assert.equal(hashAction.kind, "empty");
  });

  it("does not offer a fix outside the finding range", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "plain.sql.json"), "utf8"));
    const actions = codeActionsForFindings(
      findings,
      { start: { line: 3, character: 0 }, end: { line: 3, character: 1 } },
      PLAIN_SQL,
    );
    assert.equal(actions.length, 0);
  });
});

describe("hover", () => {
  it("includes rule id, severity, and suggestion", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "plain.sql.json"), "utf8"));
    const md = hoverMarkdown(findings[0]);
    assert.match(md, /SFDB003/);
    assert.match(md, /iff/);
    assert.match(md, /info/);
    assert.match(md, /Suggested rewrite/);
    assert.match(md, /auto-fix/);
  });
});

describe("findingToDiagnostic", () => {
  it("returns null when the rule is overridden off", () => {
    const findings = parseFindings(readFileSync(path.join(fixtures, "plain.sql.json"), "utf8"));
    const result = findingToDiagnostic(findings[0], { severityOverrides: { SFDB003: "off" } }, PLAIN_SQL);
    assert.equal(result, null);
  });
});
