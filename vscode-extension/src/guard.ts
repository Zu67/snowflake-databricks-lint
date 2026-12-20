import * as path from "node:path";

import type { Finding } from "./types";

export interface PublishGate {
  generation: number;
  capturedVersion?: number;
  currentVersion?: number;
  isOpen: boolean;
  requireOpen: boolean;
}

interface StoredFindings {
  findings: Finding[];
  docVersion: number | undefined;
}

/**
 * Per-URI generation, abort, and version gates so slower CLI runs cannot
 * overwrite newer diagnostics or apply stale quick-fix offsets.
 */
export class LintCoordinator {
  private readonly generation = new Map<string, number>();
  private readonly aborts = new Map<string, () => void>();
  private readonly entries = new Map<string, StoredFindings>();

  currentGeneration(uri: string): number {
    return this.generation.get(uri) ?? 0;
  }

  /** Increment on every scheduled lint (and on close). Kills in-flight work. */
  begin(uri: string): number {
    this.abortUri(uri);
    const next = this.currentGeneration(uri) + 1;
    this.generation.set(uri, next);
    return next;
  }

  attachAbort(uri: string, generation: number, abort: () => void): void {
    if (this.currentGeneration(uri) !== generation) {
      abort();
      return;
    }
    this.aborts.set(uri, abort);
  }

  abortAll(): void {
    for (const uri of [...this.aborts.keys()]) {
      this.abortUri(uri);
    }
  }

  canPublish(uri: string, gate: PublishGate): boolean {
    if (this.currentGeneration(uri) !== gate.generation) {
      return false;
    }
    if (gate.requireOpen && !gate.isOpen) {
      return false;
    }
    if (
      gate.capturedVersion !== undefined &&
      gate.currentVersion !== undefined &&
      gate.capturedVersion !== gate.currentVersion
    ) {
      return false;
    }
    return true;
  }

  store(uri: string, findings: Finding[], docVersion: number | undefined): void {
    this.entries.set(uri, { findings, docVersion });
  }

  drop(uri: string): void {
    this.entries.delete(uri);
  }

  close(uri: string): void {
    this.begin(uri);
    this.drop(uri);
  }

  findingsForActions(uri: string, docVersion: number): Finding[] | undefined {
    const entry = this.entries.get(uri);
    if (!entry) {
      return undefined;
    }
    if (entry.docVersion !== docVersion) {
      return undefined;
    }
    return entry.findings;
  }

  allFindings(): Map<string, Finding[]> {
    const out = new Map<string, Finding[]>();
    for (const [uri, entry] of this.entries) {
      out.set(uri, entry.findings);
    }
    return out;
  }

  knownUris(): string[] {
    return [...this.entries.keys()];
  }

  disable(): void {
    this.abortAll();
    this.entries.clear();
  }

  private abortUri(uri: string): void {
    const abort = this.aborts.get(uri);
    if (!abort) {
      return;
    }
    this.aborts.delete(uri);
    try {
      abort();
    } catch {
      // ignore abort failures
    }
  }
}

export function normalizeFsPath(fsPath: string): string {
  return path.normalize(fsPath);
}

/** Skip on-disk workspace results for files that have an open editor buffer. */
export function skipDiskPublish(absPath: string, openAbsPaths: Iterable<string>): boolean {
  const target = normalizeFsPath(absPath);
  for (const open of openAbsPaths) {
    if (normalizeFsPath(open) === target) {
      return true;
    }
  }
  return false;
}

/** Popup at most once per error kind per session. Always log instead. */
export class ErrorNoticeState {
  private readonly popupKinds = new Set<string>();

  shouldPopup(kind: string): boolean {
    if (kind === "cancelled") {
      return false;
    }
    if (this.popupKinds.has(kind)) {
      return false;
    }
    this.popupKinds.add(kind);
    return true;
  }

  reset(): void {
    this.popupKinds.clear();
  }
}
