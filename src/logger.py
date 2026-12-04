from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Sequence

from .models import CleanRecord, CleanSummary, DeleteMode, format_size


class CleanLogger:
    """Writes detailed cleanup logs to disk and optionally forwards lines to UI."""

    def __init__(
        self,
        log_dir: str | Path,
        on_log: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._on_log = on_log
        self._current_file: Optional[Path] = None

    def _emit(self, level: str, message: str, write_to_file: bool = True) -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] [{level}] {message}"
        if write_to_file and self._current_file is not None:
            with self._current_file.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        if self._on_log:
            self._on_log(level, line)

    def log_info(self, message: str) -> None:
        self._emit("INFO", message, write_to_file=False)

    def log_warning(self, message: str) -> None:
        self._emit("WARN", message, write_to_file=self._current_file is not None)

    def log_error(self, message: str) -> None:
        self._emit("ERROR", message, write_to_file=self._current_file is not None)

    def start_session(
        self,
        root_path: str,
        delete_mode: DeleteMode,
        dir_patterns: Sequence[str],
        file_patterns: Sequence[str],
        total_selected: int,
    ) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._current_file = self.log_dir / f"clean_{stamp}.log"
        mode_text = "移入回收站" if delete_mode == DeleteMode.RECYCLE_BIN else "永久删除"

        header = [
            "=" * 72,
            "文件清理工具 - 清理日志",
            f"开始时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"目标路径: {root_path}",
            f"删除方式: {mode_text}",
            f"目录筛选: {', '.join(dir_patterns) if dir_patterns else '(未启用)'}",
            f"文件筛选: {', '.join(file_patterns) if file_patterns else '(未启用)'}",
            f"待清理项: {total_selected}",
            "=" * 72,
        ]
        with self._current_file.open("w", encoding="utf-8") as f:
            f.write("\n".join(header) + "\n")

        for line in header:
            if self._on_log:
                self._on_log("INFO", line)

        return str(self._current_file)

    def log_record(self, record: CleanRecord) -> None:
        size_str = format_size(record.item.size_bytes)
        msg = (
            f"[{record.item.type_label}] {record.item.path} "
            f"({size_str}) -> {record.message}"
        )
        level = "OK" if record.status == "SUCCESS" else (
            "SKIP" if record.status == "SKIPPED" else "ERROR"
        )
        self._emit(level, msg, write_to_file=True)

    def finish_session(self, summary: CleanSummary) -> None:
        footer = [
            "-" * 72,
            f"清理完成 | 总计: {summary.total_selected} | "
            f"成功: {summary.succeeded} | 失败: {summary.failed} | 跳过: {summary.skipped}",
            f"释放空间: {format_size(summary.freed_bytes)} | 耗时: {summary.elapsed_seconds:.2f} 秒",
            f"日志文件: {summary.log_file}",
            "=" * 72,
        ]
        if self._current_file is not None:
            with self._current_file.open("a", encoding="utf-8") as f:
                f.write("\n".join(footer) + "\n")
        for line in footer:
            if self._on_log:
                self._on_log("SUMMARY", line)
        self._current_file = None
