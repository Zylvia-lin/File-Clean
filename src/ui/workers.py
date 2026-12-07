from __future__ import annotations

from typing import List, Sequence

from PySide6.QtCore import QThread, Signal

from ..cleaner import clean_items
from ..logger import CleanLogger
from ..models import CleanSummary, DeleteMode, ItemType, ScanConfig, ScanItem
from ..scanner import get_dir_size, scan_directory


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


class DirSizeWorker(QThread):
    """Asynchronously computes directory sizes after scanning without blocking the UI."""

    size_updated = Signal(str, int)   # path, size_bytes
    progress = Signal(int, int)       # done, total
    finished_calc = Signal()

    def __init__(self, items: Sequence[ScanItem], parent=None) -> None:
        super().__init__(parent)
        self._dirs = [
            it for it in items if it.item_type == ItemType.DIR and it.size_bytes < 0
        ]
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        total = len(self._dirs)
        for idx, item in enumerate(self._dirs, start=1):
            if self._cancelled:
                break
            size = get_dir_size(item.path, is_cancelled=lambda: self._cancelled)
            if self._cancelled:
                break
            item.size_bytes = size
            self.size_updated.emit(item.path, size)
            self.progress.emit(idx, total)
        self.finished_calc.emit()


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
        quarantine_dir: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._items = list(items)
        self._root_path = root_path
        self._delete_mode = delete_mode
        self._dir_patterns = list(dir_patterns)
        self._file_patterns = list(file_patterns)
        self._log_dir = log_dir
        self._quarantine_dir = quarantine_dir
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
                quarantine_dir=self._quarantine_dir,
                on_progress=lambda cur, tot, it: self.progress.emit(cur, tot, it.path),
                is_cancelled=lambda: self._cancelled,
            )
            self.finished_clean.emit(summary)
        except Exception as exc:
            self.error.emit(str(exc))


class UpdateCheckWorker(QThread):
    update_available = Signal(object)  # ReleaseInfo
    up_to_date = Signal()
    error = Signal(str)

    def __init__(self, current_version: str, manual: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._current_version = current_version
        self.manual = manual

    def run(self) -> None:
        from ..updater import check_for_update

        try:
            release = check_for_update(self._current_version)
            if release is not None:
                self.update_available.emit(release)
            else:
                self.up_to_date.emit()
        except Exception as exc:
            self.error.emit(str(exc))


class UpdateDownloadWorker(QThread):
    progress = Signal(object, object)  # downloaded_bytes, total_bytes
    finished_download = Signal(str)    # downloaded file path
    error = Signal(str)

    def __init__(self, release, parent=None) -> None:
        super().__init__(parent)
        import threading

        self._release = release
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        from ..updater import download_release_asset

        try:
            path = download_release_asset(
                self._release,
                progress_cb=lambda dl, tot: self.progress.emit(dl, tot),
                cancel_event=self._cancel_event,
            )
            self.finished_download.emit(str(path))
        except Exception as exc:
            self.error.emit(str(exc))
