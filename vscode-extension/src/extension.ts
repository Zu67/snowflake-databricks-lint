import * as path from "node:path";
import * as vscode from "vscode";

import { commandLine, runLint } from "./cli";
import { isSqlFile, normalizeConfig } from "./config";
import {
  ErrorNoticeState,
  LintCoordinator,
  skipDiskPublish,
} from "./guard";
import {
  codeActionsForFindings,
  findingsToDiagnostics,
  groupFindingsByFilename,
  hoverMarkdown,
  rangesOverlap,
  spanToRange,
} from "./map";
import { CliError, INSTALL_DOCS_URL, isCancelled, RULES_DOCS_URL, SOURCE_ID } from "./types";
import type { DiagnosticLike, ExtensionConfig, Finding, RangeLike } from "./types";

const collection = vscode.languages.createDiagnosticCollection(SOURCE_ID);
const coordinator = new LintCoordinator();
const notices = new ErrorNoticeState();
const pending = new Map<string, ReturnType<typeof setTimeout>>();

let output: vscode.OutputChannel | undefined;
let statusBar: vscode.StatusBarItem | undefined;
let missingNotified = false;

function log(message: string): void {
  if (!output) {
    output = vscode.window.createOutputChannel("sfdb-lint");
  }
  output.appendLine(message);
}

function getConfig(): ExtensionConfig {
  const cfg = vscode.workspace.getConfiguration("sfdbLint");
  return normalizeConfig({
    enable: cfg.get("enable"),
    executablePath: cfg.get("executablePath"),
    interpreterPath: cfg.get("interpreterPath"),
    configPath: cfg.get("configPath"),
    extraArgs: cfg.get("extraArgs"),
    runOnSave: cfg.get("runOnSave"),
    runOnType: cfg.get("runOnType"),
    runOnOpen: cfg.get("runOnOpen"),
    debounceMs: cfg.get("debounceMs"),
    timeoutMs: cfg.get("timeoutMs"),
    dialect: cfg.get("dialect"),
    severityOverrides: cfg.get("severityOverrides"),
  });
}

export function isSqlDocument(doc: vscode.TextDocument): boolean {
  if (doc.uri.scheme !== "file" && doc.uri.scheme !== "untitled") {
    return false;
  }
  return isSqlFile(doc.languageId, doc.uri.fsPath || doc.fileName);
}

function toVscodeRange(range: RangeLike): vscode.Range {
  return new vscode.Range(
    new vscode.Position(range.start.line, range.start.character),
    new vscode.Position(range.end.line, range.end.character),
  );
}

function toVscodeDiagnostic(item: DiagnosticLike): vscode.Diagnostic {
  const diagnostic = new vscode.Diagnostic(
    toVscodeRange(item.range),
    item.message,
    item.severity as vscode.DiagnosticSeverity,
  );
  diagnostic.source = SOURCE_ID;
  diagnostic.code = {
    value: item.code,
    target: vscode.Uri.parse(RULES_DOCS_URL),
  };
  if (item.finding.suggestion) {
    diagnostic.relatedInformation = [
      new vscode.DiagnosticRelatedInformation(
        new vscode.Location(
          vscode.Uri.parse(RULES_DOCS_URL),
          new vscode.Position(0, 0),
        ),
        item.finding.suggestion,
      ),
    ];
  }
  return diagnostic;
}

function workspaceFolderFor(uri: vscode.Uri): string | undefined {
  return vscode.workspace.getWorkspaceFolder(uri)?.uri.fsPath ??
    vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
}

function isDocumentOpen(uri: vscode.Uri): boolean {
  const key = uri.toString();
  return vscode.workspace.textDocuments.some((doc) => doc.uri.toString() === key);
}

function updateStatusBar(): void {
  if (!statusBar) {
    return;
  }
  let errors = 0;
  let warnings = 0;
  for (const diags of collection) {
    for (const d of diags[1]) {
      if (d.severity === vscode.DiagnosticSeverity.Error) {
        errors++;
      } else if (d.severity === vscode.DiagnosticSeverity.Warning) {
        warnings++;
      }
    }
  }
  if (errors + warnings === 0) {
    statusBar.text = "$(check) sfdb-lint";
    statusBar.tooltip = "No sfdb-lint errors or warnings";
  } else {
    statusBar.text = `$(warning) sfdb-lint ${errors}E ${warnings}W`;
    statusBar.tooltip = `${errors} error(s), ${warnings} warning(s)`;
  }
  statusBar.show();
}

