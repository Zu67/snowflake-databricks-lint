import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildLintArgs,
  DEFAULT_CONFIG,
  isSqlFile,
  normalizeConfig,
  normalizeSeverityOverrides,
  resolveBinary,
} from "../src/config";

describe("normalizeConfig", () => {
  it("applies defaults", () => {
    const cfg = normalizeConfig({});
    assert.equal(cfg.enable, true);
    assert.equal(cfg.runOnSave, true);
    assert.equal(cfg.runOnType, true);
    assert.equal(cfg.debounceMs, 400);
    assert.equal(cfg.dialect, "auto");
    assert.deepEqual(cfg.extraArgs, []);
  });

  it("clamps debounce and timeout", () => {
    const cfg = normalizeConfig({ debounceMs: -10, timeoutMs: 999999 });
    assert.equal(cfg.debounceMs, 0);
    assert.equal(cfg.timeoutMs, 120_000);
  });

  it("drops invalid extraArgs entries", () => {
    const cfg = normalizeConfig({ extraArgs: ["--ignore", "SFDB017", "", 1 as unknown as string] });
    assert.deepEqual(cfg.extraArgs, ["--ignore", "SFDB017"]);
  });
});

describe("normalizeSeverityOverrides", () => {
  it("uppercases codes and keeps valid levels", () => {
    const out = normalizeSeverityOverrides({ sfdb003: "OFF", SFDB007: "warning", no: "loud" });
    assert.deepEqual(out, { SFDB003: "off", SFDB007: "warning" });
  });
});

describe("resolveBinary", () => {
  it("prefers executablePath", () => {
    const resolved = resolveBinary({
      ...DEFAULT_CONFIG,
      executablePath: "/opt/bin/sfdb-lint",
      interpreterPath: "/usr/bin/python3",
    });
    assert.deepEqual(resolved, { command: "/opt/bin/sfdb-lint", prefixArgs: [] });
  });

  it("uses interpreterPath as python -m sfdb_lint", () => {
    const resolved = resolveBinary({
      ...DEFAULT_CONFIG,
      interpreterPath: "/venv/bin/python",
    });
    assert.deepEqual(resolved, {
      command: "/venv/bin/python",
      prefixArgs: ["-m", "sfdb_lint"],
    });
  });

  it("defaults to sfdb-lint on PATH", () => {
    assert.deepEqual(resolveBinary(DEFAULT_CONFIG), {
      command: "sfdb-lint",
      prefixArgs: [],
    });
  });
});

describe("isSqlFile", () => {
  it("matches sql language ids and .sql paths used by dbt", () => {
    assert.equal(isSqlFile("sql", "models/fct_orders.sql"), true);
    assert.equal(isSqlFile("jinja-sql", "models/fct_orders.sql"), true);
    assert.equal(isSqlFile("snowflake-sql", "/tmp/a.sql"), true);
    assert.equal(isSqlFile("plaintext", "models/stg_customers.sql"), true);
    assert.equal(isSqlFile("python", "models/helpers.py"), false);
    assert.equal(isSqlFile("json", "manifest.json"), false);
  });
});

describe("buildLintArgs", () => {
  it("lints stdin with json + exit-zero", () => {
    const args = buildLintArgs({
      prefixArgs: [],
      extraArgs: [],
      useStdin: true,
      stdinFilename: "/tmp/model.sql",
    });
    assert.deepEqual(args, [
      "-",
      "--stdin-filename",
      "/tmp/model.sql",
      "--format",
      "json",
      "--exit-zero",
    ]);
  });

  it("passes --dbt, --config, extraArgs, and workspace paths", () => {
    const args = buildLintArgs({
      prefixArgs: ["-m", "sfdb_lint"],
      extraArgs: ["--ignore", "SFDB017"],
      configPath: "/repo/pyproject.toml",
      dialect: "dbt",
      paths: ["."],
    });
    assert.deepEqual(args, [
      "-m",
      "sfdb_lint",
      ".",
      "--format",
      "json",
      "--exit-zero",
      "--config",
      "/repo/pyproject.toml",
      "--dbt",
      "--ignore",
      "SFDB017",
    ]);
  });
});
