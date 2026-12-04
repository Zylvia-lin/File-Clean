from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List


class ItemType(str, Enum):
    DIR = "dir"
    FILE = "file"


class DeleteMode(str, Enum):
    RECYCLE_BIN = "recycle_bin"
    QUARANTINE = "quarantine"
    PERMANENT = "permanent"


@dataclass
class ScanConfig:
    root_path: str = ""
    root_paths: List[str] = field(default_factory=list)
    dir_patterns: List[str] = field(default_factory=list)
    file_patterns: List[str] = field(default_factory=list)
    exclude_patterns: List[str] = field(default_factory=list)
    enable_dir_filter: bool = True
    enable_file_filter: bool = True
    recursive: bool = True
    skip_inside_matched_dir: bool = True
    case_sensitive: bool = False
    calc_dir_size: bool = False
    min_age_days: float = 0.0
    min_size_bytes: int = 0
    keep_latest_versions: int = 0
    max_workers: int = 16

    def effective_roots(self) -> List[str]:
        roots: List[str] = []
        seen = set()
        for p in self.root_paths:
            s = p.strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                roots.append(s)
        if not roots and self.root_path.strip():
            roots.append(self.root_path.strip())
        return roots


@dataclass
class ScanItem:
    path: str
    name: str
    item_type: ItemType
    size_bytes: int
    mtime: float
    checked: bool = True
    root_path: str = ""
    status: str = ""  # "", "FAILED", "SUCCESS", "SKIPPED"
    error_msg: str = ""

    @property
    def mtime_str(self) -> str:
        try:
            return datetime.fromtimestamp(self.mtime).strftime("%Y-%m-%d %H:%M:%S")
        except (OSError, OverflowError, ValueError):
            return "-"

    @property
    def type_label(self) -> str:
        return "目录" if self.item_type == ItemType.DIR else "文件"


@dataclass
class CleanRecord:
    item: ScanItem
    status: str  # "SUCCESS", "FAILED", "SKIPPED"
    message: str = ""
    timestamp: str = field(
        default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )


@dataclass
class CleanSummary:
    root_path: str
    delete_mode: DeleteMode
    total_selected: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    freed_bytes: int = 0
    elapsed_seconds: float = 0.0
    log_file: str = ""
    quarantine_dir: str = ""
    records: List[CleanRecord] = field(default_factory=list)


@dataclass
class Preset:
    name: str
    dirs: str = ""
    files: str = ""
    excludes: str = ""
    min_age_days: float = 0.0
    min_size_mb: float = 0.0
    keep_latest_versions: int = 0
    builtin: bool = False


@dataclass
class LogHistoryEntry:
    file_path: str
    filename: str
    start_time: str
    root_path: str
    delete_mode: str
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    freed_text: str = "0 B"
    freed_bytes: int = 0


def format_size(size_bytes: int) -> str:
    if size_bytes < 0:
        return "未统计"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{size_bytes} B"


def parse_size_str(text: str) -> int:
    """Parse human-readable size like '500 MB', '1.5 GB', '1024' into bytes."""
    s = text.strip().upper()
    if not s or s == "未统计":
        return 0
    units = [
        ("TB", 1024**4),
        ("GB", 1024**3),
        ("MB", 1024**2),
        ("KB", 1024),
        ("B", 1),
    ]
    for suffix, mult in units:
        if s.endswith(suffix):
            num_part = s[: -len(suffix)].strip()
            try:
                return int(float(num_part) * mult)
            except ValueError:
                return 0
    try:
        return int(float(s))
    except ValueError:
        return 0