function publish(
  uri: vscode.Uri,
  findings: Finding[],
  sourceText: string,
  config: ExtensionConfig,
  docVersion: number | undefined,
): void {
  coordinator.store(uri.toString(), findings, docVersion);
  const mapped = findingsToDiagnostics(findings, config, sourceText);
  collection.set(uri, mapped.map(toVscodeDiagnostic));
  updateStatusBar();
}

function clearDoc(uri: vscode.Uri): void {
  coordinator.drop(uri.toString());
  collection.delete(uri);
  updateStatusBar();
}

function clearPending(uriKey?: string): void {
  if (uriKey) {
    const timer = pending.get(uriKey);
    if (timer) {
      clearTimeout(timer);
      pending.delete(uriKey);
    }
    return;
  }
  for (const timer of pending.values()) {
    clearTimeout(timer);
  }
  pending.clear();
}

function disableExtension(): void {
  clearPending();
  coordinator.disable();
  collection.clear();
  updateStatusBar();
}

async function notifyMissingBinary(): Promise<void> {
  if (missingNotified) {
    return;
  }
  missingNotified = true;
  const choice = await vscode.window.showErrorMessage(
    "sfdb-lint was not found. Install the CLI or point the extension at it.",
    "Install instructions",
    "Configure Path",
  );
  if (choice === "Install instructions") {
    await vscode.commands.executeCommand("sfdbLint.installInstructions");
  } else if (choice === "Configure Path") {
    await vscode.commands.executeCommand(
      "workbench.action.openSettings",
      "sfdbLint.executablePath",
    );
  }
}

async function handleCliError(err: unknown): Promise<void> {
  if (isCancelled(err)) {
    return;
  }
  if (err instanceof CliError && err.kind === "missing-binary") {
    log(err.message);
    if (err.details) {
      log(err.details);
    }
    await notifyMissingBinary();
    return;
  }
  const kind = err instanceof CliError ? err.kind : "failed";
  const message = err instanceof Error ? err.message : String(err);
  log(`error: ${message}`);
  if (err instanceof CliError && err.details) {
    log(err.details);
  }
  if (notices.shouldPopup(kind)) {
    void vscode.window.showErrorMessage(`sfdb-lint: ${message}`);
  }
}

export async function lintDocument(
  doc: vscode.TextDocument,
  reason: string,
  generation?: number,
): Promise<void> {
  const config = getConfig();
  if (!config.enable || !isSqlDocument(doc)) {
    return;
  }
  const uri = doc.uri;
  const key = uri.toString();
  const gen = generation ?? coordinator.begin(key);
  if (coordinator.currentGeneration(key) !== gen) {
    return;
  }
  const capturedVersion = doc.version;
  const text = doc.getText();
  const cwd = workspaceFolderFor(uri) ?? path.dirname(uri.fsPath);
  const abort = new AbortController();
  coordinator.attachAbort(key, gen, () => abort.abort());
  log(`[${reason}] ${uri.fsPath || uri.toString()} v${capturedVersion} gen${gen}`);
  const gate = () =>
    coordinator.canPublish(key, {
      generation: gen,
      capturedVersion,
      currentVersion: doc.version,
      isOpen: isDocumentOpen(uri),
      requireOpen: true,
    });
  try {
    const result = await runLint({
      config,
      cwd,
      stdin: text,
      stdinFilename: uri.scheme === "file" ? uri.fsPath : doc.fileName,
      signal: abort.signal,
    });
    if (!gate()) {
      log(`  skipped stale result gen${gen} v${capturedVersion}->${doc.version}`);
      return;
    }
    log(`  ${commandLine(result.command, result.args)}`);
    if (result.stderr.trim()) {
      log(result.stderr.trimEnd());
    }
    log(`  ${result.findings.length} finding(s)`);
    publish(uri, result.findings, text, config, capturedVersion);
  } catch (err) {
    if (isCancelled(err) || !gate()) {
      return;
    }
    clearDoc(uri);
    await handleCliError(err);
  }
}

