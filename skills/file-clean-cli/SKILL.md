---
name: file-clean-cli
description: Use File-Clean (CleanAbcGeo) in headless CLI mode to scan, audit, export CSV manifests, and safely clean CG/VFX caches (.abc, .bgeo.sc, .vdb, geo, cache) or general files on local drives and SMB/NAS network shares. Always runs Dry-Run first before any deletion or quarantine.
---

# File-Clean CLI Skill

Use this skill whenever the user wants to scan, audit, or clean CG/VFX caches (Houdini `.bgeo.sc`, Alembic `.abc`, OpenVDB `.vdb`, `geo`/`cache` folders) or general files using the headless CLI of **File-Clean** (`https://github.com/Zylvia-lin/File-Clean`).

## Executable Resolution

Resolve the CLI entry point in this order (no Python environment required when using the bundled EXE):
1. **Bundled EXE in this skill folder (recommended)**: `<skill-dir>/bin/FileClean.exe` (included automatically in the Release `file-clean-cli-skill_*.zip` bundle).
2. **Installed EXE**: `FileClean.exe` / `FileClean_v*.exe` in `PATH` or `dist/`.
3. **Source fallback**: `python main.py` (when inside a cloned File-Clean repository).
4. If none is found, download the latest `FileClean_v*.exe` or `file-clean-cli-skill_v*.zip` from `https://github.com/Zylvia-lin/File-Clean/releases`.

Whenever any CLI argument is passed, `FileClean.exe` (or `main.py`) automatically runs in **headless CLI mode** without launching the Qt GUI.

## Mandatory Safety Protocol

1. **Always Dry-Run first**: Never run a destructive clean (`recycle`, `quarantine`, or `permanent`) without first running `--dry-run` (optionally with `--export-csv`) and showing the user the matched item count, grouped breakdown, and estimated freed space.
2. **Require explicit confirmation**: Ask the user to confirm before executing the actual clean command, especially for `--mode permanent`.
3. **Protect production assets**: Always verify `--exclude` / whitelist rules (default protects `*_final*, *publish*, *master*, *.hip, *.nk`) and consider `--keep-versions N` when cleaning versioned caches (`v001`, `ver01`).
4. **Network / NAS drives**: Windows Recycle Bin does not support SMB/NAS shares. For mapped network drives (e.g. `Z:\`, `P:\`), prefer `--mode quarantine --quarantine-dir <path>` over `--mode recycle`, and use `--threads 16` or `32`.

## Quick Reference

Assume `$FILECLEAN` points to `<skill-dir>/bin/FileClean.exe` (or `FileClean_v*.exe`):

### 1. List Available Presets
```powershell
& $FILECLEAN --list-presets
```

### 2. Dry-Run Scan & Export CSV Manifest (Safe)
```powershell
& $FILECLEAN `
  --root "D:\Projects\Shot01" `
  --preset VFX `
  --older-than 14 `
  --keep-versions 2 `
  --dry-run `
  --export-csv "preview.csv"
```

### 3. Quarantine Clean (Recommended for NAS / Network Shares)
```powershell
& $FILECLEAN `
  --root "Z:\NAS\Shot01" `
  --root "Z:\NAS\Shot02" `
  --dirs "geo, cache" `
  --files ".abc, .bgeo.sc, .vdb" `
  --exclude "*_final*, *publish*, *.hip, *.nk" `
  --older-than 7 `
  --min-size-mb 100 `
  --keep-versions 2 `
  --mode quarantine `
  --quarantine-dir "Z:\NAS\_quarantine" `
  --threads 16
```

### 4. Recycle Bin Clean (Recommended for Local Drives)
```powershell
& $FILECLEAN `
  --root "D:\Projects\Shot01" `
  --preset VFX `
  --older-than 7 `
  --mode recycle
```

## CLI Parameters

| Flag | Description |
| --- | --- |
| `--list-presets` | List all built-in and custom presets and exit |
| `--root <path>` | Target root directory (repeatable for multi-root batch scans) |
| `--preset <name>` | Preset name (supports exact or substring fuzzy match) |
| `--dirs <patterns>` | Directory name rules (comma-separated, supports `*` / `?`) |
| `--files <patterns>` | File extension/name rules (comma-separated, e.g. `.abc, .bgeo.sc, .vdb`) |
| `--exclude <patterns>` | Whitelist/exclude rules that will never be deleted |
| `--older-than <days>` | Only match items older than N days (float supported) |
| `--min-size-mb <MB>` | Only match items with size >= N MB |
| `--keep-versions <N>` | Protect the latest N versions per group (`v001` / `ver01`) |
| `--mode <mode>` | `recycle` (default) / `quarantine` / `permanent` |
| `--quarantine-dir <path>` | Required when `--mode quarantine` is used |
| `--dry-run` | Scan and print summary only; do not delete or move anything |
| `--export-csv <path>` | Export matched items to a UTF-8 CSV manifest |
| `--calc-dir-size` | Calculate total byte size of matched directories during scan |
| `--no-recursive` | Do not recurse into subdirectories |
| `--threads <N>` | Concurrent scan threads (default `16`) |
| `--log-dir <path>` | Custom directory for `clean_*.log` files |

## Exit Codes

- `0`: Success (all items cleaned or dry-run completed cleanly)
- `1`: Partial failure (some items failed, e.g. file locked/in use — check log)
- `2`: Invalid arguments (e.g. missing `--root` or missing `--quarantine-dir` for quarantine mode)
