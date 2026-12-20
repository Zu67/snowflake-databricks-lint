import { SQL_LANGUAGE_IDS, type ExtensionConfig, type SeverityOverride } from "./types";

const OVERRIDE_VALUES = new Set<SeverityOverride>([
  "error",
  "warning",
  "info",
  "hint",
  "off",
]);

export const DEFAULT_CONFIG: ExtensionConfig = {
  enable: true,
  executablePath: "",
  interpreterPath: "",
  configPath: "",
  extraArgs: [],
  runOnSave: true,
  runOnType: true,
  runOnOpen: true,
  debounceMs: 400,
  timeoutMs: 30_000,
  dialect: "auto",
  severityOverrides: {},
};

function asBoolean(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

function asNumber(value: unknown, fallback: number, min: number, max: number): number {
  const n = typeof value === "number" && Number.isFinite(value) ? value : fallback;
  return Math.min(max, Math.max(min, n));
}

function asString(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

export function normalizeSeverityOverrides(
  raw: unknown,
): Record<string, SeverityOverride> {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return {};
  }
  const out: Record<string, SeverityOverride> = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    const code = key.trim().toUpperCase();
    const mapped = String(value).trim().toLowerCase() as SeverityOverride;
    if (!code || !OVERRIDE_VALUES.has(mapped)) {
      continue;
    }
    out[code] = mapped;
  }
  return out;
}

export function normalizeConfig(raw: Partial<ExtensionConfig> | Record<string, unknown>): ExtensionConfig {
  const extra = Array.isArray(raw.extraArgs)
    ? raw.extraArgs.filter((item): item is string => typeof item === "string" && item.length > 0)
    : DEFAULT_CONFIG.extraArgs;
  const dialectRaw = asString(raw.dialect, DEFAULT_CONFIG.dialect);
  const dialect =
    dialectRaw === "dbt" || dialectRaw === "snowflake" || dialectRaw === "auto"
      ? dialectRaw
      : DEFAULT_CONFIG.dialect;
  return {
    enable: asBoolean(raw.enable, DEFAULT_CONFIG.enable),
    executablePath: asString(raw.executablePath),
    interpreterPath: asString(raw.interpreterPath),
    configPath: asString(raw.configPath),
    extraArgs: extra,
    runOnSave: asBoolean(raw.runOnSave, DEFAULT_CONFIG.runOnSave),
    runOnType: asBoolean(raw.runOnType, DEFAULT_CONFIG.runOnType),
    runOnOpen: asBoolean(raw.runOnOpen, DEFAULT_CONFIG.runOnOpen),
    debounceMs: asNumber(raw.debounceMs, DEFAULT_CONFIG.debounceMs, 0, 10_000),
    timeoutMs: asNumber(raw.timeoutMs, DEFAULT_CONFIG.timeoutMs, 1_000, 120_000),
    dialect,
    severityOverrides: normalizeSeverityOverrides(raw.severityOverrides),
  };
}

export interface ResolvedBinary {
  command: string;
  prefixArgs: string[];
}

export function resolveBinary(config: ExtensionConfig): ResolvedBinary {
  const exe = config.executablePath.trim();
  if (exe) {
    return { command: exe, prefixArgs: [] };
  }
  const interpreter = config.interpreterPath.trim();
  if (interpreter) {
    return { command: interpreter, prefixArgs: ["-m", "sfdb_lint"] };
  }
  return { command: "sfdb-lint", prefixArgs: [] };
}

export interface LintArgRequest {
  prefixArgs: string[];
  extraArgs: string[];
  configPath?: string;
  dialect?: ExtensionConfig["dialect"];
  stdinFilename?: string;
  paths?: string[];
  useStdin?: boolean;
}

/** Build argv after the executable. Always requests JSON + exit 0. */
export function buildLintArgs(req: LintArgRequest): string[] {
  const args = [...req.prefixArgs];
  if (req.useStdin) {
    args.push("-");
    args.push("--stdin-filename", req.stdinFilename || "<stdin>");
  } else if (req.paths && req.paths.length > 0) {
    args.push(...req.paths);
  }
  args.push("--format", "json", "--exit-zero");
  if (req.configPath) {
    args.push("--config", req.configPath);
  }
  if (req.dialect === "dbt") {
    args.push("--dbt");
  }
  args.push(...req.extraArgs);
  return args;
}

export const PYTHON_FALLBACKS = ["python3", "python"];

export function isSqlFile(languageId: string, fsPath: string): boolean {
  if (SQL_LANGUAGE_IDS.has(languageId)) {
    return true;
  }
  return fsPath.toLowerCase().endsWith(".sql");
}