function scheduleLint(doc: vscode.TextDocument, reason: string): void {
  const config = getConfig();
  if (!config.enable || !isSqlDocument(doc)) {
    return;
  }
  const key = doc.uri.toString();
  const gen = coordinator.begin(key);
  clearPending(key);
  const wait = reason === "change" ? config.debounceMs : 0;
  pending.set(
    key,
    setTimeout(() => {
      pending.delete(key);
      void lintDocument(doc, reason, gen);
    }, wait),
  );
}

function openSqlDocuments(): vscode.TextDocument[] {
  return vscode.workspace.textDocuments.filter(isSqlDocument);
}

function openSqlFilePaths(): Set<string> {
  const paths = new Set<string>();
  for (const doc of openSqlDocuments()) {
    if (doc.uri.scheme === "file") {
      paths.add(path.normalize(doc.uri.fsPath));
    }
  }
  return paths;
}

async function lintWorkspace(): Promise<void> {
  const config = getConfig();
  if (!config.enable) {
    void vscode.window.showInformationMessage("sfdb-lint is disabled in settings.");
    return;
  }
  const folders = vscode.workspace.workspaceFolders;
  if (!folders || folders.length === 0) {
    void vscode.window.showWarningMessage("sfdb-lint: no workspace folder is open.");
    return;
  }
  await vscode.window.withProgress(
    {
      location: vscode.ProgressLocation.Notification,
      title: "Running sfdb-lint on workspace",
      cancellable: false,
    },
    async () => {
      try {
        const openDocs = openSqlDocuments();
        const openPaths = openSqlFilePaths();
        const openKeys = new Set(openDocs.map((doc) => doc.uri.toString()));

        for (const folder of folders) {
          const folderKey = folder.uri.toString().replace(/\/+$/, "");
          const result = await runLint({
            config,
            cwd: folder.uri.fsPath,
            paths: ["."],
          });
          log(`[workspace] ${folder.uri.fsPath}`);
          log(`  ${commandLine(result.command, result.args)}`);
          if (result.stderr.trim()) {
            log(result.stderr.trimEnd());
          }
          const grouped = groupFindingsByFilename(result.findings);
          const reported = new Set<string>();
          for (const [filename, findings] of grouped) {
            const abs = path.isAbsolute(filename)
              ? filename
              : path.join(folder.uri.fsPath, filename);
            if (skipDiskPublish(abs, openPaths)) {
              continue;
            }
            const uri = vscode.Uri.file(abs);
            const key = uri.toString();
            const gen = coordinator.begin(key);
            if (
              !coordinator.canPublish(key, {
                generation: gen,
                isOpen: isDocumentOpen(uri),
                requireOpen: false,
              })
            ) {
              continue;
            }
            let sourceText = "";
            try {
              const bytes = await vscode.workspace.fs.readFile(uri);
              sourceText = Buffer.from(bytes).toString("utf8");
            } catch {
              sourceText = "";
            }
            if (
              !coordinator.canPublish(key, {
                generation: gen,
                isOpen: isDocumentOpen(uri),
                requireOpen: false,
              })
            ) {
              continue;
            }
            publish(uri, findings, sourceText, config, undefined);
            reported.add(key);
          }
          for (const known of coordinator.knownUris()) {
            if (openKeys.has(known) || reported.has(known)) {
              continue;
            }
            if (known !== folderKey && !known.startsWith(`${folderKey}/`)) {
              continue;
            }
            coordinator.drop(known);
            collection.delete(vscode.Uri.parse(known));
          }
          log(`  ${result.findings.length} finding(s) from disk (open buffers skipped)`);
        }

        for (const doc of openDocs) {
          await lintDocument(doc, "workspace");
        }
        missingNotified = false;
        const total = [...coordinator.allFindings().values()].reduce(
          (n, list) => n + list.length,
          0,
        );
        updateStatusBar();
        void vscode.window.showInformationMessage(
          `sfdb-lint: ${total} finding(s) across the workspace.`,
        );
      } catch (err) {
        await handleCliError(err);
      }
    },
  );
}

