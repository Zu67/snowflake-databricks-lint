import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  ErrorNoticeState,
  LintCoordinator,
  skipDiskPublish,
} from "../src/guard";
import type { Finding } from "../src/types";

function finding(code = "SFDB003"): Finding {
  return {
    code,
    name: "iff",
    severity: "info",
    message: "IFF",
    filename: "a.sql",
    line: 1,
    col: 1,
    end_line: 1,
    end_col: 3,
    start: 0,
    end: 3,
    explanation: "",
    suggestion: null,
    fix: { start: 0, end: 3, replacement: "IF" },
  };
}

describe("LintCoordinator generation / staleness", () => {
  it("increments generation on each begin and on close", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/a.sql";
    assert.equal(c.currentGeneration(uri), 0);
    const g1 = c.begin(uri);
    const g2 = c.begin(uri);
    assert.equal(g1, 1);
    assert.equal(g2, 2);
    c.close(uri);
    assert.equal(c.currentGeneration(uri), 3);
  });

  it("rejects publish when a newer lint was scheduled", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/a.sql";
    const g1 = c.begin(uri);
    const g2 = c.begin(uri);
    assert.equal(
      c.canPublish(uri, {
        generation: g1,
        capturedVersion: 1,
        currentVersion: 1,
        isOpen: true,
        requireOpen: true,
      }),
      false,
    );
    assert.equal(
      c.canPublish(uri, {
        generation: g2,
        capturedVersion: 2,
        currentVersion: 2,
        isOpen: true,
        requireOpen: true,
      }),
      true,
    );
  });

  it("rejects publish when doc.version changed during the CLI run", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/a.sql";
    const gen = c.begin(uri);
    assert.equal(
      c.canPublish(uri, {
        generation: gen,
        capturedVersion: 4,
        currentVersion: 5,
        isOpen: true,
        requireOpen: true,
      }),
      false,
    );
  });

  it("rejects buffer publish after the document is closed", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/a.sql";
    const gen = c.begin(uri);
    c.store(uri, [finding()], 1);
    c.close(uri);
    assert.equal(
      c.canPublish(uri, {
        generation: gen,
        capturedVersion: 1,
        currentVersion: 1,
        isOpen: false,
        requireOpen: true,
      }),
      false,
    );
    assert.equal(c.findingsForActions(uri, 1), undefined);
  });

  it("allows disk publish for files that are not open", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/closed.sql";
    const gen = c.begin(uri);
    assert.equal(
      c.canPublish(uri, {
        generation: gen,
        isOpen: false,
        requireOpen: false,
      }),
      true,
    );
  });

  it("aborts the superseded in-flight run", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/a.sql";
    const g1 = c.begin(uri);
    let aborted = false;
    c.attachAbort(uri, g1, () => {
      aborted = true;
    });
    c.begin(uri);
    assert.equal(aborted, true);
  });

  it("immediately aborts if attachAbort sees a stale generation", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/a.sql";
    const g1 = c.begin(uri);
    c.begin(uri);
    let aborted = false;
    c.attachAbort(uri, g1, () => {
      aborted = true;
    });
    assert.equal(aborted, true);
  });

  it("withholds quick-fix findings when doc.version does not match", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/a.sql";
    const gen = c.begin(uri);
    assert.ok(
      c.canPublish(uri, {
        generation: gen,
        capturedVersion: 3,
        currentVersion: 3,
        isOpen: true,
        requireOpen: true,
      }),
    );
    c.store(uri, [finding()], 3);
    assert.equal(c.findingsForActions(uri, 3)?.[0].code, "SFDB003");
    assert.equal(c.findingsForActions(uri, 4), undefined);
  });

  it("withholds quick-fix findings stored without a buffer version", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/a.sql";
    c.begin(uri);
    c.store(uri, [finding()], undefined);
    assert.equal(c.findingsForActions(uri, 1), undefined);
  });

  it("abortAll kills every in-flight run", () => {
    const c = new LintCoordinator();
    const aborted: string[] = [];
    const a = c.begin("file:///a.sql");
    const b = c.begin("file:///b.sql");
    c.attachAbort("file:///a.sql", a, () => aborted.push("a"));
    c.attachAbort("file:///b.sql", b, () => aborted.push("b"));
    c.abortAll();
    assert.deepEqual(aborted.sort(), ["a", "b"]);
  });

  it("disable clears stored findings after aborting", () => {
    const c = new LintCoordinator();
    const uri = "file:///tmp/a.sql";
    const gen = c.begin(uri);
    let aborted = false;
    c.attachAbort(uri, gen, () => {
      aborted = true;
    });
    c.store(uri, [finding()], 1);
    c.disable();
    assert.equal(aborted, true);
    assert.equal(c.findingsForActions(uri, 1), undefined);
    assert.deepEqual(c.knownUris(), []);
  });
});

describe("skipDiskPublish", () => {
  it("skips on-disk results for open editor buffers", () => {
    const open = new Set(["/repo/models/fct.sql"]);
    assert.equal(skipDiskPublish("/repo/models/fct.sql", open), true);
    assert.equal(skipDiskPublish("/repo/models/other.sql", open), false);
  });

  it("normalizes redundant path segments", () => {
    assert.equal(
      skipDiskPublish("/repo/models/../models/fct.sql", ["/repo/models/fct.sql"]),
      true,
    );
  });
});

describe("ErrorNoticeState", () => {
  it("pops up once per error kind and never for cancelled", () => {
    const notices = new ErrorNoticeState();
    assert.equal(notices.shouldPopup("timeout"), true);
    assert.equal(notices.shouldPopup("timeout"), false);
    assert.equal(notices.shouldPopup("invalid-json"), true);
    assert.equal(notices.shouldPopup("cancelled"), false);
    notices.reset();
    assert.equal(notices.shouldPopup("timeout"), true);
  });
});
