# Changelog

## 0.1.1

- Bump extension version to match `sfdb-lint` 0.1.1 for PyPI and Marketplace release

## 0.1.0

- Initial VS Code / Open VSX extension
- Inline diagnostics from `sfdb-lint --format json` on open, save, and typed input
- Hover details and Quick Fix for CLI `TextEdit` rewrites
- Workspace lint command, output channel, and missing-binary notification
- Per-URI generation / `doc.version` guards so stale CLI runs cannot overwrite diagnostics or apply unsafe quick-fix offsets
- Workspace lint uses the open buffer for dirty/open SQL files instead of on-disk contents
