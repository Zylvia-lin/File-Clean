from __future__ import annotations

import csv
import ctypes
import os
import shutil
import stat
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from .logger import CleanLogger
from .models import CleanRecord, CleanSummary, DeleteMode, ItemType, ScanItem, format_size


# Windows SHFileOperationW constants for moving files/dirs to Recycle Bin
_FO_DELETE = 3
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def _move_to_recycle_bin(path: str) -> None:
    """Move a file or directory to the Windows Recycle Bin using Shell32."""
    abs_path = os.path.abspath(path)
    p_from = abs_path + "\0\0"
    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = _FO_DELETE
    op.pFrom = p_from
    op.pTo = None
    op.fFlags = _FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_SILENT | _FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None

    shell32 = ctypes.windll.shell32
    result = shell32.SHFileOperationW(ctypes.byref(op))
    if result != 0:
        raise OSError(f"SHFileOperationW 失败 (错误码: {result})")
    if op.fAnyOperationsAborted:
        raise OSError("回收站删除操作被中止")


class _CleanCancelledError(Exception):
    pass


def _remove_file_force(path: str) -> None:
    try:
        os.remove(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)
        os.remove(path)


def _delete_dir_cancellable(
    dir_path: str, is_cancelled: Optional[Callable[[], bool]] = None
) -> None:
    """Recursively delete a directory while checking is_cancelled() on every entry."""
    stack: List[tuple[str, bool]] = [(dir_path, False)]
    while stack:
        if is_cancelled and is_cancelled():
            raise _CleanCancelledError("用户中止了清理任务")
        current, visited = stack.pop()
        if visited:
            try:
                os.rmdir(current)
            except PermissionError:
                os.chmod(current, stat.S_IWRITE)
                os.rmdir(current)
            continue

        stack.append((current, True))
        with os.scandir(current) as it:
            for entry in it:
                if is_cancelled and is_cancelled():
                    raise _CleanCancelledError("用户中止了清理任务")
                if entry.is_symlink() or entry.is_file(follow_symlinks=False):
                    _remove_file_force(entry.path)
                elif entry.is_dir(follow_symlinks=False):
                    stack.append((entry.path, False))


def _delete_permanently(
    item: ScanItem, is_cancelled: Optional[Callable[[], bool]] = None
) -> None:
    if item.item_type == ItemType.DIR:
        _delete_dir_cancellable(item.path, is_cancelled=is_cancelled)
    else:
        _remove_file_force(item.path)


def _move_to_quarantine(
    item: ScanItem,
    quarantine_session_dir: Path,
    fallback_root: str,
) -> str:
    """Move file/dir into quarantine preserving relative path under its root."""
    src = Path(item.path)
    base_root_str = item.root_path or fallback_root
    rel: Optional[Path] = None
    root_label = "root"
    if base_root_str:
        try:
            base_root = Path(base_root_str)
            rel = src.relative_to(base_root)
            root_label = base_root.name or base_root.drive.replace(":", "") or "root"
        except ValueError:
            rel = None

    if rel is not None:
        dest = quarantine_session_dir / root_label / rel
    else:
        dest = quarantine_session_dir / src.name

    # Avoid overwriting if destination already exists
    if dest.exists():
        stem = dest.stem
        suffix = dest.suffix
        counter = 1
        while dest.exists():
            dest = dest.with_name(f"{stem}_{counter}{suffix}")
            counter += 1

    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    return str(dest)


def _is_subpath(child: str, parent: str) -> bool:
    try:
        child_p = Path(child).resolve()
        parent_p = Path(parent).resolve()
        return parent_p in child_p.parents
    except OSError:
        return False


def export_items_to_csv(items: Sequence[ScanItem], csv_path: str | Path) -> int:
    """Export scanned items (typically checked items for Dry-Run review) to a UTF-8 BOM CSV."""
    target = Path(csv_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["已勾选", "类型", "名称", "大小(字节)", "大小(可读)", "修改时间", "完整路径"])
        for it in items:
            writer.writerow(
                [
                    "是" if it.checked else "否",
                    it.type_label,
                    it.name,
                    it.size_bytes if it.size_bytes >= 0 else "",
                    format_size(it.size_bytes),
                    it.mtime_str,
                    it.path,
                ]
            )
    return len(items)


