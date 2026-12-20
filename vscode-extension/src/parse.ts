import { CliError, type Finding } from "./types";

const SEVERITIES = new Set(["error", "warning", "info"]);

function asInt(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function asString(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function normalizeFinding(raw: unknown, index: number): Finding {
  if (!raw || typeof raw !== "object") {
    throw new CliError("invalid-json", `Finding at index ${index} is not an object`);
  }
  const row = raw as Record<string, unknown>;
  const code = asString(row.code);
  if (!code) {
    throw new CliError("invalid-json", `Finding at index ${index} is missing code`);
  }
  const severityRaw = asString(row.severity, "warning").toLowerCase();
  const severity = SEVERITIES.has(severityRaw)
    ? (severityRaw as Finding["severity"])
    : "warning";
  const fixRaw = row.fix;
  let fix: Finding["fix"] = null;
  if (fixRaw && typeof fixRaw === "object") {
    const f = fixRaw as Record<string, unknown>;
    const start = asInt(f.start, -1);
    const end = asInt(f.end, -1);
    const replacement = asString(f.replacement);
    if (start >= 0 && end >= start) {
      fix = {
        start,
        end,
        replacement,
        line: typeof f.line === "number" ? f.line : undefined,
        col: typeof f.col === "number" ? f.col : undefined,
        end_line: typeof f.end_line === "number" ? f.end_line : undefined,
        end_col: typeof f.end_col === "number" ? f.end_col : undefined,
      };
    }
  }
  const line = Math.max(1, asInt(row.line, 1));
  const col = Math.max(1, asInt(row.col, 1));
  return {
    code,
    name: typeof row.name === "string" ? row.name : null,
    severity,
    message: asString(row.message, code),
    filename: asString(row.filename),
    line,
    col,
    end_line: Math.max(line, asInt(row.end_line, line)),
    end_col: Math.max(1, asInt(row.end_col, col)),
    start: Math.max(0, asInt(row.start, 0)),
    end: Math.max(0, asInt(row.end, 0)),
    explanation: asString(row.explanation),
    suggestion: typeof row.suggestion === "string" ? row.suggestion : null,
    fix,
  };
}

/** Parse `sfdb-lint --format json` stdout (a JSON array of findings). */
export function parseFindings(stdout: string): Finding[] {
  const trimmed = stdout.trim();
  if (!trimmed) {
    return [];
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch (err) {
    throw new CliError(
      "invalid-json",
      "sfdb-lint produced output that is not valid JSON",
      err instanceof Error ? err.message : String(err),
    );
  }
  if (!Array.isArray(parsed)) {
    throw new CliError(
      "invalid-json",
      "sfdb-lint JSON output must be an array of findings (do not pass --summary)",
    );
  }
  return parsed.map(normalizeFinding);
}

export function isMissingBinaryError(err: unknown): boolean {
  if (err instanceof CliError) {
    return err.kind === "missing-binary";
  }
  if (err && typeof err === "object" && "code" in err) {
    return (err as { code?: string }).code === "ENOENT";
  }
  return false;
}
