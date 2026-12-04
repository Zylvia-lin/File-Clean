from __future__ import annotations

from typing import List, Sequence

from PySide6.QtCore import QThread, Signal

from ..cleaner import clean_items
from ..logger import CleanLogger
from ..models import CleanSummary, DeleteMode, ScanConfig, ScanItem
from ..scanner import scan_directory


class ScanWorker(QThread):
    items_found = Signal(list)        # List[ScanItem]
    progress = Signal(str, int, int)  # current_dir, match_count, scanned_dirs
    finished_scan = Signal(list)      # List[ScanItem]
    error = Signal(str)

    def __init__(self, config: ScanConfig, parent=None) -> None:
        super().__init__(parent)
        self._config = config
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            items = scan_directory(
                self._config,
                on_items=lambda batch: self.items_found.emit(batch),
                on_progress=lambda d, c, sc: self.progress.emit(d, c, sc),
                is_cancelled=lambda: self._cancelled,
            )
            self.finished_scan.emit(items)
        except Exception as exc:
            self.error.emit(str(exc))


class CleanWorker(QThread):
    log_line = Signal(str, str)       # level, formatted_line
    progress = Signal(int, int, str)  # current, total, path
    finished_clean = Signal(object)   # CleanSummary
    error = Signal(str)

    def __init__(
        self,
        items: Sequence[ScanItem],
        root_path: str,
        delete_mode: DeleteMode,
        dir_patterns: Sequence[str],
        file_patterns: Sequence[str],
        log_dir: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._items = list(items)
        self._root_path = root_path
        self._delete_mode = delete_mode
        self._dir_patterns = list(dir_patterns)
        self._file_patterns = list(file_patterns)
        self._log_dir = log_dir
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            logger = CleanLogger(
                self._log_dir,
                on_log=lambda level, line: self.log_line.emit(level, line),
            )
            summary = clean_items(
                items=self._items,
                root_path=self._root_path,
                delete_mode=self._delete_mode,
                dir_patterns=self._dir_patterns,
                file_patterns=self._file_patterns,
                logger=logger,
                on_progress=lambda cur, tot, it: self.progress.emit(cur, tot, it.path),
                is_cancelled=lambda: self._cancelled,
            )
            self.finished_clean.emit(summary)
        except Exception as exc:
            self.error.emit(str(exc))
