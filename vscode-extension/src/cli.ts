import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";

import { buildLintArgs, PYTHON_FALLBACKS, resolveBinary, type LintArgRequest } from "./config";
import { parseFindings } from "./parse";
import { CliError, type ExtensionConfig, type LintRunResult } from "./types";

export interface RunLintOptions {
  config: ExtensionConfig;
  cwd?: string;
  stdin?: string;
  stdinFilename?: string;
  paths?: string[];
  env?: NodeJS.ProcessEnv;
  spawnImpl?: typeof spawn;
}

function spawnOnce(
  command: string,
  args: string[],
  options: {
    cwd?: string;
    stdin?: string;
    timeoutMs: number;
    env?: NodeJS.ProcessEnv;
    spawnImpl: typeof spawn;
  },
): Promise<{ stdout: string; stderr: string; code: number | null }> {
  return new Promise((resolve, reject) => {
    let child: ChildProcessWithoutNullStreams;
    try {
      child = options.spawnImpl(command, args, {
        cwd: options.cwd,
        env: options.env ?? process.env,
        windowsHide: true,
        stdio: ["pipe", "pipe", "pipe"],
      }) as ChildProcessWithoutNullStreams;
    } catch (err) {
      const code = err && typeof err === "object" && "code" in err
        ? String((err as { code?: string }).code)
        : "";
      if (code === "ENOENT") {
        reject(
          new CliError(
            "missing-binary",
            `Could not find '${command}'. Install sfdb-lint (pip install sfdb-lint) or set sfdbLint.executablePath.`,
          ),
        );
        return;
      }
      reject(err);
      return;
    }

    let stdout = "";
    let stderr = "";
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) {
        return;
      }
      settled = true;
      child.kill("SIGTERM");
      reject(
        new CliError(
          "timeout",
          `sfdb-lint timed out after ${options.timeoutMs}ms`,
        ),
      );
    }, options.timeoutMs);

    child.stdout.setEncoding("utf8");
    child.stderr.setEncoding("utf8");
    child.stdout.on("data", (chunk: string) => {
      stdout += chunk;
    });
    child.stderr.on("data", (chunk: string) => {
      stderr += chunk;
    });
    child.on("error", (err: NodeJS.ErrnoException) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      if (err.code === "ENOENT") {
        reject(
          new CliError(
            "missing-binary",
            `Could not find '${command}'. Install sfdb-lint (pip install sfdb-lint) or set sfdbLint.executablePath.`,
          ),
        );
        return;
      }
      reject(
        new CliError("failed", err.message || `Failed to start ${command}`),
      );
    });
    child.on("close", (code) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      resolve({ stdout, stderr, code });
    });

    if (options.stdin != null) {
      child.stdin.end(options.stdin, "utf8");
    } else {
      child.stdin.end();
    }
  });
}

export function commandLine(command: string, args: string[]): string {
  const quoted = [command, ...args].map((part) =>
    /[\s"]/.test(part) ? `"${part.replace(/"/g, '\\"')}"` : part,
  );
  return quoted.join(" ");
}

export async function runLint(options: RunLintOptions): Promise<LintRunResult> {
  const { config } = options;
  const spawnImpl = options.spawnImpl ?? spawn;
  const resolved = resolveBinary(config);
  const req: LintArgRequest = {
    prefixArgs: resolved.prefixArgs,
    extraArgs: config.extraArgs,
    configPath: config.configPath.trim() || undefined,
    dialect: config.dialect,
    stdinFilename: options.stdinFilename,
    paths: options.paths,
    useStdin: options.stdin != null,
  };

  const attempts: Array<{ command: string; prefixArgs: string[] }> = [resolved];
  const userPinnedBinary = Boolean(config.executablePath.trim() || config.interpreterPath.trim());
  if (!userPinnedBinary && resolved.command === "sfdb-lint") {
    for (const py of PYTHON_FALLBACKS) {
      attempts.push({ command: py, prefixArgs: ["-m", "sfdb_lint"] });
    }
  }

  let lastMissing: CliError | undefined;
  for (const attempt of attempts) {
    const args = buildLintArgs({ ...req, prefixArgs: attempt.prefixArgs });
    try {
      const result = await spawnOnce(attempt.command, args, {
        cwd: options.cwd,
        stdin: options.stdin,
        timeoutMs: config.timeoutMs,
        env: options.env,
        spawnImpl,
      });
      if (!result.stdout.trim() && result.code && result.code !== 0) {
        const errText = (result.stderr || `exit ${result.code}`).trim();
        if (/no module named|not found|command not found/i.test(errText)) {
          lastMissing = new CliError(
            "missing-binary",
            `Could not run '${commandLine(attempt.command, args)}'. ${errText}`,
            errText,
          );
          continue;
        }
        throw new CliError(
          "failed",
          `sfdb-lint exited with code ${result.code}`,
          errText,
        );
      }
      const findings = parseFindings(result.stdout);
      return {
        findings,
        stdout: result.stdout,
        stderr: result.stderr,
        command: attempt.command,
        args,
      };
    } catch (err) {
      if (err instanceof CliError && err.kind === "missing-binary") {
        lastMissing = err;
        continue;
      }
      throw err;
    }
  }
  throw (
    lastMissing ??
    new CliError(
      "missing-binary",
      "Could not find sfdb-lint. Install it with pip or set sfdbLint.executablePath.",
    )
  );
}