def clean_items(
    items: Sequence[ScanItem],
    root_path: str,
    delete_mode: DeleteMode,
    dir_patterns: Sequence[str],
    file_patterns: Sequence[str],
    logger: CleanLogger,
    quarantine_dir: str = "",
    on_progress: Optional[Callable[[int, int, ScanItem], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> CleanSummary:
    """Delete or quarantine the given ScanItems and write a detailed cleanup log."""
    start_time = time.perf_counter()
    selected = [it for it in items if it.checked]
    # Sort so parent directories come before their children
    selected.sort(key=lambda x: (len(Path(x.path).parts), 0 if x.item_type == ItemType.DIR else 1))

    quarantine_session_dir: Optional[Path] = None
    if delete_mode == DeleteMode.QUARANTINE:
        if not quarantine_dir or not quarantine_dir.strip():
            raise ValueError("隔离区模式必须指定有效的隔离区目录。")
        if selected:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            quarantine_session_dir = Path(quarantine_dir.strip()) / f"quarantine_{stamp}"
            quarantine_session_dir.mkdir(parents=True, exist_ok=True)

    log_file = logger.start_session(
        root_path=root_path,
        delete_mode=delete_mode,
        dir_patterns=dir_patterns,
        file_patterns=file_patterns,
        total_selected=len(selected),
        quarantine_dir=str(quarantine_session_dir) if quarantine_session_dir else "",
    )

    summary = CleanSummary(
        root_path=root_path,
        delete_mode=delete_mode,
        total_selected=len(selected),
        log_file=log_file,
        quarantine_dir=str(quarantine_session_dir) if quarantine_session_dir else "",
    )

    deleted_dirs: List[str] = []

    for idx, item in enumerate(selected, start=1):
        if is_cancelled and is_cancelled():
            logger.log_warning("用户中止了清理任务。")
            break

        if on_progress:
            on_progress(idx, len(selected), item)

        # Skip if parent directory was already deleted
        if any(_is_subpath(item.path, d) for d in deleted_dirs):
            item.status = "SKIPPED"
            item.error_msg = ""
            record = CleanRecord(
                item=item,
                status="SKIPPED",
                message="父目录已处理，自动跳过",
            )
            summary.skipped += 1
            summary.records.append(record)
            logger.log_record(record)
            continue

        if not os.path.exists(item.path):
            item.status = "SKIPPED"
            item.error_msg = ""
            record = CleanRecord(
                item=item,
                status="SKIPPED",
                message="目标已不存在，自动跳过",
            )
            summary.skipped += 1
            summary.records.append(record)
            logger.log_record(record)
            continue

        try:
            if delete_mode == DeleteMode.RECYCLE_BIN:
                _move_to_recycle_bin(item.path)
                ok_msg = "已移入回收站"
            elif delete_mode == DeleteMode.QUARANTINE:
                assert quarantine_session_dir is not None
                if item.item_type == ItemType.DIR and (
                    Path(item.path).resolve() == quarantine_session_dir.resolve()
                    or _is_subpath(str(quarantine_session_dir), item.path)
                ):
                    raise ValueError("隔离区目录位于待清理目录内部，已阻止移动以防数据损坏")
                dest_path = _move_to_quarantine(item, quarantine_session_dir, root_path)
                ok_msg = f"已移入隔离区: {dest_path}"
            else:
                _delete_permanently(item, is_cancelled=is_cancelled)
                ok_msg = "已永久删除"

            if item.item_type == ItemType.DIR:
                deleted_dirs.append(item.path)

            item.status = "SUCCESS"
            item.error_msg = ""
            record = CleanRecord(
                item=item,
                status="SUCCESS",
                message=ok_msg,
            )
            summary.succeeded += 1
            summary.freed_bytes += max(0, item.size_bytes)
            summary.records.append(record)
            logger.log_record(record)
        except _CleanCancelledError:
            logger.log_warning(f"用户中止了清理任务（中止于: {item.path}）。")
            break
        except Exception as exc:
            item.status = "FAILED"
            item.error_msg = str(exc)
            record = CleanRecord(
                item=item,
                status="FAILED",
                message=str(exc),
            )
            summary.failed += 1
            summary.records.append(record)
            logger.log_record(record)

    summary.elapsed_seconds = time.perf_counter() - start_time
    logger.finish_session(summary)
    return summary
