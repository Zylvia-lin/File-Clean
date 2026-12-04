from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from .cleaner import clean_items, export_items_to_csv
from .logger import CleanLogger
from .models import DeleteMode, ScanConfig, format_size
from .presets import PresetManager
from .scanner import (
    parse_exclude_patterns,
    parse_patterns,
    scan_directory,
    summarize_by_extension,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="CleanAbcGeo",
        description="CleanAbcGeo - CG/VFX 缓存与文件批量清理工具 (CLI 无头模式)",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="强制以无头命令行模式运行",
    )
    parser.add_argument(
        "--list-presets",
        action="store_true",
        help="列出所有可用预设并退出",
    )
    parser.add_argument(
        "--root",
        action="append",
        default=[],
        help="要扫描的根目录路径（可多次传入以批量扫描多个目录）",
    )
    parser.add_argument(
        "--preset",
        default="",
        help="使用指定预设（支持完整名称或关键词模糊匹配）",
    )
    parser.add_argument("--dirs", default="", help="目录筛选规则（逗号分隔）")
    parser.add_argument("--files", default="", help="文件筛选规则（逗号分隔）")
    parser.add_argument("--exclude", default="", help="排除/白名单规则（逗号分隔）")
    parser.add_argument(
        "--older-than",
        type=float,
        default=0.0,
        help="仅清理修改时间超过 N 天的项目（默认 0 不限制）",
    )
    parser.add_argument(
        "--min-size-mb",
        type=float,
        default=0.0,
        help="仅清理体积 >= N MB 的项目（默认 0 不限制）",
    )
    parser.add_argument(
        "--keep-versions",
        type=int,
        default=0,
        help="保留同组最新 N 个版本（识别 v001/ver01，默认 0 不启用）",
    )
    parser.add_argument(
        "--mode",
        choices=["recycle", "quarantine", "permanent"],
        default="recycle",
        help="清理方式: recycle(回收站) / quarantine(隔离区) / permanent(永久删除)",
    )
    parser.add_argument(
        "--quarantine-dir",
        default="",
        help="隔离区目标目录（当 --mode quarantine 时必填）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅模拟扫描并打印摘要，不执行删除/移动",
    )
    parser.add_argument(
        "--export-csv",
        default="",
        help="将扫描结果导出为 CSV 清单文件路径",
    )
    parser.add_argument(
        "--calc-dir-size",
        action="store_true",
        help="扫描时统计匹配目录的体积",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="不递归扫描子目录",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=16,
        help="并发扫描线程数（默认 16）",
    )
    parser.add_argument(
        "--log-dir",
        default="",
        help="自定义日志输出目录（默认为程序目录下的 logs/）",
    )
    return parser


def _resolve_preset(manager: PresetManager, query: str):
    if not query:
        return None
    exact = manager.get(query)
    if exact:
        return exact
    q = query.lower()
    for p in manager.all_presets():
        if q in p.name.lower():
            return p
    return None


def _safe_print(text: str) -> None:
    try:
        print(text)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(text.encode(enc, errors="replace").decode(enc, errors="replace"))


def run_cli(argv: Optional[Sequence[str]] = None, base_dir: Optional[Path] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    parser = build_parser()
    args = parser.parse_args(argv)
    base = base_dir or Path(__file__).resolve().parents[1]
    preset_mgr = PresetManager(base / "presets.json")

    if args.list_presets:
        _safe_print("可用预设:")
        for p in preset_mgr.all_presets():
            tag = "内置" if p.builtin else "自定义"
            _safe_print(f"  - [{tag}] {p.name}")
            _safe_print(f"      dirs={p.dirs} | files={p.files} | excludes={p.excludes}")
        return 0

    if not args.root:
        parser.error("请至少提供一个 --root 目标目录路径。")

    dirs_raw = args.dirs
    files_raw = args.files
    excludes_raw = args.exclude
    min_age = args.older_than
    min_size_mb = args.min_size_mb
    keep_versions = args.keep_versions

    if args.preset:
        preset = _resolve_preset(preset_mgr, args.preset)
        if preset is None:
            print(f"[ERROR] 未找到匹配的预设: {args.preset}")
            return 2
        if not dirs_raw:
            dirs_raw = preset.dirs
        if not files_raw:
            files_raw = preset.files
        if not excludes_raw:
            excludes_raw = preset.excludes
        if min_age <= 0 and preset.min_age_days > 0:
            min_age = preset.min_age_days
        if min_size_mb <= 0 and preset.min_size_mb > 0:
            min_size_mb = preset.min_size_mb
        if keep_versions <= 0 and preset.keep_latest_versions > 0:
            keep_versions = preset.keep_latest_versions

    dir_patterns = parse_patterns(dirs_raw, is_file=False)
    file_patterns = parse_patterns(files_raw, is_file=True)
    exclude_patterns = parse_exclude_patterns(excludes_raw)

    if not dir_patterns and not file_patterns:
        print("[ERROR] 请通过 --preset 或 --dirs / --files 指定至少一条筛选规则。")
        return 2

    mode_map = {
        "recycle": DeleteMode.RECYCLE_BIN,
        "quarantine": DeleteMode.QUARANTINE,
        "permanent": DeleteMode.PERMANENT,
    }
    delete_mode = mode_map[args.mode]

    if delete_mode == DeleteMode.QUARANTINE and not args.dry_run and not args.quarantine_dir:
        print("[ERROR] 使用 --mode quarantine 时必须提供 --quarantine-dir。")
        return 2

    config = ScanConfig(
        root_paths=list(args.root),
        dir_patterns=dir_patterns,
        file_patterns=file_patterns,
        exclude_patterns=exclude_patterns,
        enable_dir_filter=bool(dir_patterns),
        enable_file_filter=bool(file_patterns),
        recursive=not args.no_recursive,
        calc_dir_size=args.calc_dir_size,
        min_age_days=max(0.0, min_age),
        min_size_bytes=int(max(0.0, min_size_mb) * 1024 * 1024),
        keep_latest_versions=max(0, keep_versions),
        max_workers=max(1, min(64, args.threads)),
    )

    _safe_print(f"[INFO] 开始扫描 {len(config.effective_roots())} 个目录...")
    items = scan_directory(config)
    total_size = sum(max(0, it.size_bytes) for it in items)
    _safe_print(f"[INFO] 扫描完成: 共匹配 {len(items)} 项，已知体积 {format_size(total_size)}")

    if items:
        groups = summarize_by_extension(items)[:8]
        group_text = ", ".join(f"{k}: {cnt}项 ({format_size(sz)})" for k, cnt, sz in groups)
        _safe_print(f"[INFO] 分组统计: {group_text}")

    if args.export_csv:
        exported = export_items_to_csv(items, args.export_csv)
        _safe_print(f"[INFO] 已导出 {exported} 条记录到 CSV: {args.export_csv}")

    if args.dry_run:
        _safe_print("[INFO] Dry-Run 模式：未执行任何删除或移动操作。")
        return 0

    if not items:
        _safe_print("[INFO] 没有需要清理的项目。")
        return 0

    log_dir = Path(args.log_dir) if args.log_dir else (base / "logs")
    logger = CleanLogger(log_dir, on_log=lambda _lvl, line: _safe_print(line))
    summary = clean_items(
        items=items,
        root_path=" ; ".join(config.effective_roots()),
        delete_mode=delete_mode,
        dir_patterns=dir_patterns,
        file_patterns=file_patterns,
        logger=logger,
        quarantine_dir=args.quarantine_dir,
    )
    return 0 if summary.failed == 0 else 1
