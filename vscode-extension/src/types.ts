/** CLI JSON finding. Extra keys from newer sfdb-lint versions are ignored. */
export type CliSeverity = "error" | "warning" | "info";

export type DiagnosticSeverityNum = 0 | 1 | 2 | 3;

export const DiagnosticSeverity = {
  Error: 0 as DiagnosticSeverityNum,
  Warning: 1 as DiagnosticSeverityNum,
  Information: 2 as DiagnosticSeverityNum,
  Hint: 3 as DiagnosticSeverityNum,
} as const;

export interface PositionLike {
  line: number;
  character: number;
}

export interface RangeLike {
  start: PositionLike;
  end: PositionLike;
}

export interface TextFix {
  start: number;
  end: number;
  replacement: string;
  line?: number;
  col?: number;
  end_line?: number;
  end_col?: number;
}

export interface Finding {
  code: string;
  name: string | null;
  severity: CliSeverity;
  message: string;
  filename: string;
  line: number;
  col: number;
  end_line: number;
  end_col: number;
  start: number;
  end: number;
  explanation: string;
  suggestion: string | null;
  fix: TextFix | null;
}

export type SeverityOverride = "error" | "warning" | "info" | "hint" | "off";

export interface ExtensionConfig {
  enable: boolean;
  executablePath: string;
  interpreterPath: string;
  configPath: string;
  extraArgs: string[];
  runOnSave: boolean;
  runOnType: boolean;
  runOnOpen: boolean;
  debounceMs: number;
  timeoutMs: number;
  dialect: "auto" | "snowflake" | "dbt";
  severityOverrides: Record<string, SeverityOverride>;
}

export interface DiagnosticLike {
  range: RangeLike;
  message: string;
  severity: DiagnosticSeverityNum;
  source: "sfdb-lint";
  code: string;
  finding: Finding;
}

export interface CodeActionLike {
  title: string;
  kind: "quickfix" | "empty";
  code: string;
  edit?: { start: number; end: number; replacement: string };
  isPreferred?: boolean;
}

export type CliErrorKind =
  | "missing-binary"
  | "timeout"
  | "invalid-json"
  | "failed"
  | "cancelled";

export class CliError extends Error {
  readonly kind: CliErrorKind;
  readonly details?: string;

  constructor(kind: CliErrorKind, message: string, details?: string) {
    super(message);
    this.name = "CliError";
    this.kind = kind;
    this.details = details;
  }
}

export function isCancelled(err: unknown): boolean {
  return err instanceof CliError && err.kind === "cancelled";
}

export interface LintRunResult {
  findings: Finding[];
  stdout: string;
  stderr: string;
  command: string;
  args: string[];
}

export const RULES_DOCS_URL =
  "https://github.com/Zu67/snowflake-databricks-lint#rules";

export const INSTALL_DOCS_URL = "https://pypi.org/project/sfdb-lint/";

export const SOURCE_ID = "sfdb-lint";

export const SQL_LANGUAGE_IDS = new Set([
  "sql",
  "jinja-sql",
  "snowflake-sql",
  "sql-bigquery",
  "postgres",
  "mysql",
]);
