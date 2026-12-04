from __future__ import annotations

import ctypes
import os
import shutil
import stat
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from .logger import CleanLogger
from .models import CleanRecord, CleanSummary, DeleteMode, ItemType, ScanItem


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
    # pFrom must be double-null terminated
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


def _handle_remove_readonly(func, path, exc_info):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        raise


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
    # Iterative post-order traversal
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


def _is_subpath(child: str, parent: str) -> bool:
    try:
        child_p = Path(child).resolve()
        parent_p = Path(parent).resolve()
        return parent_p in child_p.parents
    except OSError:
        return False


def clean_items(
    items: Sequence[ScanItem],
    root_path: str,
    delete_mode: DeleteMode,
    dir_patterns: Sequence[str],
    file_patterns: Sequence[str],
    logger: CleanLogger,
    on_progress: Optional[Callable[[int, int, ScanItem], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> CleanSummary:
    """Delete the given ScanItems and write a detailed cleanup log."""
    start_time = time.perf_counter()
    selected = [it for it in items if it.checked]
    # Sort so parent directories come before their children
    selected.sort(key=lambda x: (len(Path(x.path).parts), 0 if x.item_type == ItemType.DIR else 1))

    log_file = logger.start_session(
        root_path=root_path,
        delete_mode=delete_mode,
        dir_patterns=dir_patterns,
        file_patterns=file_patterns,
        total_selected=len(selected),
    )

    summary = CleanSummary(
        root_path=root_path,
        delete_mode=delete_mode,
        total_selected=len(selected),
        log_file=log_file,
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
            record = CleanRecord(
                item=item,
                status="SKIPPED",
                message="父目录已删除，自动跳过",
            )
            summary.skipped += 1
            summary.records.append(record)
            logger.log_record(record)
            continue

        if not os.path.exists(item.path):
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
            else:
                _delete_permanently(item, is_cancelled=is_cancelled)

            if item.item_type == ItemType.DIR:
                deleted_dirs.append(item.path)

            record = CleanRecord(
                item=item,
                status="SUCCESS",
                message="已移入回收站" if delete_mode == DeleteMode.RECYCLE_BIN else "已永久删除",
            )
            summary.succeeded += 1
            summary.freed_bytes += max(0, item.size_bytes)
            summary.records.append(record)
            logger.log_record(record)
        except _CleanCancelledError:
            logger.log_warning(f"用户中止了清理任务（中止于: {item.path}）。")
            break
        except Exception as exc:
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
