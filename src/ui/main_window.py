from __future__ import annotations

import html
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..models import CleanSummary, DeleteMode, ItemType, ScanConfig, ScanItem, format_size
from ..scanner import parse_patterns
from .workers import CleanWorker, ScanWorker


PRESETS: Dict[str, Dict[str, str]] = {
    "CG / VFX 缓存 (abc / bgeo / geo / vdb)": {
        "dirs": "geo, abc, cache, sim, flip, pyro, vdb, backup",
        "files": ".abc, .bgeo, .bgeo.sc, .geo, .vdb, .sim, .simdata",
    },
    "临时与日志文件 (tmp / log / bak)": {
        "dirs": "temp, tmp, logs, *cache*",
        "files": ".tmp, .log, .bak, .old, ~$*",
    },
    "开发构建缓存 (__pycache__ / node_modules / dist)": {
        "dirs": "__pycache__, .pytest_cache, node_modules, dist, build, .mypy_cache",
        "files": ".pyc, .pyo, .DS_Store, Thumbs.db",
    },
}


class SizeTableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts numerically by raw byte size."""

    def __init__(self, size_bytes: int) -> None:
        super().__init__(format_size(size_bytes))
        self.size_bytes = size_bytes
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, SizeTableItem):
            return self.size_bytes < other.size_bytes
        return super().__lt__(other)


class MainWindow(QMainWindow):
    def __init__(self, base_dir: Optional[Path] = None) -> None:
        super().__init__()
        self.base_dir = base_dir or Path(__file__).resolve().parents[2]
        self.log_dir = self.base_dir / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)

        self._items: List[ScanItem] = []
        self._scan_worker: Optional[ScanWorker] = None
        self._clean_worker: Optional[CleanWorker] = None
        self._updating_table = False

        self.setWindowTitle("文件清理工具")
        self.resize(1120, 760)
        self._build_ui()
        self._apply_styles()
        self._append_log("INFO", "工具已就绪。请输入目标路径并设置筛选条件，点击“开始扫描”。")

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(12, 12, 12, 8)
        root_layout.setSpacing(10)

        # 1. Target Path Group
        path_group = QGroupBox("目标路径")
        path_layout = QHBoxLayout(path_group)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("请输入或选择要扫描的文件夹路径，例如: D:\\Projects\\Shot01")
        self.browse_btn = QPushButton("浏览...")
        self.browse_btn.clicked.connect(self._on_browse)
        self.open_root_btn = QPushButton("打开目录")
        self.open_root_btn.clicked.connect(self._on_open_root)
        path_layout.addWidget(self.path_edit, 1)
        path_layout.addWidget(self.browse_btn)
        path_layout.addWidget(self.open_root_btn)
        root_layout.addWidget(path_group)

        # 2. Filter Rules Group
        filter_group = QGroupBox("筛选规则（多个条件用逗号、分号或换行分隔，支持 * 和 ? 通配符）")
        filter_grid = QGridLayout(filter_group)
        filter_grid.setVerticalSpacing(8)
        filter_grid.setHorizontalSpacing(10)

        # Preset row
        filter_grid.addWidget(QLabel("快捷预设:"), 0, 0)
        self.preset_combo = QComboBox()
        self.preset_combo.addItem("自定义（手动输入）")
        for name in PRESETS:
            self.preset_combo.addItem(name)
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        filter_grid.addWidget(self.preset_combo, 0, 1, 1, 2)

        # Dir filter row
        self.dir_filter_cb = QCheckBox("按目录名称筛选:")
        self.dir_filter_cb.setChecked(True)
        self.dir_pattern_edit = QLineEdit("geo, abc, cache")
        self.dir_pattern_edit.setPlaceholderText("例如: geo, abc, cache, *tmp*, __pycache__")
        self.dir_filter_cb.toggled.connect(self.dir_pattern_edit.setEnabled)
        filter_grid.addWidget(self.dir_filter_cb, 1, 0)
        filter_grid.addWidget(self.dir_pattern_edit, 1, 1, 1, 2)

        # File filter row
        self.file_filter_cb = QCheckBox("按文件格式筛选:")
        self.file_filter_cb.setChecked(True)
        self.file_pattern_edit = QLineEdit(".abc, .bgeo, .bgeo.sc, .geo")
        self.file_pattern_edit.setPlaceholderText("例如: .abc, .bgeo.sc, .geo, .vdb, *.tmp, *.log")
        self.file_filter_cb.toggled.connect(self.file_pattern_edit.setEnabled)
        filter_grid.addWidget(self.file_filter_cb, 2, 0)
        filter_grid.addWidget(self.file_pattern_edit, 2, 1, 1, 2)

        # Options row 1
        opts_layout = QHBoxLayout()
        self.recursive_cb = QCheckBox("递归扫描子目录")
        self.recursive_cb.setChecked(True)
        self.skip_inside_cb = QCheckBox("跳过已匹配目录内部（避免重复列出）")
        self.skip_inside_cb.setChecked(True)
        self.calc_dir_size_cb = QCheckBox("统计匹配目录大小（网络盘建议关闭）")
        self.calc_dir_size_cb.setChecked(False)
        self.case_sensitive_cb = QCheckBox("区分大小写")
        self.case_sensitive_cb.setChecked(False)

        opts_layout.addWidget(self.recursive_cb)
        opts_layout.addWidget(self.skip_inside_cb)
        opts_layout.addWidget(self.calc_dir_size_cb)
        opts_layout.addWidget(self.case_sensitive_cb)
        opts_layout.addStretch(1)

        filter_grid.addLayout(opts_layout, 3, 0, 1, 3)

        # Options row 2 (Performance & Delete Mode)
        perf_layout = QHBoxLayout()
        perf_layout.addWidget(QLabel("并发扫描线程:"))
        self.threads_combo = QComboBox()
        for n in (4, 8, 16, 32):
            self.threads_combo.addItem(f"{n} 线程" + ("（推荐）" if n == 16 else ""), n)
        self.threads_combo.setCurrentIndex(2)  # 16 threads
        perf_layout.addWidget(self.threads_combo)

        perf_layout.addSpacing(18)
        perf_layout.addWidget(QLabel("删除方式:"))
        self.delete_mode_combo = QComboBox()
        self.delete_mode_combo.addItem("移入回收站（安全推荐）", DeleteMode.RECYCLE_BIN)
        self.delete_mode_combo.addItem("永久删除（不可恢复）", DeleteMode.PERMANENT)
        perf_layout.addWidget(self.delete_mode_combo)
        perf_layout.addStretch(1)

        filter_grid.addLayout(perf_layout, 4, 0, 1, 3)
        root_layout.addWidget(filter_group)

        # 3. Action Bar
        action_bar = QHBoxLayout()
        self.scan_btn = QPushButton("开始扫描")
        self.scan_btn.setObjectName("primaryBtn")
        self.scan_btn.clicked.connect(self._on_start_scan)

        self.stop_btn = QPushButton("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)

        self.select_all_btn = QPushButton("全选")
        self.select_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        self.unselect_all_btn = QPushButton("取消全选")
        self.unselect_all_btn.clicked.connect(lambda: self._set_all_checked(False))
        self.invert_btn = QPushButton("反选")
        self.invert_btn.clicked.connect(self._on_invert_selection)

        self.clean_btn = QPushButton("清理选中项")
        self.clean_btn.setObjectName("dangerBtn")
        self.clean_btn.setEnabled(False)
        self.clean_btn.clicked.connect(self._on_start_clean)

        self.stats_label = QLabel("已选 0 / 0 项，预计释放 0 B")
        self.stats_label.setObjectName("statsLabel")

        action_bar.addWidget(self.scan_btn)
        action_bar.addWidget(self.stop_btn)
        action_bar.addSpacing(12)
        action_bar.addWidget(self.select_all_btn)
        action_bar.addWidget(self.unselect_all_btn)
        action_bar.addWidget(self.invert_btn)
        action_bar.addStretch(1)
        action_bar.addWidget(self.stats_label)
        action_bar.addSpacing(12)
        action_bar.addWidget(self.clean_btn)
        root_layout.addLayout(action_bar)

        # 4. Splitter: Results Table + Detailed Log Panel
        splitter = QSplitter(Qt.Orientation.Vertical)

        # Results Table
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["勾选", "类型", "名称", "大小", "修改时间", "完整路径"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_table_context_menu)
        self.table.itemChanged.connect(self._on_table_item_changed)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(2, 220)
        splitter.addWidget(self.table)

        # Log Panel
        log_container = QFrame()
        log_layout = QVBoxLayout(log_container)
        log_layout.setContentsMargins(0, 4, 0, 0)
        log_layout.setSpacing(6)

        log_header = QHBoxLayout()
        log_header.addWidget(QLabel("清理日志"))
        log_header.addStretch(1)
        self.open_log_dir_btn = QPushButton("打开日志目录")
        self.open_log_dir_btn.clicked.connect(self._on_open_log_dir)
        self.clear_log_btn = QPushButton("清空显示")
        self.clear_log_btn.clicked.connect(lambda: self.log_view.clear())
        log_header.addWidget(self.open_log_dir_btn)
        log_header.addWidget(self.clear_log_btn)
        log_layout.addLayout(log_header)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(QFont("Consolas", 9))
        self.log_view.setMaximumBlockCount(5000)
        log_layout.addWidget(self.log_view)

        splitter.addWidget(log_container)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        root_layout.addWidget(splitter, 1)

        # 5. Status & Progress Bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumHeight(16)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setValue(0)
        self.statusBar().addPermanentWidget(self.progress_bar, 1)
        self.statusBar().showMessage("就绪")

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background-color: #f5f7fa;
                color: #1e293b;
            }
            QGroupBox {
                font-weight: 600;
                border: 1px solid #d8dee9;
                border-radius: 6px;
                margin-top: 8px;
                padding-top: 10px;
                background-color: #ffffff;
                color: #1e293b;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 6px;
                color: #0f172a;
                background-color: #f5f7fa;
            }
            QLabel, QCheckBox {
                background-color: transparent;
                color: #1e293b;
            }
            QLineEdit, QComboBox {
                padding: 5px 8px;
                border: 1px solid #cbd5e1;
                border-radius: 4px;
                background-color: #ffffff;
                color: #0f172a;
                selection-background-color: #2563eb;
                selection-color: #ffffff;
            }
            QLineEdit:disabled, QComboBox:disabled {
                background-color: #f1f5f9;
                color: #94a3b8;
            }
            QLineEdit:focus, QComboBox:focus {
                border: 1px solid #2563eb;
            }
            QComboBox QAbstractItemView {
                background-color: #ffffff;
                color: #0f172a;
                selection-background-color: #2563eb;
                selection-color: #ffffff;
                border: 1px solid #cbd5e1;
            }
            QPushButton {
                padding: 6px 14px;
                border: 1px solid #cbd5e1;
                border-radius: 4px;
                background-color: #ffffff;
                color: #1e293b;
            }
            QPushButton:hover {
                background-color: #f1f5f9;
            }
            QPushButton:disabled {
                color: #94a3b8;
                background-color: #f8fafc;
            }
            QPushButton#primaryBtn {
                background-color: #2563eb;
                color: #ffffff;
                border: 1px solid #1d4ed8;
                font-weight: 600;
            }
            QPushButton#primaryBtn:hover {
                background-color: #1d4ed8;
            }
            QPushButton#dangerBtn {
                background-color: #dc2626;
                color: #ffffff;
                border: 1px solid #b91c1c;
                font-weight: 600;
            }
            QPushButton#dangerBtn:hover {
                background-color: #b91c1c;
            }
            QPushButton#dangerBtn:disabled {
                background-color: #fca5a5;
                border: 1px solid #fca5a5;
                color: #ffffff;
            }
            QLabel#statsLabel {
                font-weight: 600;
                color: #0f172a;
            }
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f8fafc;
                color: #0f172a;
                border: 1px solid #d8dee9;
                border-radius: 4px;
                gridline-color: #e2e8f0;
                selection-background-color: #dbeafe;
                selection-color: #0f172a;
            }
            QHeaderView::section {
                background-color: #e2e8f0;
                color: #0f172a;
                font-weight: 600;
                padding: 5px 8px;
                border: none;
                border-right: 1px solid #cbd5e1;
                border-bottom: 1px solid #cbd5e1;
            }
            QPlainTextEdit {
                background-color: #0f172a;
                color: #e2e8f0;
                border: 1px solid #334155;
                border-radius: 4px;
            }
            QStatusBar {
                background-color: #f1f5f9;
                color: #1e293b;
            }
            QProgressBar {
                border: 1px solid #cbd5e1;
                border-radius: 4px;
                background-color: #e2e8f0;
                color: #0f172a;
                text-align: center;
            }
            QProgressBar::chunk {
                background-color: #2563eb;
                border-radius: 3px;
            }
            QMenu {
                background-color: #ffffff;
                color: #0f172a;
                border: 1px solid #cbd5e1;
            }
            QMenu::item:selected {
                background-color: #2563eb;
                color: #ffffff;
            }
            """
        )

    # ---------- Slots & Actions ----------

    def _on_browse(self) -> None:
        initial = self.path_edit.text().strip() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "选择要清理的目标目录", initial)
        if folder:
            self.path_edit.setText(os.path.normpath(folder))

    def _on_open_root(self) -> None:
        target = self.path_edit.text().strip()
        if target and os.path.isdir(target):
            os.startfile(target)
        else:
            QMessageBox.warning(self, "提示", "请先输入一个有效的目录路径。")

    def _on_open_log_dir(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(self.log_dir))

    def _on_preset_changed(self, text: str) -> None:
        preset = PRESETS.get(text)
        if not preset:
            return
        self.dir_filter_cb.setChecked(True)
        self.file_filter_cb.setChecked(True)
        self.dir_pattern_edit.setText(preset["dirs"])
        self.file_pattern_edit.setText(preset["files"])

    def _set_busy(self, busy: bool) -> None:
        self.scan_btn.setEnabled(not busy)
        self.browse_btn.setEnabled(not busy)
        self.path_edit.setEnabled(not busy)
        self.dir_filter_cb.setEnabled(not busy)
        self.file_filter_cb.setEnabled(not busy)
        self.dir_pattern_edit.setEnabled(not busy and self.dir_filter_cb.isChecked())
        self.file_pattern_edit.setEnabled(not busy and self.file_filter_cb.isChecked())
        self.preset_combo.setEnabled(not busy)
        self.calc_dir_size_cb.setEnabled(not busy)
        self.threads_combo.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)
        self.select_all_btn.setEnabled(not busy)
        self.unselect_all_btn.setEnabled(not busy)
        self.invert_btn.setEnabled(not busy)
        if busy:
            self.clean_btn.setEnabled(False)
        else:
            self._update_stats()

    def _on_start_scan(self) -> None:
        root_path = self.path_edit.text().strip()
        if not root_path or not os.path.isdir(root_path):
            QMessageBox.warning(self, "路径无效", "请输入或选择一个存在的文件夹路径。")
            return

        dir_patterns = (
            parse_patterns(self.dir_pattern_edit.text(), is_file=False)
            if self.dir_filter_cb.isChecked()
            else []
        )
        file_patterns = (
            parse_patterns(self.file_pattern_edit.text(), is_file=True)
            if self.file_filter_cb.isChecked()
            else []
        )

        if not dir_patterns and not file_patterns:
            QMessageBox.warning(self, "缺少筛选条件", "请至少启用并填写一个目录或文件筛选规则。")
            return

        config = ScanConfig(
            root_path=os.path.normpath(root_path),
            dir_patterns=dir_patterns,
            file_patterns=file_patterns,
            enable_dir_filter=self.dir_filter_cb.isChecked(),
            enable_file_filter=self.file_filter_cb.isChecked(),
            recursive=self.recursive_cb.isChecked(),
            skip_inside_matched_dir=self.skip_inside_cb.isChecked(),
            case_sensitive=self.case_sensitive_cb.isChecked(),
            calc_dir_size=self.calc_dir_size_cb.isChecked(),
            max_workers=int(self.threads_combo.currentData() or 16),
        )

        self._items.clear()
        self._updating_table = True
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self._updating_table = False

        self._set_busy(True)
        self.progress_bar.setRange(0, 0)  # Indeterminate while scanning
        self.progress_bar.setFormat("正在扫描...")
        self.statusBar().showMessage("正在扫描...")
        self._append_log(
            "INFO",
            f"开始扫描 ({config.max_workers} 线程, 统计目录大小={'开' if config.calc_dir_size else '关'}): "
            f"{config.root_path} | 目录规则: {dir_patterns or '无'} | 文件规则: {file_patterns or '无'}",
        )

        self._scan_worker = ScanWorker(config, self)
        self._scan_worker.items_found.connect(self._on_scan_items_found)
        self._scan_worker.progress.connect(self._on_scan_progress)
        self._scan_worker.finished_scan.connect(self._on_scan_finished)
        self._scan_worker.error.connect(self._on_worker_error)
        self._scan_worker.start()

    def _on_scan_items_found(self, batch: List[ScanItem]) -> None:
        if not batch:
            return
        self._items.extend(batch)
        self._updating_table = True
        start_row = self.table.rowCount()
        self.table.setRowCount(start_row + len(batch))
        for offset, item in enumerate(batch):
            row = start_row + offset
            chk_item = QTableWidgetItem()
            chk_item.setFlags(
                Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
            )
            chk_item.setCheckState(
                Qt.CheckState.Checked if item.checked else Qt.CheckState.Unchecked
            )
            chk_item.setData(Qt.ItemDataRole.UserRole, item)

            type_item = QTableWidgetItem(item.type_label)
            type_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            name_item = QTableWidgetItem(item.name)
            size_item = SizeTableItem(item.size_bytes)
            mtime_item = QTableWidgetItem(item.mtime_str)
            path_item = QTableWidgetItem(item.path)

            self.table.setItem(row, 0, chk_item)
            self.table.setItem(row, 1, type_item)
            self.table.setItem(row, 2, name_item)
            self.table.setItem(row, 3, size_item)
            self.table.setItem(row, 4, mtime_item)
            self.table.setItem(row, 5, path_item)
        self._updating_table = False

    def _on_scan_progress(self, current_dir: str, count: int, scanned_dirs: int) -> None:
        self.statusBar().showMessage(
            f"正在扫描 (已扫 {scanned_dirs} 个目录，{count} 项匹配): {current_dir}"
        )

    def _on_scan_finished(self, items: List[ScanItem]) -> None:
        self.table.setSortingEnabled(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.progress_bar.setFormat("扫描完成 (100%)")
        self._set_busy(False)
        self._update_stats()

        total_size = sum(max(0, it.size_bytes) for it in items)
        has_uncounted = any(it.size_bytes < 0 for it in items)
        size_note = f"{format_size(total_size)}+" if has_uncounted else format_size(total_size)
        self.statusBar().showMessage(
            f"扫描完成：共找到 {len(items)} 项，已知大小 {size_note}"
        )
        self._append_log(
            "INFO",
            f"扫描完成：共匹配 {len(items)} 项，已知大小 {size_note}。请勾选确认后点击“清理选中项”。",
        )
        self._scan_worker = None

    def _on_stop(self) -> None:
        if self._scan_worker and self._scan_worker.isRunning():
            self._scan_worker.cancel()
            self._append_log("WARN", "正在停止扫描...")
        if self._clean_worker and self._clean_worker.isRunning():
            self._clean_worker.cancel()
            self._append_log("WARN", "正在停止清理...")

    def _on_table_item_changed(self, changed_item: QTableWidgetItem) -> None:
        if self._updating_table or changed_item.column() != 0:
            return
        scan_item: Optional[ScanItem] = changed_item.data(Qt.ItemDataRole.UserRole)
        if scan_item is not None:
            scan_item.checked = changed_item.checkState() == Qt.CheckState.Checked
            self._update_stats()

    def _set_all_checked(self, checked: bool) -> None:
        self._updating_table = True
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is not None:
                cell.setCheckState(state)
                scan_item: Optional[ScanItem] = cell.data(Qt.ItemDataRole.UserRole)
                if scan_item is not None:
                    scan_item.checked = checked
        self._updating_table = False
        self._update_stats()

    def _on_invert_selection(self) -> None:
        self._updating_table = True
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is not None:
                new_checked = cell.checkState() != Qt.CheckState.Checked
                cell.setCheckState(
                    Qt.CheckState.Checked if new_checked else Qt.CheckState.Unchecked
                )
                scan_item: Optional[ScanItem] = cell.data(Qt.ItemDataRole.UserRole)
                if scan_item is not None:
                    scan_item.checked = new_checked
        self._updating_table = False
        self._update_stats()

    def _update_stats(self) -> None:
        total = len(self._items)
        selected = [it for it in self._items if it.checked]
        sel_size = sum(max(0, it.size_bytes) for it in selected)
        has_uncounted = any(it.size_bytes < 0 for it in selected)
        size_str = f"{format_size(sel_size)}+" if has_uncounted else format_size(sel_size)
        self.stats_label.setText(
            f"已选 {len(selected)} / {total} 项，预计释放 {size_str}"
        )
        is_running = (
            (self._scan_worker is not None and self._scan_worker.isRunning())
            or (self._clean_worker is not None and self._clean_worker.isRunning())
        )
        self.clean_btn.setEnabled((not is_running) and len(selected) > 0)

    def _on_start_clean(self) -> None:
        selected = [it for it in self._items if it.checked]
        if not selected:
            QMessageBox.information(self, "提示", "当前没有勾选任何要清理的项目。")
            return

        dir_count = sum(1 for it in selected if it.item_type == ItemType.DIR)
        file_count = sum(1 for it in selected if it.item_type == ItemType.FILE)
        total_size = sum(max(0, it.size_bytes) for it in selected)
        has_uncounted = any(it.size_bytes < 0 for it in selected)
        size_str = f"{format_size(total_size)}+（部分目录未统计大小）" if has_uncounted else format_size(total_size)
        delete_mode: DeleteMode = self.delete_mode_combo.currentData()

        mode_desc = (
            "移入 Windows 回收站（可从回收站恢复）"
            if delete_mode == DeleteMode.RECYCLE_BIN
            else "永久删除（不可恢复，请务必确认！）"
        )

        msg = (
            f"即将清理以下已勾选内容：\n\n"
            f"• 目录数量: {dir_count} 个\n"
            f"• 文件数量: {file_count} 个\n"
            f"• 预计释放: {size_str}\n"
            f"• 删除方式: {mode_desc}\n\n"
            f"确认开始清理吗？"
        )
        reply = QMessageBox.question(
            self,
            "确认清理",
            msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        dir_patterns = (
            parse_patterns(self.dir_pattern_edit.text(), is_file=False)
            if self.dir_filter_cb.isChecked()
            else []
        )
        file_patterns = (
            parse_patterns(self.file_pattern_edit.text(), is_file=True)
            if self.file_filter_cb.isChecked()
            else []
        )

        self._set_busy(True)
        self.progress_bar.setRange(0, len(selected))
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%v / %m (%p%)")
        self.statusBar().showMessage("正在清理...")

        self._clean_worker = CleanWorker(
            items=selected,
            root_path=os.path.normpath(self.path_edit.text().strip()),
            delete_mode=delete_mode,
            dir_patterns=dir_patterns,
            file_patterns=file_patterns,
            log_dir=str(self.log_dir),
            parent=self,
        )
        self._clean_worker.log_line.connect(self._append_log)
        self._clean_worker.progress.connect(self._on_clean_progress)
        self._clean_worker.finished_clean.connect(self._on_clean_finished)
        self._clean_worker.error.connect(self._on_worker_error)
        self._clean_worker.start()

    def _on_clean_progress(self, current: int, total: int, path: str) -> None:
        self.progress_bar.setValue(current)
        self.statusBar().showMessage(f"正在清理 ({current}/{total}): {path}")

    def _on_clean_finished(self, summary: CleanSummary) -> None:
        # Remove successfully deleted or skipped-as-gone items from the table
        removed_paths = {
            r.item.path for r in summary.records if r.status in ("SUCCESS", "SKIPPED")
        }
        self._items = [it for it in self._items if it.path not in removed_paths]

        self._updating_table = True
        self.table.setSortingEnabled(False)
        for row in range(self.table.rowCount() - 1, -1, -1):
            cell = self.table.item(row, 0)
            if cell is not None:
                scan_item: Optional[ScanItem] = cell.data(Qt.ItemDataRole.UserRole)
                if scan_item is not None and scan_item.path in removed_paths:
                    self.table.removeRow(row)
        self.table.setSortingEnabled(True)
        self._updating_table = False

        self.progress_bar.setValue(self.progress_bar.maximum())
        self._set_busy(False)
        self._update_stats()
        self.statusBar().showMessage(
            f"清理完成：成功 {summary.succeeded}，失败 {summary.failed}，跳过 {summary.skipped}，"
            f"释放 {format_size(summary.freed_bytes)}"
        )

        QMessageBox.information(
            self,
            "清理完成",
            f"清理已完成！\n\n"
            f"• 成功: {summary.succeeded} 项\n"
            f"• 失败: {summary.failed} 项\n"
            f"• 跳过: {summary.skipped} 项\n"
            f"• 释放空间: {format_size(summary.freed_bytes)}\n"
            f"• 耗时: {summary.elapsed_seconds:.2f} 秒\n\n"
            f"详细日志已保存至:\n{summary.log_file}",
        )
        self._clean_worker = None

    def _on_worker_error(self, message: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._set_busy(False)
        self._append_log("ERROR", f"操作出错: {message}")
        QMessageBox.critical(self, "错误", message)
        self._scan_worker = None
        self._clean_worker = None

    def _on_table_context_menu(self, pos) -> None:
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        cell = self.table.item(row, 0)
        if cell is None:
            return
        scan_item: Optional[ScanItem] = cell.data(Qt.ItemDataRole.UserRole)
        if scan_item is None:
            return

        menu = QMenu(self)
        open_action = QAction("在资源管理器中定位", self)
        open_action.triggered.connect(lambda: self._reveal_in_explorer(scan_item.path))
        menu.addAction(open_action)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _reveal_in_explorer(self, path: str) -> None:
        if os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    def _append_log(self, level: str, message: str) -> None:
        color_map = {
            "INFO": "#cbd5e1",
            "OK": "#4ade80",
            "SKIP": "#facc15",
            "WARN": "#fb923c",
            "ERROR": "#f87171",
            "SUMMARY": "#38bdf8",
        }
        color = color_map.get(level, "#e2e8f0")
        escaped = html.escape(message)
        self.log_view.appendHtml(f'<span style="color:{color};">{escaped}</span>')
