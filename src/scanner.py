from __future__ import annotations

import fnmatch
import os
import queue
import re
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .models import ItemType, ScanConfig, ScanItem


_SPLIT_RE = re.compile(r"[,;，；\r\n]+")
_VERSION_RE = re.compile(
    r"^(?P<prefix>.*?)(?P<sep>^|[._\- ])(?P<tag>v|ver)(?P<num>\d+)(?P<suffix>(?:[._\- ].*)?)$",
    re.IGNORECASE,
)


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


def parse_exclude_patterns(raw_text: str) -> List[str]:
    """Parse exclude/whitelist patterns without forcing '*.' prefix."""
    if not raw_text:
        return []
    result: List[str] = []
    seen = set()
    for token in _SPLIT_RE.split(raw_text):
        p = token.strip()
        if not p:
            continue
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


def extract_version_key(item: ScanItem) -> Optional[Tuple[Tuple[str, str, str, str], int]]:
    """Extract (group_key, version_number) if item name contains a version token like v001/ver02."""
    m = _VERSION_RE.match(item.name)
    if not m:
        return None
    parent = os.path.dirname(item.path).lower()
    prefix = m.group("prefix").lower()
    suffix = m.group("suffix").lower()
    num = int(m.group("num"))
    group_key = (parent, item.item_type.value, prefix, suffix)
    return group_key, num


def apply_version_retention(items: List[ScanItem], keep_latest: int) -> Tuple[List[ScanItem], int]:
    """Keep the latest N versions in each versioned group, returning (items_to_clean, protected_count)."""
    if keep_latest <= 0:
        return items, 0

    groups: Dict[Tuple[str, str, str, str], List[Tuple[int, ScanItem]]] = defaultdict(list)
    non_versioned: List[ScanItem] = []

    for it in items:
        parsed = extract_version_key(it)
        if parsed is None:
            non_versioned.append(it)
        else:
            key, ver_num = parsed
            groups[key].append((ver_num, it))

    kept_to_clean: List[ScanItem] = list(non_versioned)
    protected_count = 0

    for group_items in groups.values():
        # Sort descending by version number, then by mtime descending
        group_items.sort(key=lambda pair: (pair[0], pair[1].mtime), reverse=True)
        protected = group_items[:keep_latest]
        older = group_items[keep_latest:]
        protected_count += len(protected)
        kept_to_clean.extend(it for _, it in older)

    return kept_to_clean, protected_count


def summarize_by_extension(items: Sequence[ScanItem]) -> List[Tuple[str, int, int]]:
    """Group items by directory or file extension. Returns list of (label, count, total_bytes) sorted by bytes desc."""
    counts: Dict[str, int] = defaultdict(int)
    sizes: Dict[str, int] = defaultdict(int)

    for it in items:
        if it.item_type == ItemType.DIR:
            key = "[目录]"
        else:
            lower = it.name.lower()
            if lower.endswith(".bgeo.sc"):
                key = ".bgeo.sc"
            elif lower.endswith(".bgeo.gz"):
                key = ".bgeo.gz"
            else:
                ext = Path(it.name).suffix.lower()
                key = ext if ext else "(无扩展名)"
        counts[key] += 1
        sizes[key] += max(0, it.size_bytes)

    summary = [(k, counts[k], sizes[k]) for k in counts]
    summary.sort(key=lambda x: (x[2], x[1]), reverse=True)
    return summary


