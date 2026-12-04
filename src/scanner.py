from __future__ import annotations

import fnmatch
import os
import queue
import re
import threading
import time
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from .models import ItemType, ScanConfig, ScanItem


_SPLIT_RE = re.compile(r"[,;，；\r\n]+")


def parse_patterns(raw_text: str, is_file: bool = False) -> List[str]:
    """Parse user-entered patterns separated by commas, semicolons, or newlines.

    For file patterns without wildcards:
    - '.abc' or 'abc' -> '*.abc'
    - '.bgeo.sc' -> '*.bgeo.sc'
    Patterns that already contain '*' or '?' are preserved as-is.
    """
    if not raw_text:
        return []
    result: List[str] = []
    seen = set()
    for token in _SPLIT_RE.split(raw_text):
        p = token.strip()
        if not p:
            continue
        if is_file and ("*" not in p and "?" not in p):
            if p.startswith("."):
                p = f"*{p}"
            else:
                p = f"*.{p}"
        key = p.lower()
        if key not in seen:
            seen.add(key)
            result.append(p)
    return result


def matches_any(name: str, patterns: Sequence[str], case_sensitive: bool = False) -> bool:
    if not patterns:
        return False
    target = name if case_sensitive else name.lower()
    for pat in patterns:
        p = pat if case_sensitive else pat.lower()
        if fnmatch.fnmatchcase(target, p):
            return True
    return False


def get_dir_size(path: str, is_cancelled: Optional[Callable[[], bool]] = None) -> int:
    """Recursively compute directory size in bytes without following symlinks."""
    total = 0
    stack = [path]
    while stack:
        if is_cancelled and is_cancelled():
            return total
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if is_cancelled and is_cancelled():
                        return total
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def scan_directory(
    config: ScanConfig,
    on_items: Optional[Callable[[List[ScanItem]], None]] = None,
    on_progress: Optional[Callable[[str, int, int], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> List[ScanItem]:
    """Concurrently scan root_path using a thread pool for fast local & SMB/NAS traversal."""
    root = Path(config.root_path)
    if not root.exists() or not root.is_dir():
        raise ValueError(f"目标路径不存在或不是有效目录: {config.root_path}")

    dir_patterns = config.dir_patterns if config.enable_dir_filter else []
    file_patterns = config.file_patterns if config.enable_file_filter else []

    if not dir_patterns and not file_patterns:
        return []

    dir_pats_norm = (
        dir_patterns if config.case_sensitive else [p.lower() for p in dir_patterns]
    )
    file_pats_norm = (
        file_patterns if config.case_sensitive else [p.lower() for p in file_patterns]
    )

    def _match(name: str, pats: Sequence[str]) -> bool:
        if not pats:
            return False
        target = name if config.case_sensitive else name.lower()
        for p in pats:
            if fnmatch.fnmatchcase(target, p):
                return True
        return False

    dir_queue: queue.Queue[Optional[str]] = queue.Queue()
    dir_queue.put(str(root))

    results: List[ScanItem] = []
    results_lock = threading.Lock()
    scanned_dirs = 0
    last_progress_time = 0.0
    num_workers = max(1, min(64, config.max_workers)) if config.recursive else 1

    def _worker() -> None:
        nonlocal scanned_dirs, last_progress_time
        while True:
            current_dir = dir_queue.get()
            if current_dir is None:
                dir_queue.task_done()
                return

            try:
                if is_cancelled and is_cancelled():
                    continue

                local_matches: List[ScanItem] = []
                subdirs: List[str] = []

                try:
                    with os.scandir(current_dir) as it:
                        for entry in it:
                            if is_cancelled and is_cancelled():
                                break
                            try:
                                if entry.is_symlink():
                                    continue

                                if entry.is_dir(follow_symlinks=False):
                                    matched_dir = _match(entry.name, dir_pats_norm)
                                    if matched_dir:
                                        try:
                                            mtime = entry.stat(follow_symlinks=False).st_mtime
                                        except OSError:
                                            mtime = 0.0
                                        size = (
                                            get_dir_size(entry.path, is_cancelled=is_cancelled)
                                            if config.calc_dir_size
                                            else -1
                                        )
                                        local_matches.append(
                                            ScanItem(
                                                path=entry.path,
                                                name=entry.name,
                                                item_type=ItemType.DIR,
                                                size_bytes=size,
                                                mtime=mtime,
                                                checked=True,
                                            )
                                        )
                                        if config.recursive and not config.skip_inside_matched_dir:
                                            subdirs.append(entry.path)
                                    elif config.recursive:
                                        subdirs.append(entry.path)

                                elif file_pats_norm and entry.is_file(follow_symlinks=False):
                                    if _match(entry.name, file_pats_norm):
                                        try:
                                            st = entry.stat(follow_symlinks=False)
                                            size = st.st_size
                                            mtime = st.st_mtime
                                        except OSError:
                                            size = 0
                                            mtime = 0.0
                                        local_matches.append(
                                            ScanItem(
                                                path=entry.path,
                                                name=entry.name,
                                                item_type=ItemType.FILE,
                                                size_bytes=size,
                                                mtime=mtime,
                                                checked=True,
                                            )
                                        )
                            except OSError:
                                continue
                except OSError:
                    pass

                if not (is_cancelled and is_cancelled()):
                    for sub in subdirs:
                        dir_queue.put(sub)

                should_report = False
                total_matches = 0
                dirs_count = 0
                with results_lock:
                    scanned_dirs += 1
                    dirs_count = scanned_dirs
                    if local_matches:
                        results.extend(local_matches)
                    total_matches = len(results)
                    now = time.monotonic()
                    if on_progress and (dirs_count == 1 or (now - last_progress_time) >= 0.12):
                        last_progress_time = now
                        should_report = True

                if local_matches and on_items:
                    on_items(local_matches)
                if should_report and on_progress:
                    on_progress(current_dir, total_matches, dirs_count)
            finally:
                dir_queue.task_done()

    threads = [
        threading.Thread(target=_worker, name=f"scan-{i}", daemon=True)
        for i in range(num_workers)
    ]
    for t in threads:
        t.start()

    dir_queue.join()
    for _ in threads:
        dir_queue.put(None)
    for t in threads:
        t.join()

    if on_progress:
        on_progress(str(root), len(results), scanned_dirs)
    return results
