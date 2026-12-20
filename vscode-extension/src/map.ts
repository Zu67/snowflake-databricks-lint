import {
  DiagnosticSeverity,
  type CodeActionLike,
  type DiagnosticLike,
  type ExtensionConfig,
  type Finding,
  type PositionLike,
  type RangeLike,
  type SeverityOverride,
} from "./types";

/** Convert a 0-based offset in `text` to a VS Code-style position (`\n` line breaks). */
export function offsetToPosition(text: string, offset: number): PositionLike {
  const clamped = Math.max(0, Math.min(offset, text.length));
  let line = 0;
  let lineStart = 0;
  for (let i = 0; i < clamped; i++) {
    if (text[i] === "\n") {
      line++;
      lineStart = i + 1;
    }
  }
  return { line, character: clamped - lineStart };
}

/**
 * Map a CLI span onto a VS Code range.
 *
 * Prefer half-open UTF-8/character offsets when the buffer is known (matches
 * `sfdb-lint` `start`/`end`). Fall back to 1-based inclusive line/col.
 */
export function spanToRange(finding: Finding, sourceText?: string): RangeLike {
  const hasOffsets = finding.end > finding.start || finding.start > 0;
  if (sourceText != null && hasOffsets) {
    return {
      start: offsetToPosition(sourceText, finding.start),
      end: offsetToPosition(sourceText, finding.end),
    };
  }
  return {
    start: {
      line: Math.max(0, finding.line - 1),
      character: Math.max(0, finding.col - 1),
    },
    end: {
      line: Math.max(0, finding.end_line - 1),
      character: Math.max(0, finding.end_col),
    },
  };
}

export function applySeverityOverride(
  severity: Finding["severity"],
  override: SeverityOverride | undefined,
): DiagnosticLike["severity"] | "off" {
  const key = (override ?? severity).toLowerCase();
  switch (key) {
    case "error":
      return DiagnosticSeverity.Error;
    case "warning":
      return DiagnosticSeverity.Warning;
    case "info":
    case "information":
      return DiagnosticSeverity.Information;
    case "hint":
      return DiagnosticSeverity.Hint;
    case "off":
    case "none":
      return "off";
    default:
      return DiagnosticSeverity.Warning;
  }
}

export function findingToDiagnostic(
  finding: Finding,
  config: Pick<ExtensionConfig, "severityOverrides">,
  sourceText?: string,
): DiagnosticLike | null {
  const override = config.severityOverrides[finding.code] ??
    config.severityOverrides[finding.code.toUpperCase()];
  const severity = applySeverityOverride(finding.severity, override);
  if (severity === "off") {
    return null;
  }
  return {
    range: spanToRange(finding, sourceText),
    message: finding.message,
    severity,
    source: "sfdb-lint",
    code: finding.code,
    finding,
  };
}

export function findingsToDiagnostics(
  findings: Finding[],
  config: Pick<ExtensionConfig, "severityOverrides">,
  sourceText?: string,
): DiagnosticLike[] {
  const out: DiagnosticLike[] = [];
  for (const finding of findings) {
    const diagnostic = findingToDiagnostic(finding, config, sourceText);
    if (diagnostic) {
      out.push(diagnostic);
    }
  }
  return out;
}

export function rangesOverlap(a: RangeLike, b: RangeLike): boolean {
  const aStart = a.start.line * 1e9 + a.start.character;
  const aEnd = a.end.line * 1e9 + a.end.character;
  const bStart = b.start.line * 1e9 + b.start.character;
  const bEnd = b.end.line * 1e9 + b.end.character;
  return aStart <= bEnd && bStart <= aEnd;
}

export function codeActionsForFindings(
  findings: Finding[],
  range: RangeLike,
  sourceText?: string,
): CodeActionLike[] {
  const actions: CodeActionLike[] = [];
  for (const finding of findings) {
    const findingRange = spanToRange(finding, sourceText);
    if (!rangesOverlap(findingRange, range)) {
      continue;
    }
    if (finding.fix) {
      const label = finding.name
        ? `sfdb-lint: apply ${finding.code} (${finding.name})`
        : `sfdb-lint: apply ${finding.code}`;
      actions.push({
        title: label,
        kind: "quickfix",
        code: finding.code,
        edit: {
          start: finding.fix.start,
          end: finding.fix.end,
          replacement: finding.fix.replacement,
        },
        isPreferred: true,
      });
    } else if (finding.suggestion) {
      actions.push({
        title: `sfdb-lint: ${finding.code} suggestion`,
        kind: "empty",
        code: finding.code,
      });
    }
  }
  return actions;
}

export function applyOffsetEdit(
  text: string,
  edit: { start: number; end: number; replacement: string },
): string {
  const start = Math.max(0, Math.min(edit.start, text.length));
  const end = Math.max(start, Math.min(edit.end, text.length));
  return text.slice(0, start) + edit.replacement + text.slice(end);
}

export function hoverMarkdown(finding: Finding): string {
  const name = finding.name ? ` (\`${finding.name}\`)` : "";
  const lines = [
    `**${finding.code}**${name} — ${finding.severity}`,
    "",
    finding.message,
  ];
  if (finding.explanation) {
    lines.push("", finding.explanation);
  }
  if (finding.suggestion) {
    lines.push("", `**Suggested rewrite:** ${finding.suggestion}`);
  }
  if (finding.fix) {
    lines.push("", "A safe auto-fix is available via Quick Fix.");
  }
  return lines.join("\n");
}

export function groupFindingsByFilename(findings: Finding[]): Map<string, Finding[]> {
  const map = new Map<string, Finding[]>();
  for (const finding of findings) {
    const key = finding.filename || "";
    const list = map.get(key);
    if (list) {
      list.push(finding);
    } else {
      map.set(key, [finding]);
    }
  }
  return map;
}