async function showInstallInstructions(): Promise<void> {
  const body = [
    "# Install sfdb-lint",
    "",
    "The VS Code / Cursor extension shells out to the **sfdb-lint** CLI. Install it first:",
    "",
    "```bash",
    "pip install sfdb-lint",
    "# or, without a permanent install:",
    "uvx sfdb-lint --help",
    "```",
    "",
    "Confirm it is on your PATH:",
    "",
    "```bash",
    "sfdb-lint --version",
    "which sfdb-lint",
    "```",
    "",
    "If the binary is not on PATH, set **sfdbLint.executablePath** to the full path",
    "returned by `which sfdb-lint` (or `where sfdb-lint` on Windows).",
    "",
    "Alternatively set **sfdbLint.interpreterPath** to a Python that has the package",
    "(`python -m sfdb_lint`).",
    "",
    `[PyPI](${INSTALL_DOCS_URL}) · [GitHub](https://github.com/Zu67/snowflake-databricks-lint)`,
    "",
  ].join("\n");
  const doc = await vscode.workspace.openTextDocument({
    content: body,
    language: "markdown",
  });
  await vscode.commands.executeCommand("markdown.showPreview", doc.uri);
}

class SfdbCodeActionProvider implements vscode.CodeActionProvider {
  provideCodeActions(
    document: vscode.TextDocument,
    range: vscode.Range | vscode.Selection,
  ): vscode.CodeAction[] {
    const findings = coordinator.findingsForActions(
      document.uri.toString(),
      document.version,
    );
    if (!findings) {
      return [];
    }
    const query: RangeLike = {
      start: { line: range.start.line, character: range.start.character },
      end: { line: range.end.line, character: range.end.character },
    };
    const mapped = codeActionsForFindings(findings, query, document.getText());
    const actions: vscode.CodeAction[] = [];
    for (const item of mapped) {
      if (item.edit) {
        const action = new vscode.CodeAction(item.title, vscode.CodeActionKind.QuickFix);
        const start = document.positionAt(
          Math.max(0, Math.min(item.edit.start, document.getText().length)),
        );
        const end = document.positionAt(
          Math.max(0, Math.min(item.edit.end, document.getText().length)),
        );
        action.edit = new vscode.WorkspaceEdit();
        action.edit.replace(document.uri, new vscode.Range(start, end), item.edit.replacement);
        action.isPreferred = item.isPreferred;
        action.diagnostics = vscode.languages
          .getDiagnostics(document.uri)
          .filter((d) => d.source === SOURCE_ID && String(codeValue(d)) === item.code);
        actions.push(action);
      } else {
        const action = new vscode.CodeAction(item.title, vscode.CodeActionKind.Empty);
        action.command = {
          title: item.title,
          command: "sfdbLint.explainRule",
          arguments: [item.code],
        };
        actions.push(action);
      }
    }
    const overlapping = findings.filter((finding) =>
      rangesOverlap(spanToRange(finding, document.getText()), query),
    );
    for (const finding of overlapping) {
      const action = new vscode.CodeAction(
        `sfdb-lint: explain ${finding.code}`,
        vscode.CodeActionKind.QuickFix,
      );
      action.command = {
        title: `Explain ${finding.code}`,
        command: "sfdbLint.explainRule",
        arguments: [finding.code],
      };
      actions.push(action);
    }
    return actions;
  }
}

function codeValue(diagnostic: vscode.Diagnostic): string {
  if (typeof diagnostic.code === "object" && diagnostic.code && "value" in diagnostic.code) {
    return String(diagnostic.code.value);
  }
  return String(diagnostic.code ?? "");
}

class SfdbHoverProvider implements vscode.HoverProvider {
  provideHover(
    document: vscode.TextDocument,
    position: vscode.Position,
  ): vscode.Hover | undefined {
    const findings = coordinator.findingsForActions(
      document.uri.toString(),
      document.version,
    );
    if (!findings) {
      return undefined;
    }
    const text = document.getText();
    const hit = findings.find((finding) => {
      const range = toVscodeRange(spanToRange(finding, text));
      return range.contains(position);
    });
    if (!hit) {
      return undefined;
    }
    const md = new vscode.MarkdownString(hoverMarkdown(hit));
    md.isTrusted = false;
    md.supportHtml = false;
    return new vscode.Hover(md, toVscodeRange(spanToRange(hit, text)));
  }
}

