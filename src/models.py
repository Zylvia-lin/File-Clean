from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import List


class ItemType(str, Enum):
    DIR = "dir"
    FILE = "file"


class DeleteMode(str, Enum):
    RECYCLE_BIN = "recycle_bin"
    PERMANENT = "permanent"


@dataclass
class ScanConfig:
    root_path: str
    dir_patterns: List[str] = field(default_factory=list)
    file_patterns: List[str] = field(default_factory=list)
    enable_dir_filter: bool = True
    enable_file_filter: bool = True
    recursive: bool = True
    skip_inside_matched_dir: bool = True
    case_sensitive: bool = False
    calc_dir_size: bool = False
    max_workers: int = 16


@dataclass
class ScanItem:
    path: str
    name: str
    item_type: ItemType
    size_bytes: int
    mtime: float
    checked: bool = True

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
    records: List[CleanRecord] = field(default_factory=list)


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