def scan_directory(
    config: ScanConfig,
    on_items: Optional[Callable[[List[ScanItem]], None]] = None,
    on_progress: Optional[Callable[[str, int, int], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> List[ScanItem]:
    """Concurrently scan one or more root paths using a thread pool for fast local & SMB/NAS traversal."""
    effective_roots = config.effective_roots()
    if not effective_roots:
        raise ValueError("目标路径不能为空。")

    validated_roots: List[Path] = []
    for r in effective_roots:
        p = Path(r)
        if not p.exists() or not p.is_dir():
            raise ValueError(f"目标路径不存在或不是有效目录: {r}")
        validated_roots.append(p)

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
    exclude_pats_norm = (
        config.exclude_patterns
        if config.case_sensitive
        else [p.lower() for p in config.exclude_patterns]
    )

    cutoff_mtime: Optional[float] = None
    if config.min_age_days > 0:
        cutoff_mtime = time.time() - config.min_age_days * 86400.0

    min_size = max(0, int(config.min_size_bytes))
    need_dir_size = config.calc_dir_size or (min_size > 0)

    def _match(name: str, pats: Sequence[str]) -> bool:
        if not pats:
            return False
        target = name if config.case_sensitive else name.lower()
        for p in pats:
            if fnmatch.fnmatchcase(target, p):
                return True
        return False

    dir_queue: queue.Queue[Optional[Tuple[str, str]]] = queue.Queue()
    for root in validated_roots:
        root_str = str(root)
        dir_queue.put((root_str, root_str))

    results: List[ScanItem] = []
    seen_paths: set[str] = set()
    results_lock = threading.Lock()
    scanned_dirs = 0
    last_progress_time = 0.0
    num_workers = max(1, min(64, config.max_workers)) if config.recursive else 1
    # If version retention is enabled, defer streaming items until post-filter completes
    stream_during_scan = config.keep_latest_versions <= 0

    def _worker() -> None:
        nonlocal scanned_dirs, last_progress_time
        while True:
            task = dir_queue.get()
            if task is None:
                dir_queue.task_done()
                return

            current_dir, root_str = task
            try:
                if is_cancelled and is_cancelled():
                    continue

                local_matches: List[ScanItem] = []
                subdirs: List[Tuple[str, str]] = []

                try:
                    with os.scandir(current_dir) as it:
                        for entry in it:
                            if is_cancelled and is_cancelled():
                                break
                            try:
                                if entry.is_symlink():
                                    continue

                                # Whitelist / exclude check
                                if exclude_pats_norm and _match(entry.name, exclude_pats_norm):
                                    continue

                                if entry.is_dir(follow_symlinks=False):
                                    matched_dir = _match(entry.name, dir_pats_norm)
                                    if matched_dir:
                                        try:
                                            mtime = entry.stat(follow_symlinks=False).st_mtime
                                        except OSError:
                                            mtime = 0.0

                                        age_ok = cutoff_mtime is None or (mtime > 0 and mtime <= cutoff_mtime)
                                        if age_ok:
                                            size = (
                                                get_dir_size(entry.path, is_cancelled=is_cancelled)
                                                if need_dir_size
                                                else -1
                                            )
                                            size_ok = min_size <= 0 or size >= min_size
                                            if size_ok:
                                                local_matches.append(
                                                    ScanItem(
                                                        path=entry.path,
                                                        name=entry.name,
                                                        item_type=ItemType.DIR,
                                                        size_bytes=size,
                                                        mtime=mtime,
                                                        checked=True,
                                                        root_path=root_str,
                                                    )
                                                )
                                                if config.recursive and not config.skip_inside_matched_dir:
                                                    subdirs.append((entry.path, root_str))
                                            elif config.recursive:
                                                subdirs.append((entry.path, root_str))
                                        elif config.recursive:
                                            subdirs.append((entry.path, root_str))
                                    elif config.recursive:
                                        subdirs.append((entry.path, root_str))

                                elif file_pats_norm and entry.is_file(follow_symlinks=False):
                                    if _match(entry.name, file_pats_norm):
                                        try:
                                            st = entry.stat(follow_symlinks=False)
                                            size = st.st_size
                                            mtime = st.st_mtime
                                        except OSError:
                                            size = 0
                                            mtime = 0.0
                                        if cutoff_mtime is not None and not (mtime > 0 and mtime <= cutoff_mtime):
                                            continue
                                        if min_size > 0 and size < min_size:
                                            continue
                                        local_matches.append(
                                            ScanItem(
                                                path=entry.path,
                                                name=entry.name,
                                                item_type=ItemType.FILE,
                                                size_bytes=size,
                                                mtime=mtime,
                                                checked=True,
                                                root_path=root_str,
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
                unique_matches: List[ScanItem] = []
                with results_lock:
                    scanned_dirs += 1
                    dirs_count = scanned_dirs
                    if local_matches:
                        for m in local_matches:
                            norm_key = os.path.normcase(os.path.abspath(m.path))
                            if norm_key not in seen_paths:
                                seen_paths.add(norm_key)
                                results.append(m)
                                unique_matches.append(m)
                    total_matches = len(results)
                    now = time.monotonic()
                    if on_progress and (dirs_count == 1 or (now - last_progress_time) >= 0.12):
                        last_progress_time = now
                        should_report = True

                if stream_during_scan and unique_matches and on_items:
                    on_items(unique_matches)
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

    if config.keep_latest_versions > 0:
        results, _ = apply_version_retention(results, config.keep_latest_versions)
        if on_items and results:
            on_items(results)

    if on_progress:
        on_progress(str(validated_roots[-1]), len(results), scanned_dirs)
    return results