async function explainRule(code: string): Promise<void> {
  const config = getConfig();
  const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  try {
    const { spawn } = await import("node:child_process");
    const { resolveBinary } = await import("./config");
    const binary = resolveBinary(config);
    const args = [...binary.prefixArgs, "--explain", code];
    await new Promise<void>((resolve, reject) => {
      const child = spawn(binary.command, args, { cwd, windowsHide: true });
      let stdout = "";
      let stderr = "";
      child.stdin?.on?.("error", (err: NodeJS.ErrnoException) => {
        if (err.code === "EPIPE" || err.code === "ERR_STREAM_DESTROYED") {
          return;
        }
      });
      child.stdin?.end();
      child.stdout?.on("data", (c: Buffer) => {
        stdout += c.toString("utf8");
      });
      child.stderr?.on("data", (c: Buffer) => {
        stderr += c.toString("utf8");
      });
      child.on("error", reject);
      child.on("close", async () => {
        const body = stdout.trim() || stderr.trim() || `No help for ${code}`;
        log(`explain ${code}\n${body}`);
        const doc = await vscode.workspace.openTextDocument({
          content: body,
          language: "markdown",
        });
        await vscode.window.showTextDocument(doc, { preview: true });
        resolve();
      });
    });
  } catch (err) {
    await handleCliError(err);
  }
}

export function activate(context: vscode.ExtensionContext): void {
  output = vscode.window.createOutputChannel("sfdb-lint");
  statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 10);
  statusBar.command = "sfdbLint.showOutput";
  statusBar.text = "$(check) sfdb-lint";
  statusBar.tooltip = "sfdb-lint";
  statusBar.show();

  const selector: vscode.DocumentSelector = [
    { language: "sql", scheme: "file" },
    { language: "sql", scheme: "untitled" },
    { language: "jinja-sql", scheme: "file" },
    { language: "jinja-sql", scheme: "untitled" },
    { language: "snowflake-sql", scheme: "file" },
    { language: "snowflake-sql", scheme: "untitled" },
    { pattern: "**/*.sql", scheme: "file" },
  ];

  context.subscriptions.push(
    collection,
    output,
    statusBar,
    vscode.commands.registerCommand("sfdbLint.lintWorkspace", () => lintWorkspace()),
    vscode.commands.registerCommand("sfdbLint.lintDocument", () => {
      const editor = vscode.window.activeTextEditor;
      if (editor) {
        return lintDocument(editor.document, "command");
      }
    }),
    vscode.commands.registerCommand("sfdbLint.showOutput", () => output?.show()),
    vscode.commands.registerCommand("sfdbLint.installInstructions", () => showInstallInstructions()),
    vscode.commands.registerCommand("sfdbLint.explainRule", (code?: string) => {
      if (typeof code === "string" && code) {
        return explainRule(code);
      }
    }),
    vscode.workspace.onDidOpenTextDocument((doc) => {
      if (getConfig().runOnOpen) {
        scheduleLint(doc, "open");
      }
    }),
    vscode.workspace.onDidSaveTextDocument((doc) => {
      if (getConfig().runOnSave) {
        scheduleLint(doc, "save");
      }
    }),
    vscode.workspace.onDidChangeTextDocument((event) => {
      if (event.document.uri.scheme === "output") {
        return;
      }
      if (getConfig().runOnType && isSqlDocument(event.document)) {
        scheduleLint(event.document, "change");
      }
    }),
    vscode.workspace.onDidCloseTextDocument((doc) => {
      const key = doc.uri.toString();
      clearPending(key);
      coordinator.close(key);
      collection.delete(doc.uri);
      updateStatusBar();
    }),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (!event.affectsConfiguration("sfdbLint")) {
        return;
      }
      missingNotified = false;
      notices.reset();
      if (!getConfig().enable) {
        disableExtension();
        return;
      }
      for (const editor of vscode.window.visibleTextEditors) {
        scheduleLint(editor.document, "config");
      }
    }),
    vscode.languages.registerCodeActionsProvider(selector, new SfdbCodeActionProvider(), {
      providedCodeActionKinds: [
        vscode.CodeActionKind.QuickFix,
        vscode.CodeActionKind.Empty,
      ],
    }),
    vscode.languages.registerHoverProvider(selector, new SfdbHoverProvider()),
  );

  if (getConfig().runOnOpen) {
    for (const editor of vscode.window.visibleTextEditors) {
      scheduleLint(editor.document, "activate");
    }
  }
  log("sfdb-lint extension activated");
}

export function deactivate(): void {
  clearPending();
  coordinator.abortAll();
  coordinator.disable();
  collection.dispose();
  output?.dispose();
  statusBar?.dispose();
}
