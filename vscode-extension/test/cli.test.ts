import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { describe, it } from "node:test";

import { commandLine, runLint } from "../src/cli";
import { DEFAULT_CONFIG } from "../src/config";
import { CliError } from "../src/types";

interface FakeChild extends EventEmitter {
  stdout: EventEmitter & { setEncoding: () => void };
  stderr: EventEmitter & { setEncoding: () => void };
  stdin: EventEmitter & { end: (data?: string, enc?: string) => void };
  kill: (signal?: NodeJS.Signals | number) => void;
}

function makeChild(): FakeChild {
  const stdout = Object.assign(new EventEmitter(), { setEncoding() {} });
  const stderr = Object.assign(new EventEmitter(), { setEncoding() {} });
  const stdin = Object.assign(new EventEmitter(), {
    end(_data?: string, _enc?: string) {},
  });
  const child = new EventEmitter() as FakeChild;
  child.stdout = stdout;
  child.stderr = stderr;
  child.stdin = stdin;
  child.kill = () => {};
  return child;
}

describe("commandLine", () => {
  it("quotes arguments that contain spaces", () => {
    assert.equal(
      commandLine("/opt/my lint/sfdb-lint", ["--config", "/tmp/a b.toml"]),
      `"/opt/my lint/sfdb-lint" --config "/tmp/a b.toml"`,
    );
  });
});

describe("runLint", () => {
  it("parses JSON from a successful spawn", async () => {
    const child = makeChild();
    const captured: { command: string; args: string[]; stdin?: string } = {
      command: "",
      args: [],
    };
    const spawnImpl = ((command: string, args: string[]) => {
      captured.command = command;
      captured.args = args;
      child.stdin.end = (data?: string) => {
        captured.stdin = data;
      };
      queueMicrotask(() => {
        child.stdout.emit("data", '[{"code":"SFDB003","message":"IFF","severity":"info","line":1,"col":1}]\n');
        child.emit("close", 0);
      });
      return child;
    }) as unknown as typeof import("node:child_process").spawn;

    const result = await runLint({
      config: { ...DEFAULT_CONFIG, executablePath: "/bin/sfdb-lint" },
      stdin: "SELECT IFF(1,0,0)",
      stdinFilename: "x.sql",
      spawnImpl,
    });
    assert.equal(captured.command, "/bin/sfdb-lint");
    assert.ok(captured.args.includes("-"));
    assert.ok(captured.args.includes("--format"));
    assert.equal(captured.stdin, "SELECT IFF(1,0,0)");
    assert.equal(result.findings[0].code, "SFDB003");
  });

  it("classifies ENOENT as missing-binary", async () => {
    const child = makeChild();
    const spawnImpl = (() => {
      queueMicrotask(() => {
        const err = Object.assign(new Error("spawn sfdb-lint ENOENT"), { code: "ENOENT" });
        child.emit("error", err);
      });
      return child;
    }) as unknown as typeof import("node:child_process").spawn;

    await assert.rejects(
      () =>
        runLint({
          config: { ...DEFAULT_CONFIG, executablePath: "definitely-missing-sfdb-lint" },
          stdin: "SELECT 1",
          spawnImpl,
        }),
      (err: unknown) => err instanceof CliError && err.kind === "missing-binary",
    );
  });

  it("falls back to python -m sfdb_lint when sfdb-lint is missing", async () => {
    const commands: string[] = [];
    const spawnImpl = ((command: string) => {
      commands.push(command);
      const child = makeChild();
      queueMicrotask(() => {
        if (command === "sfdb-lint") {
          child.emit("error", Object.assign(new Error("ENOENT"), { code: "ENOENT" }));
        } else {
          child.stdout.emit("data", "[]\n");
          child.emit("close", 0);
        }
      });
      return child;
    }) as unknown as typeof import("node:child_process").spawn;

    const result = await runLint({
      config: DEFAULT_CONFIG,
      stdin: "SELECT 1",
      spawnImpl,
    });
    assert.deepEqual(commands, ["sfdb-lint", "python3"]);
    assert.deepEqual(result.findings, []);
    assert.equal(result.command, "python3");
    assert.ok(result.args.includes("-m"));
  });

  it("treats python ModuleNotFoundError as missing-binary and continues", async () => {
    const spawnImpl = ((command: string) => {
      const child = makeChild();
      queueMicrotask(() => {
        if (command === "sfdb-lint") {
          child.emit("error", Object.assign(new Error("ENOENT"), { code: "ENOENT" }));
        } else if (command === "python3") {
          child.stderr.emit("data", "No module named sfdb_lint\n");
          child.emit("close", 1);
        } else {
          child.stdout.emit("data", "[]\n");
          child.emit("close", 0);
        }
      });
      return child;
    }) as unknown as typeof import("node:child_process").spawn;

    const result = await runLint({
      config: DEFAULT_CONFIG,
      stdin: "SELECT 1",
      spawnImpl,
    });
    assert.equal(result.command, "python");
  });

  it("kills the child when the abort signal fires", async () => {
    const ac = new AbortController();
    let killed: NodeJS.Signals | number | string | undefined;
    const spawnImpl = (() => {
      const child = makeChild();
      child.kill = (signal?: NodeJS.Signals | number) => {
        killed = signal;
      };
      queueMicrotask(() => ac.abort());
      return child;
    }) as unknown as typeof import("node:child_process").spawn;

    await assert.rejects(
      () =>
        runLint({
          config: { ...DEFAULT_CONFIG, executablePath: "/bin/sfdb-lint" },
          stdin: "SELECT 1",
          spawnImpl,
          signal: ac.signal,
        }),
      (err: unknown) => err instanceof CliError && err.kind === "cancelled",
    );
    assert.equal(killed, "SIGTERM");
  });

  it("does not try python fallbacks after cancellation", async () => {
    const ac = new AbortController();
    const commands: string[] = [];
    const spawnImpl = ((command: string) => {
      commands.push(command);
      const child = makeChild();
      queueMicrotask(() => ac.abort());
      return child;
    }) as unknown as typeof import("node:child_process").spawn;

    await assert.rejects(
      () =>
        runLint({
          config: DEFAULT_CONFIG,
          stdin: "SELECT 1",
          spawnImpl,
          signal: ac.signal,
        }),
      (err: unknown) => err instanceof CliError && err.kind === "cancelled",
    );
    assert.deepEqual(commands, ["sfdb-lint"]);
  });

  it("swallows stdin EPIPE if the CLI exits before stdin is flushed", async () => {
    const spawnImpl = (() => {
      const child = makeChild();
      queueMicrotask(() => {
        child.stdin.emit("error", Object.assign(new Error("write EPIPE"), { code: "EPIPE" }));
        child.stdout.emit("data", "[]\n");
        child.emit("close", 0);
      });
      return child;
    }) as unknown as typeof import("node:child_process").spawn;

    const result = await runLint({
      config: { ...DEFAULT_CONFIG, executablePath: "/bin/sfdb-lint" },
      stdin: "SELECT 1",
      spawnImpl,
    });
    assert.deepEqual(result.findings, []);
  });
});
