from __future__ import annotations

import html
import os
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..cleaner import export_items_to_csv
from ..logger import list_log_history
from ..models import (
    CleanSummary,
    DeleteMode,
    ItemType,
    Preset,
    ScanConfig,
    ScanItem,
    format_size,
)
from ..presets import PresetManager
from ..scanner import (
    parse_exclude_patterns,
    parse_patterns,
    summarize_by_extension,
)
from ..updater import ReleaseInfo, get_running_exe_path, launch_updater_script
from ..version import APP_VERSION
from .workers import (
    CleanWorker,
    DirSizeWorker,
    ScanWorker,
    UpdateCheckWorker,
    UpdateDownloadWorker,
)


REPO_URL = "https://github.com/Zylvia-lin/File-Clean"
ISSUES_URL = "https://github.com/Zylvia-lin/File-Clean/issues"


def _create_star_icon(size: int = 16, fill_color: str = "#f59e0b", stroke_color: str = "#d97706") -> QIcon:
    """Create a crisp vector 5-point star QIcon."""
    import math

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    cx, cy = size / 2.0, size / 2.0
    r_outer = size * 0.44
    r_inner = size * 0.20
    points = []
    for i in range(10):
        angle = math.radians(-90 + i * 36)
        r = r_outer if i % 2 == 0 else r_inner
        points.append(QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle)))

    painter.setBrush(QColor(fill_color))
    painter.setPen(QPen(QColor(stroke_color), 1.0))
    painter.drawPolygon(QPolygonF(points))
    painter.end()
    return QIcon(pixmap)


class AboutSponsorDialog(QDialog):
    """About & Sponsor dialog displaying repository link and donation QR codes."""

    def __init__(self, resource_resolver, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._resolve = resource_resolver
        self.setWindowTitle("关于与赞助支持")
        self.setMinimumWidth(520)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        # Header: icon + title + subtitle
        header = QHBoxLayout()
        header.setSpacing(12)
        icon_label = QLabel()
        icon_path = self._resolve("assets/app.png")
        if not icon_path.exists():
            icon_path = self._resolve("assets/app.ico")
        if icon_path.exists():
            pix = QPixmap(str(icon_path)).scaled(
                52, 52, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            icon_label.setPixmap(pix)
            icon_label.setFixedSize(56, 56)
            header.addWidget(icon_label)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_label = QLabel(f"文件清理工具 (File-Clean {APP_VERSION})")
        title_label.setStyleSheet("font-size: 16px; font-weight: 700; color: #0f172a;")
        sub_label = QLabel("免费开源的 CG/VFX 缓存与通用文件批量清理工具")
        sub_label.setStyleSheet("color: #475569; font-size: 12px;")
        title_box.addWidget(title_label)
        title_box.addWidget(sub_label)
        header.addLayout(title_box, 1)
        layout.addLayout(header)

        # Repo link card
        repo_frame = QFrame()
        repo_frame.setObjectName("repoCard")
        repo_frame.setStyleSheet(
            "QFrame#repoCard { background-color: #ffffff; border: 1px solid #d8dee9; border-radius: 6px; }"
        )
        repo_layout = QHBoxLayout(repo_frame)
        repo_layout.setContentsMargins(14, 10, 12, 10)
        repo_layout.setSpacing(10)

        repo_label = QLabel(
            f'GitHub 仓库： <a href="{REPO_URL}" style="color: #2563eb; text-decoration: none;">{REPO_URL}</a>'
        )
        repo_label.setOpenExternalLinks(True)
        repo_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        repo_label.setStyleSheet("border: none; background: transparent; color: #334155;")

        star_btn = QPushButton("Star")
        star_btn.setIcon(_create_star_icon(16))
        star_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        star_btn.setToolTip("前往 GitHub 为本项目点亮 Star")
        star_btn.setStyleSheet(
            "QPushButton { background-color: #fffbeb; color: #b45309; border: 1px solid #fcd34d; "
            "border-radius: 5px; padding: 5px 14px; font-weight: 600; }"
            "QPushButton:hover { background-color: #fef3c7; border-color: #f59e0b; }"
        )
        star_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(REPO_URL)))

        repo_layout.addWidget(repo_label, 1)
        repo_layout.addWidget(star_btn)
        layout.addWidget(repo_frame)

        # Free & Sponsor message
        msg_label = QLabel(
            "本软件完全免费、开源，无广告、无任何功能限制。\n"
            "如果它确实帮到了你、为你节省了时间，欢迎给仓库点个 Star，\n"
            "或扫描下方二维码请作者喝杯咖啡，感谢你的支持！"
        )
        msg_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg_label.setWordWrap(True)
        msg_label.setStyleSheet(
            "background-color: #eff6ff; color: #1e3a8a; border: 1px solid #bfdbfe; "
            "border-radius: 6px; padding: 10px 14px; line-height: 1.5;"
        )
        layout.addWidget(msg_label)

        # QR Codes row
        qr_row = QHBoxLayout()
        qr_row.setSpacing(16)
        qr_row.addWidget(self._build_qr_card("微信赞赏", "assets/donate_wechat.png", "#16a34a"))
        qr_row.addWidget(self._build_qr_card("支付宝赞赏", "assets/donate_alipay.png", "#0284c7"))
        layout.addLayout(qr_row)

        # Footer: Issue feedback link + close button
        footer = QHBoxLayout()
        issue_btn = QPushButton("问题反馈 / 提交 Issue")
        issue_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        issue_btn.setToolTip(f"遇到 Bug 或有功能建议？前往 GitHub Issues 反馈: {ISSUES_URL}")
        issue_btn.setStyleSheet(
            "QPushButton { border: none; background: transparent; color: #2563eb; padding: 4px 2px; font-weight: 500; }"
            "QPushButton:hover { text-decoration: underline; color: #1d4ed8; }"
        )
        issue_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(ISSUES_URL)))
        footer.addWidget(issue_btn)
        footer.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setFixedWidth(90)
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

    def _build_qr_card(self, title: str, rel_path: str, accent_color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background-color: #ffffff; border: 1px solid #d8dee9; border-radius: 8px; }"
        )
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(14, 12, 14, 12)
        vbox.setSpacing(8)
        vbox.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title_lbl = QLabel(title)
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_lbl.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {accent_color}; border: none;")
        vbox.addWidget(title_lbl)

        img_lbl = QLabel()
        img_lbl.setFixedSize(188, 188)
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr_path = self._resolve(rel_path)
        if qr_path.exists():
            pix = QPixmap(str(qr_path)).scaled(
                184, 184, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            img_lbl.setPixmap(pix)
            img_lbl.setStyleSheet("border: none; background-color: #ffffff;")
        else:
            img_lbl.setText(f"暂未放置二维码\n请将图片放到:\n{rel_path}")
            img_lbl.setWordWrap(True)
            img_lbl.setStyleSheet(
                "border: 1px dashed #cbd5e1; border-radius: 6px; "
                "color: #94a3b8; font-size: 11px; padding: 8px; background-color: #f8fafc;"
            )
        vbox.addWidget(img_lbl)
        return card

    def _on_copy_repo(self) -> None:
        QApplication.clipboard().setText(REPO_URL)
        QMessageBox.information(self, "已复制", f"仓库地址已复制到剪贴板：\n{REPO_URL}")


class UpdateDialog(QDialog):
    """Dialog showing available GitHub Release update and handling download/restart."""

    def __init__(self, release: ReleaseInfo, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._release = release
        self._dl_worker: Optional[UpdateDownloadWorker] = None
        self.setWindowTitle(f"发现新版本 {release.tag_name}")
        self.setMinimumWidth(500)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        title = QLabel(f"发现新版本：{APP_VERSION}  →  {self._release.tag_name}")
        title.setStyleSheet("font-size: 15px; font-weight: 700; color: #0f172a;")
        layout.addWidget(title)

        size_hint = f"（安装包大小：{format_size(self._release.asset_size)}）" if self._release.asset_size else ""
        sub = QLabel(f"发布标题：{self._release.name} {size_hint}")
        sub.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(sub)

        notes = QPlainTextEdit()
        notes.setReadOnly(True)
        notes.setMaximumHeight(170)
        notes.setPlainText(self._release.body or "本次更新未提供详细说明，可点击“前往发布页”查看。")
        notes.setStyleSheet(
            "QPlainTextEdit { background-color: #f8fafc; color: #1e293b; "
            "border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px; }"
        )
        layout.addWidget(notes)

        self.dl_status_label = QLabel("")
        self.dl_status_label.setStyleSheet("color: #334155; font-size: 12px;")
        self.dl_status_label.setVisible(False)
        layout.addWidget(self.dl_status_label)

        self.dl_progress = QProgressBar()
        self.dl_progress.setRange(0, 100)
        self.dl_progress.setValue(0)
        self.dl_progress.setVisible(False)
        layout.addWidget(self.dl_progress)

        btn_row = QHBoxLayout()
        page_btn = QPushButton("前往发布页")
        page_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self._release.html_url)))
        btn_row.addWidget(page_btn)
        btn_row.addStretch(1)

        self.later_btn = QPushButton("稍后提醒")
        self.later_btn.clicked.connect(self._on_cancel_or_close)
        btn_row.addWidget(self.later_btn)

        self.update_btn = QPushButton("立即更新")
        self.update_btn.setObjectName("primaryBtn")
        self.update_btn.setEnabled(bool(self._release.download_url))
        if not self._release.download_url:
            self.update_btn.setToolTip("该版本未附带 .exe 文件，请点击“前往发布页”手动下载")
        self.update_btn.clicked.connect(self._on_start_download)
        btn_row.addWidget(self.update_btn)
        layout.addLayout(btn_row)

    def _on_start_download(self) -> None:
        self.update_btn.setEnabled(False)
        self.later_btn.setText("取消下载")
        self.dl_status_label.setVisible(True)
        self.dl_status_label.setText("正在连接 GitHub 下载更新包...")
        self.dl_progress.setVisible(True)
        self.dl_progress.setRange(0, 0)

        self._dl_worker = UpdateDownloadWorker(self._release, self)
        self._dl_worker.progress.connect(self._on_download_progress)
        self._dl_worker.finished_download.connect(self._on_download_finished)
        self._dl_worker.error.connect(self._on_download_error)
        self._dl_worker.start()

    def _on_download_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            pct = int(downloaded * 100 / total)
            self.dl_progress.setRange(0, 100)
            self.dl_progress.setValue(min(pct, 100))
            self.dl_status_label.setText(
                f"正在下载：{format_size(downloaded)} / {format_size(total)} ({pct}%)"
            )
        else:
            self.dl_status_label.setText(f"正在下载：{format_size(downloaded)}")

    def _on_download_finished(self, file_path: str) -> None:
        self._dl_worker = None
        new_exe = Path(file_path)
        current_exe = get_running_exe_path()
        if current_exe is not None:
            self.dl_status_label.setText("下载完成，正在自动替换并重启新版本...")
            try:
                launch_updater_script(new_exe, current_exe)
                self.accept()
                QApplication.quit()
                QTimer.singleShot(150, lambda: os._exit(0))
            except Exception as exc:
                QMessageBox.warning(self, "自动替换失败", f"请手动运行已下载的新版本：\n{new_exe}\n\n原因：{exc}")
                os.startfile(str(new_exe.parent))
                self.accept()
        else:
            self.dl_status_label.setText(f"下载完成（源码运行模式）：{new_exe}")
            reply = QMessageBox.question(
                self,
                "下载完成",
                f"新版程序已下载至：\n{new_exe}\n\n当前为源码运行模式，是否立即打开所在目录？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                os.startfile(str(new_exe.parent))
            self.accept()

    def _on_download_error(self, message: str) -> None:
        self._dl_worker = None
        self.update_btn.setEnabled(True)
        self.later_btn.setText("关闭")
        self.dl_progress.setRange(0, 100)
        self.dl_progress.setValue(0)
        self.dl_status_label.setText(f"下载失败：{message}")
        if "已取消" not in message:
            QMessageBox.warning(self, "更新下载失败", f"{message}\n\n你也可以点击“前往发布页”通过浏览器下载。")

    def _on_cancel_or_close(self) -> None:
        if self._dl_worker is not None and self._dl_worker.isRunning():
            self._dl_worker.cancel()
            self._dl_worker.wait(2000)
        self.reject()


class SizeTableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts numerically by raw byte size."""

    def __init__(self, size_bytes: int) -> None:
        super().__init__(format_size(size_bytes))
        self.size_bytes = size_bytes
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def update_size(self, size_bytes: int) -> None:
        self.size_bytes = size_bytes
        self.setText(format_size(size_bytes))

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
        self.preset_manager = PresetManager(self.base_dir / "presets.json")

        self._items: List[ScanItem] = []
        self._path_to_size_item: Dict[str, SizeTableItem] = {}
        self._scan_worker: Optional[ScanWorker] = None
        self._dir_size_worker: Optional[DirSizeWorker] = None
        self._clean_worker: Optional[CleanWorker] = None
        self._update_worker: Optional[UpdateCheckWorker] = None
        self._updating_table = False

        self.setAcceptDrops(True)
        self.setWindowTitle(f"文件清理工具 {APP_VERSION}")
        self.resize(1240, 840)
        self._build_ui()
        self._apply_styles()
        self._refresh_preset_combo()
        self._refresh_history_table()
        self._append_log(
            "INFO",
            "工具已就绪。支持拖入多个文件夹、设置白名单/时间/体积/版本保留规则，点击“开始扫描”。",
        )
        QTimer.singleShot(0, self._on_open_about_sponsor)
        QTimer.singleShot(1500, lambda: self._start_update_check(manual=False))

    # ---------- Drag & Drop & Window Close ----------

    def closeEvent(self, event) -> None:
        for worker in (self._scan_worker, self._dir_size_worker, self._clean_worker):
            if worker is not None and worker.isRunning():
                worker.cancel()
                worker.wait(3000)
        super().closeEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        dirs: List[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local and os.path.isdir(local):
                dirs.append(os.path.normpath(local))
        if dirs:
            self._append_root_paths(dirs)

    def _get_root_paths(self) -> List[str]:
        raw = self.path_edit.text().strip()
        if not raw:
            return []
        parts = [os.path.normpath(p.strip()) for p in raw.split(";") if p.strip()]
        result: List[str] = []
        seen = set()
        for p in parts:
            if p.lower() not in seen:
                seen.add(p.lower())
                result.append(p)
        return result

    def _append_root_paths(self, new_paths: List[str]) -> None:
        existing = self._get_root_paths()
        seen = {p.lower() for p in existing}
        for p in new_paths:
            norm = os.path.normpath(p)
            if norm.lower() not in seen:
                existing.append(norm)
                seen.add(norm.lower())
        self.path_edit.setText(" ; ".join(existing))

    # ---------- UI Construction ----------

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(12, 10, 12, 8)
        root_layout.setSpacing(8)

        # 1. Target Path Group (Multi-root supported)
        path_group = QGroupBox("目标路径（支持多目录，用分号 ; 分隔，或直接拖入多个文件夹）")
        path_layout = QHBoxLayout(path_group)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("例如: D:\\Projects\\Shot01 ; Z:\\NAS\\Shot02")
        self.browse_btn = QPushButton("选择目录...")
        self.browse_btn.clicked.connect(self._on_browse)
        self.add_path_btn = QPushButton("追加目录...")
        self.add_path_btn.clicked.connect(self._on_add_path)
        self.open_root_btn = QPushButton("打开目录")
        self.open_root_btn.clicked.connect(self._on_open_root)
        path_layout.addWidget(self.path_edit, 1)
        path_layout.addWidget(self.browse_btn)
        path_layout.addWidget(self.add_path_btn)
        path_layout.addWidget(self.open_root_btn)
        root_layout.addWidget(path_group)

        # 2. Filter Rules & Protection Group
        filter_group = QGroupBox("筛选与保护规则（多个条件用逗号、分号或换行分隔，支持 * 和 ? 通配符）")
        filter_grid = QGridLayout(filter_group)
        filter_grid.setVerticalSpacing(6)
        filter_grid.setHorizontalSpacing(8)

        # Row 0: Presets
        filter_grid.addWidget(QLabel("快捷预设:"), 0, 0)
        preset_bar = QHBoxLayout()
        self.preset_combo = QComboBox()
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        self.save_preset_btn = QPushButton("保存预设")
        self.save_preset_btn.clicked.connect(self._on_save_preset)
        self.del_preset_btn = QPushButton("删除预设")
        self.del_preset_btn.clicked.connect(self._on_delete_preset)
        self.import_preset_btn = QPushButton("导入")
        self.import_preset_btn.clicked.connect(self._on_import_presets)
        self.export_preset_btn = QPushButton("导出")
        self.export_preset_btn.clicked.connect(self._on_export_presets)
        preset_bar.addWidget(self.preset_combo, 1)
        preset_bar.addWidget(self.save_preset_btn)
        preset_bar.addWidget(self.del_preset_btn)
        preset_bar.addWidget(self.import_preset_btn)
        preset_bar.addWidget(self.export_preset_btn)
        filter_grid.addLayout(preset_bar, 0, 1, 1, 3)

        # Row 1: Dir filter
        self.dir_filter_cb = QCheckBox("按目录名称筛选:")
        self.dir_filter_cb.setChecked(True)
        self.dir_pattern_edit = QLineEdit("geo, abc, cache")
        self.dir_pattern_edit.setPlaceholderText("例如: geo, abc, cache, *tmp*, __pycache__")
        self.dir_filter_cb.toggled.connect(self.dir_pattern_edit.setEnabled)
        filter_grid.addWidget(self.dir_filter_cb, 1, 0)
        filter_grid.addWidget(self.dir_pattern_edit, 1, 1, 1, 3)

        # Row 2: File filter
        self.file_filter_cb = QCheckBox("按文件格式筛选:")
        self.file_filter_cb.setChecked(True)
        self.file_pattern_edit = QLineEdit(".abc, .bgeo, .bgeo.sc, .geo")
        self.file_pattern_edit.setPlaceholderText("例如: .abc, .bgeo.sc, .geo, .vdb, *.tmp, *.log")
        self.file_filter_cb.toggled.connect(self.file_pattern_edit.setEnabled)
        filter_grid.addWidget(self.file_filter_cb, 2, 0)
        filter_grid.addWidget(self.file_pattern_edit, 2, 1, 1, 3)

        # Row 3: Exclude / Whitelist
        filter_grid.addWidget(QLabel("排除/白名单(保护):"), 3, 0)
        self.exclude_pattern_edit = QLineEdit("*_final*, *publish*, *master*, *.hip, *.nk")
        self.exclude_pattern_edit.setPlaceholderText("永不删除的目录或文件，例如: *_final*, *publish*, *.hip, *.nk")
        filter_grid.addWidget(self.exclude_pattern_edit, 3, 1, 1, 3)

        # Row 4: Advanced numeric filters (Age, Size, Version retention)
        adv_layout = QHBoxLayout()
        adv_layout.addWidget(QLabel("修改超过(天):"))
        self.age_days_spin = QDoubleSpinBox()
        self.age_days_spin.setRange(0.0, 3650.0)
        self.age_days_spin.setDecimals(1)
        self.age_days_spin.setSingleStep(1.0)
        self.age_days_spin.setSpecialValueText("不限")
        self.age_days_spin.setFixedWidth(85)
        adv_layout.addWidget(self.age_days_spin)

        adv_layout.addSpacing(12)
        adv_layout.addWidget(QLabel("最小体积(MB):"))
        self.min_size_spin = QDoubleSpinBox()
        self.min_size_spin.setRange(0.0, 1048576.0)
        self.min_size_spin.setDecimals(1)
        self.min_size_spin.setSingleStep(50.0)
        self.min_size_spin.setSpecialValueText("不限")
        self.min_size_spin.setFixedWidth(95)
        adv_layout.addWidget(self.min_size_spin)

        adv_layout.addSpacing(12)
        adv_layout.addWidget(QLabel("保留最新版本数:"))
        self.keep_versions_spin = QSpinBox()
        self.keep_versions_spin.setRange(0, 100)
        self.keep_versions_spin.setSpecialValueText("不启用")
        self.keep_versions_spin.setToolTip("自动识别同目录下 v001/v002/ver01 命名，保护最新 N 个版本不被清理")
        self.keep_versions_spin.setFixedWidth(85)
        adv_layout.addWidget(self.keep_versions_spin)

        adv_layout.addSpacing(16)
        self.recursive_cb = QCheckBox("递归子目录")
        self.recursive_cb.setChecked(True)
        self.skip_inside_cb = QCheckBox("跳过已匹配目录内部")
        self.skip_inside_cb.setChecked(True)
        self.async_dir_size_cb = QCheckBox("扫描后异步统计目录大小")
        self.async_dir_size_cb.setChecked(False)
        self.case_sensitive_cb = QCheckBox("区分大小写")
        self.case_sensitive_cb.setChecked(False)

        adv_layout.addWidget(self.recursive_cb)
        adv_layout.addWidget(self.skip_inside_cb)
        adv_layout.addWidget(self.async_dir_size_cb)
        adv_layout.addWidget(self.case_sensitive_cb)
        adv_layout.addStretch(1)
        filter_grid.addLayout(adv_layout, 4, 0, 1, 4)

        # Row 5: Threads, Delete Mode, Quarantine Path
        perf_layout = QHBoxLayout()
        perf_layout.addWidget(QLabel("并发线程:"))
        self.threads_combo = QComboBox()
        for n in (4, 8, 16, 32):
            self.threads_combo.addItem(f"{n} 线程" + ("（推荐）" if n == 16 else ""), n)
        self.threads_combo.setCurrentIndex(2)
        perf_layout.addWidget(self.threads_combo)

        perf_layout.addSpacing(12)
        perf_layout.addWidget(QLabel("清理方式:"))
        self.delete_mode_combo = QComboBox()
        self.delete_mode_combo.addItem("移入回收站（本地盘推荐）", DeleteMode.RECYCLE_BIN)
        self.delete_mode_combo.addItem("移入隔离区（NAS/网络盘推荐）", DeleteMode.QUARANTINE)
        self.delete_mode_combo.addItem("永久删除（不可恢复）", DeleteMode.PERMANENT)
        self.delete_mode_combo.currentIndexChanged.connect(self._on_delete_mode_changed)
        perf_layout.addWidget(self.delete_mode_combo)

        perf_layout.addSpacing(12)
        self.quarantine_label = QLabel("隔离目录:")
        self.quarantine_edit = QLineEdit(str(self.base_dir / "_quarantine"))
        self.quarantine_browse_btn = QPushButton("选择...")
        self.quarantine_browse_btn.clicked.connect(self._on_browse_quarantine)
        perf_layout.addWidget(self.quarantine_label)
        perf_layout.addWidget(self.quarantine_edit, 1)
        perf_layout.addWidget(self.quarantine_browse_btn)
        filter_grid.addLayout(perf_layout, 5, 0, 1, 4)
        self._on_delete_mode_changed()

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

        self.calc_sizes_btn = QPushButton("计算目录大小")
        self.calc_sizes_btn.setEnabled(False)
        self.calc_sizes_btn.clicked.connect(self._on_start_async_dir_size)

        self.export_csv_btn = QPushButton("导出清单 (CSV)")
        self.export_csv_btn.setEnabled(False)
        self.export_csv_btn.clicked.connect(self._on_export_csv)

        self.retry_failed_btn = QPushButton("重试失败项")
        self.retry_failed_btn.setEnabled(False)
        self.retry_failed_btn.clicked.connect(self._on_retry_failed)

        self.clean_btn = QPushButton("清理选中项")
        self.clean_btn.setObjectName("dangerBtn")
        self.clean_btn.setEnabled(False)
        self.clean_btn.clicked.connect(self._on_start_clean)

        self.stats_label = QLabel("已选 0 / 0 项，预计释放 0 B")
        self.stats_label.setObjectName("statsLabel")

        action_bar.addWidget(self.scan_btn)
        action_bar.addWidget(self.stop_btn)
        action_bar.addSpacing(8)
        action_bar.addWidget(self.select_all_btn)
        action_bar.addWidget(self.unselect_all_btn)
        action_bar.addWidget(self.invert_btn)
        action_bar.addSpacing(8)
        action_bar.addWidget(self.calc_sizes_btn)
        action_bar.addWidget(self.export_csv_btn)
        action_bar.addWidget(self.retry_failed_btn)
        action_bar.addStretch(1)
        action_bar.addWidget(self.stats_label)
        action_bar.addSpacing(8)
        action_bar.addWidget(self.clean_btn)
        root_layout.addLayout(action_bar)

        # 4. Splitter: Results Table (+ Search & Group Summary) + Bottom Tabs (Log & History)
        splitter = QSplitter(Qt.Orientation.Vertical)

        results_container = QWidget()
        results_layout = QVBoxLayout(results_container)
        results_layout.setContentsMargins(0, 0, 0, 0)
        results_layout.setSpacing(6)

        search_bar = QHBoxLayout()
        search_bar.addWidget(QLabel("结果过滤:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("输入名称或路径关键词实时筛选当前结果...")
        self.search_edit.textChanged.connect(self._on_search_changed)
        self.group_summary_label = QLabel("分组统计: -")
        self.group_summary_label.setStyleSheet("color: #475569;")
        search_bar.addWidget(self.search_edit, 1)
        search_bar.addSpacing(12)
        search_bar.addWidget(self.group_summary_label, 2)
        results_layout.addLayout(search_bar)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["勾选", "类型", "名称", "大小", "修改时间", "状态", "完整路径"]
        )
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
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(2, 220)
        results_layout.addWidget(self.table, 1)
        splitter.addWidget(results_container)

        # Bottom Tabs: Live Log + History
        self.bottom_tabs = QTabWidget()

        # Tab 1: Live Log
        log_container = QFrame()
        log_layout = QVBoxLayout(log_container)
        log_layout.setContentsMargins(6, 6, 6, 6)
        log_layout.setSpacing(6)

        log_header = QHBoxLayout()
        log_header.addWidget(QLabel("实时清理日志"))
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
        self.bottom_tabs.addTab(log_container, "实时日志")

        # Tab 2: History
        hist_container = QFrame()
        hist_layout = QVBoxLayout(hist_container)
        hist_layout.setContentsMargins(6, 6, 6, 6)
        hist_layout.setSpacing(6)

        hist_header = QHBoxLayout()
        self.hist_summary_label = QLabel("历史统计: 共 0 次清理，累计释放 0 B")
        self.hist_summary_label.setStyleSheet("font-weight: 600;")
        self.refresh_hist_btn = QPushButton("刷新历史")
        self.refresh_hist_btn.clicked.connect(self._refresh_history_table)
        hist_header.addWidget(self.hist_summary_label)
        hist_header.addStretch(1)
        hist_header.addWidget(self.refresh_hist_btn)
        hist_layout.addLayout(hist_header)

        self.hist_table = QTableWidget(0, 7)
        self.hist_table.setHorizontalHeaderLabels(
            ["时间", "清理方式", "成功", "失败", "跳过", "释放空间", "目标路径"]
        )
        self.hist_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.hist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.hist_table.setAlternatingRowColors(True)
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.cellDoubleClicked.connect(self._on_history_double_clicked)
        h_header = self.hist_table.horizontalHeader()
        for col in range(6):
            h_header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        h_header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        hist_layout.addWidget(self.hist_table)
        self.bottom_tabs.addTab(hist_container, "历史记录")

        splitter.addWidget(self.bottom_tabs)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        root_layout.addWidget(splitter, 1)

        # 5. Status & Progress Bar + Repo & Sponsor links
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumHeight(16)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setValue(0)
        self.statusBar().addPermanentWidget(self.progress_bar, 1)

        self.check_update_btn = QPushButton("检查更新")
        self.check_update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_update_btn.setToolTip(f"当前版本 {APP_VERSION}，点击检查 GitHub Releases 新版本")
        self.check_update_btn.setStyleSheet(
            "QPushButton { border: none; background: transparent; color: #475569; padding: 2px 8px; font-weight: 500; }"
            "QPushButton:hover { text-decoration: underline; color: #0f172a; }"
        )
        self.check_update_btn.clicked.connect(lambda: self._start_update_check(manual=True))
        self.statusBar().addPermanentWidget(self.check_update_btn)

        self.repo_btn = QPushButton("GitHub 仓库")
        self.repo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.repo_btn.setToolTip(f"访问开源仓库: {REPO_URL}")
        self.repo_btn.setStyleSheet(
            "QPushButton { border: none; background: transparent; color: #2563eb; padding: 2px 8px; font-weight: 500; }"
            "QPushButton:hover { text-decoration: underline; color: #1d4ed8; }"
        )
        self.repo_btn.clicked.connect(self._on_open_repo)
        self.statusBar().addPermanentWidget(self.repo_btn)

        self.sponsor_btn = QPushButton("赞助 / 关于")
        self.sponsor_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sponsor_btn.setToolTip("本软件完全免费开源，点击查看仓库地址与赞赏二维码")
        self.sponsor_btn.setStyleSheet(
            "QPushButton { border: 1px solid #bfdbfe; background: #eff6ff; color: #1d4ed8; "
            "border-radius: 4px; padding: 2px 10px; font-weight: 600; }"
            "QPushButton:hover { background: #dbeafe; }"
        )
        self.sponsor_btn.clicked.connect(self._on_open_about_sponsor)
        self.statusBar().addPermanentWidget(self.sponsor_btn)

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
            QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
                padding: 4px 8px;
                border: 1px solid #cbd5e1;
                border-radius: 4px;
                background-color: #ffffff;
                color: #0f172a;
                selection-background-color: #2563eb;
                selection-color: #ffffff;
            }
            QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
                background-color: #f1f5f9;
                color: #94a3b8;
            }
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
                border: 1px solid #2563eb;
            }
            QPushButton {
                padding: 5px 12px;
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
            """
        )

    # ---------- Preset Slots ----------

    def _refresh_preset_combo(self, select_name: str = "") -> None:
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem("自定义（手动输入）")
        for p in self.preset_manager.all_presets():
            self.preset_combo.addItem(p.name)
        if select_name:
            idx = self.preset_combo.findText(select_name)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)

    def _on_preset_changed(self, text: str) -> None:
        preset = self.preset_manager.get(text)
        if not preset:
            return
        self.dir_filter_cb.setChecked(bool(preset.dirs.strip()))
        self.file_filter_cb.setChecked(bool(preset.files.strip()))
        self.dir_pattern_edit.setText(preset.dirs)
        self.file_pattern_edit.setText(preset.files)
        self.exclude_pattern_edit.setText(preset.excludes)
        self.age_days_spin.setValue(preset.min_age_days)
        self.min_size_spin.setValue(preset.min_size_mb)
        self.keep_versions_spin.setValue(preset.keep_latest_versions)

    def _on_save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "保存预设", "请输入预设名称:")
        if not ok or not name.strip():
            return
        preset = Preset(
            name=name.strip(),
            dirs=self.dir_pattern_edit.text().strip() if self.dir_filter_cb.isChecked() else "",
            files=self.file_pattern_edit.text().strip() if self.file_filter_cb.isChecked() else "",
            excludes=self.exclude_pattern_edit.text().strip(),
            min_age_days=self.age_days_spin.value(),
            min_size_mb=self.min_size_spin.value(),
            keep_latest_versions=self.keep_versions_spin.value(),
            builtin=False,
        )
        self.preset_manager.upsert_custom(preset)
        self._refresh_preset_combo(select_name=preset.name)
        self._append_log("INFO", f"已保存自定义预设: {preset.name}")

    def _on_delete_preset(self) -> None:
        name = self.preset_combo.currentText()
        if self.preset_manager.delete_custom(name):
            self._refresh_preset_combo()
            self._append_log("INFO", f"已删除自定义预设: {name}")
        else:
            QMessageBox.information(self, "提示", "仅支持删除用户自定义预设（内置预设不可删除）。")

    def _on_import_presets(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入预设 JSON", str(self.base_dir), "JSON 文件 (*.json)"
        )
        if not path:
            return
        try:
            count = self.preset_manager.import_from(path)
            self._refresh_preset_combo()
            QMessageBox.information(self, "导入成功", f"成功导入 {count} 条自定义预设。")
        except Exception as exc:
            QMessageBox.critical(self, "导入失败", str(exc))

    def _on_export_presets(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "导出预设 JSON", str(self.base_dir / "presets_export.json"), "JSON 文件 (*.json)"
        )
        if not path:
            return
        try:
            count = self.preset_manager.export_to(path)
            QMessageBox.information(self, "导出成功", f"已导出 {count} 条预设至:\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", str(exc))

    # ---------- Path & Mode Slots ----------

    def _on_browse(self) -> None:
        roots = self._get_root_paths()
        initial = roots[0] if roots else str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "选择要清理的目标目录", initial)
        if folder:
            self.path_edit.setText(os.path.normpath(folder))

    def _on_add_path(self) -> None:
        roots = self._get_root_paths()
        initial = roots[-1] if roots else str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "追加目标目录到队列", initial)
        if folder:
            self._append_root_paths([folder])

    def _on_open_root(self) -> None:
        roots = self._get_root_paths()
        if roots and os.path.isdir(roots[0]):
            os.startfile(roots[0])
        else:
            QMessageBox.warning(self, "提示", "请先输入至少一个有效的目录路径。")

    def _on_browse_quarantine(self) -> None:
        initial = self.quarantine_edit.text().strip() or str(self.base_dir)
        folder = QFileDialog.getExistingDirectory(self, "选择隔离区目录", initial)
        if folder:
            self.quarantine_edit.setText(os.path.normpath(folder))

    def _on_delete_mode_changed(self) -> None:
        mode: DeleteMode = self.delete_mode_combo.currentData()
        is_quarantine = mode == DeleteMode.QUARANTINE
        self.quarantine_label.setEnabled(is_quarantine)
        self.quarantine_edit.setEnabled(is_quarantine)
        self.quarantine_browse_btn.setEnabled(is_quarantine)

    def _on_open_log_dir(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(self.log_dir))

    # ---------- Busy State ----------

    def _is_any_worker_running(self) -> bool:
        return (
            (self._scan_worker is not None and self._scan_worker.isRunning())
            or (self._clean_worker is not None and self._clean_worker.isRunning())
        )

    def _set_busy(self, busy: bool) -> None:
        self.scan_btn.setEnabled(not busy)
        self.browse_btn.setEnabled(not busy)
        self.add_path_btn.setEnabled(not busy)
        self.path_edit.setEnabled(not busy)
        self.dir_filter_cb.setEnabled(not busy)
        self.file_filter_cb.setEnabled(not busy)
        self.dir_pattern_edit.setEnabled(not busy and self.dir_filter_cb.isChecked())
        self.file_pattern_edit.setEnabled(not busy and self.file_filter_cb.isChecked())
        self.exclude_pattern_edit.setEnabled(not busy)
        self.age_days_spin.setEnabled(not busy)
        self.min_size_spin.setEnabled(not busy)
        self.keep_versions_spin.setEnabled(not busy)
        self.preset_combo.setEnabled(not busy)
        self.threads_combo.setEnabled(not busy)
        self.stop_btn.setEnabled(busy or (self._dir_size_worker is not None and self._dir_size_worker.isRunning()))
        self.select_all_btn.setEnabled(not busy)
        self.unselect_all_btn.setEnabled(not busy)
        self.invert_btn.setEnabled(not busy)
        if busy:
            self.clean_btn.setEnabled(False)
            self.calc_sizes_btn.setEnabled(False)
            self.export_csv_btn.setEnabled(False)
            self.retry_failed_btn.setEnabled(False)
        else:
            self._update_stats()

    # ---------- Scan & Async Dir Size ----------

    def _on_start_scan(self) -> None:
        roots = self._get_root_paths()
        if not roots:
            QMessageBox.warning(self, "路径无效", "请输入或选择至少一个存在的文件夹路径。")
            return
        invalid = [r for r in roots if not os.path.isdir(r)]
        if invalid:
            QMessageBox.warning(self, "路径无效", f"以下目录不存在:\n" + "\n".join(invalid))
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
        exclude_patterns = parse_exclude_patterns(self.exclude_pattern_edit.text())

        if not dir_patterns and not file_patterns:
            QMessageBox.warning(self, "缺少筛选条件", "请至少启用并填写一个目录或文件筛选规则。")
            return

        if self._dir_size_worker and self._dir_size_worker.isRunning():
            self._dir_size_worker.cancel()
            self._dir_size_worker.wait(1000)

        min_size_bytes = int(self.min_size_spin.value() * 1024 * 1024)
        config = ScanConfig(
            root_paths=roots,
            dir_patterns=dir_patterns,
            file_patterns=file_patterns,
            exclude_patterns=exclude_patterns,
            enable_dir_filter=self.dir_filter_cb.isChecked(),
            enable_file_filter=self.file_filter_cb.isChecked(),
            recursive=self.recursive_cb.isChecked(),
            skip_inside_matched_dir=self.skip_inside_cb.isChecked(),
            case_sensitive=self.case_sensitive_cb.isChecked(),
            calc_dir_size=False,  # Always fast scan; dir sizes computed asynchronously
            min_age_days=self.age_days_spin.value(),
            min_size_bytes=min_size_bytes,
            keep_latest_versions=self.keep_versions_spin.value(),
            max_workers=int(self.threads_combo.currentData() or 16),
        )

        self._items.clear()
        self._path_to_size_item.clear()
        self._updating_table = True
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self._updating_table = False

        self._set_busy(True)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat("正在扫描...")
        self.statusBar().showMessage("正在扫描...")
        self._append_log(
            "INFO",
            f"开始扫描 {len(roots)} 个目录 ({config.max_workers} 线程) | "
            f"白名单: {exclude_patterns or '无'} | "
            f"超过天数: {config.min_age_days or '不限'} | "
            f"最小体积: {self.min_size_spin.value() or '不限'} MB | "
            f"保留版本: {config.keep_latest_versions or '不启用'}",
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
        query = self.search_edit.text().strip().lower()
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
            self._path_to_size_item[item.path] = size_item
            mtime_item = QTableWidgetItem(item.mtime_str)
            status_item = QTableWidgetItem("")
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            path_item = QTableWidgetItem(item.path)

            self.table.setItem(row, 0, chk_item)
            self.table.setItem(row, 1, type_item)
            self.table.setItem(row, 2, name_item)
            self.table.setItem(row, 3, size_item)
            self.table.setItem(row, 4, mtime_item)
            self.table.setItem(row, 5, status_item)
            self.table.setItem(row, 6, path_item)

            if query and query not in item.name.lower() and query not in item.path.lower():
                self.table.setRowHidden(row, True)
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
        self._scan_worker = None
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
            f"扫描完成：共匹配 {len(items)} 项，已知大小 {size_note}。",
        )

        if self.async_dir_size_cb.isChecked() and has_uncounted:
            self._on_start_async_dir_size()

    def _on_start_async_dir_size(self) -> None:
        uncounted = [
            it for it in self._items if it.item_type == ItemType.DIR and it.size_bytes < 0
        ]
        if not uncounted:
            return
        if self._dir_size_worker and self._dir_size_worker.isRunning():
            return

        self.calc_sizes_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.statusBar().showMessage(f"正在后台统计 {len(uncounted)} 个目录的大小...")
        self._dir_size_worker = DirSizeWorker(self._items, self)
        self._dir_size_worker.size_updated.connect(self._on_dir_size_updated)
        self._dir_size_worker.progress.connect(self._on_dir_size_progress)
        self._dir_size_worker.finished_calc.connect(self._on_dir_size_finished)
        self._dir_size_worker.start()

    def _on_dir_size_updated(self, path: str, size_bytes: int) -> None:
        size_item = self._path_to_size_item.get(path)
        if size_item is not None:
            size_item.update_size(size_bytes)

    def _on_dir_size_progress(self, done: int, total: int) -> None:
        self.statusBar().showMessage(f"正在后台统计目录大小 ({done}/{total})...")
        if done % 5 == 0 or done == total:
            self._update_stats()

    def _on_dir_size_finished(self) -> None:
        self._dir_size_worker = None
        self.stop_btn.setEnabled(self._is_any_worker_running())
        self._update_stats()
        self.statusBar().showMessage("后台目录大小统计完成。")

    def _on_stop(self) -> None:
        if self._scan_worker and self._scan_worker.isRunning():
            self._scan_worker.cancel()
            self._append_log("WARN", "正在停止扫描...")
        if self._dir_size_worker and self._dir_size_worker.isRunning():
            self._dir_size_worker.cancel()
            self._append_log("WARN", "正在停止目录大小统计...")
        if self._clean_worker and self._clean_worker.isRunning():
            self._clean_worker.cancel()
            self._append_log("WARN", "正在停止清理...")

    # ---------- Table Selection, Search & Stats ----------

    def _on_search_changed(self, text: str) -> None:
        query = text.strip().lower()
        for row in range(self.table.rowCount()):
            if not query:
                self.table.setRowHidden(row, False)
                continue
            name_item = self.table.item(row, 2)
            path_item = self.table.item(row, 6)
            name_txt = name_item.text().lower() if name_item else ""
            path_txt = path_item.text().lower() if path_item else ""
            self.table.setRowHidden(row, (query not in name_txt) and (query not in path_txt))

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
            if self.table.isRowHidden(row):
                continue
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
            if self.table.isRowHidden(row):
                continue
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

        # Group summary
        if self._items:
            groups = summarize_by_extension(self._items)[:5]
            parts = [f"{k}: {cnt}项({format_size(sz)})" for k, cnt, sz in groups]
            self.group_summary_label.setText("分组统计: " + " | ".join(parts))
        else:
            self.group_summary_label.setText("分组统计: -")

        is_running = self._is_any_worker_running()
        self.clean_btn.setEnabled((not is_running) and len(selected) > 0)
        self.export_csv_btn.setEnabled((not is_running) and total > 0)

        has_uncounted_dirs = any(
            it.item_type == ItemType.DIR and it.size_bytes < 0 for it in self._items
        )
        dir_calc_running = self._dir_size_worker is not None and self._dir_size_worker.isRunning()
        self.calc_sizes_btn.setEnabled((not is_running) and (not dir_calc_running) and has_uncounted_dirs)

        has_failed = any(it.status == "FAILED" for it in self._items)
        self.retry_failed_btn.setEnabled((not is_running) and has_failed)

    # ---------- Dry-Run CSV Export ----------

    def _on_export_csv(self) -> None:
        if not self._items:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出清理清单 (Dry-Run CSV)",
            str(self.base_dir / "clean_preview.csv"),
            "CSV 文件 (*.csv)",
        )
        if not path:
            return
        try:
            count = export_items_to_csv(self._items, path)
            self._append_log("INFO", f"已导出 {count} 条扫描结果到 CSV: {path}")
            QMessageBox.information(self, "导出成功", f"已导出 {count} 条清单至:\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", str(exc))

    # ---------- Clean & Retry Failed ----------

    def _on_retry_failed(self) -> None:
        failed_items = [it for it in self._items if it.status == "FAILED"]
        if not failed_items:
            return
        for it in self._items:
            it.checked = it.status == "FAILED"
        self._sync_table_checkstates()
        self._on_start_clean()

    def _sync_table_checkstates(self) -> None:
        self._updating_table = True
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is not None:
                scan_item: Optional[ScanItem] = cell.data(Qt.ItemDataRole.UserRole)
                if scan_item is not None:
                    cell.setCheckState(
                        Qt.CheckState.Checked if scan_item.checked else Qt.CheckState.Unchecked
                    )
        self._updating_table = False
        self._update_stats()

    def _on_start_clean(self) -> None:
        selected = [it for it in self._items if it.checked]
        if not selected:
            QMessageBox.information(self, "提示", "当前没有勾选任何要清理的项目。")
            return

        delete_mode: DeleteMode = self.delete_mode_combo.currentData()
        quarantine_dir = self.quarantine_edit.text().strip()
        if delete_mode == DeleteMode.QUARANTINE and not quarantine_dir:
            QMessageBox.warning(self, "缺少隔离目录", "请先选择一个有效的隔离区目录。")
            return

        dir_count = sum(1 for it in selected if it.item_type == ItemType.DIR)
        file_count = sum(1 for it in selected if it.item_type == ItemType.FILE)
        total_size = sum(max(0, it.size_bytes) for it in selected)
        has_uncounted = any(it.size_bytes < 0 for it in selected)
        size_str = f"{format_size(total_size)}+（部分目录未统计大小）" if has_uncounted else format_size(total_size)

        if delete_mode == DeleteMode.RECYCLE_BIN:
            mode_desc = "移入 Windows 回收站（可从回收站恢复）"
        elif delete_mode == DeleteMode.QUARANTINE:
            mode_desc = f"移入隔离区（保留目录结构）:\n  {quarantine_dir}"
        else:
            mode_desc = "永久删除（不可恢复，请务必确认！）"

        msg = (
            f"即将清理以下已勾选内容：\n\n"
            f"• 目录数量: {dir_count} 个\n"
            f"• 文件数量: {file_count} 个\n"
            f"• 预计释放: {size_str}\n"
            f"• 清理方式: {mode_desc}\n\n"
            f"确认开始执行吗？"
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

        if self._dir_size_worker and self._dir_size_worker.isRunning():
            self._dir_size_worker.cancel()
            self._dir_size_worker.wait(1000)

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
            root_path=" ; ".join(self._get_root_paths()),
            delete_mode=delete_mode,
            dir_patterns=dir_patterns,
            file_patterns=file_patterns,
            log_dir=str(self.log_dir),
            quarantine_dir=quarantine_dir,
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
        removed_paths = {
            r.item.path for r in summary.records if r.status in ("SUCCESS", "SKIPPED")
        }
        failed_map = {
            r.item.path: r.message for r in summary.records if r.status == "FAILED"
        }
        self._items = [it for it in self._items if it.path not in removed_paths]
        for p in removed_paths:
            self._path_to_size_item.pop(p, None)

        self._updating_table = True
        self.table.setSortingEnabled(False)
        for row in range(self.table.rowCount() - 1, -1, -1):
            cell = self.table.item(row, 0)
            if cell is None:
                continue
            scan_item: Optional[ScanItem] = cell.data(Qt.ItemDataRole.UserRole)
            if scan_item is None:
                continue
            if scan_item.path in removed_paths:
                self.table.removeRow(row)
            elif scan_item.path in failed_map:
                err_msg = failed_map[scan_item.path]
                status_cell = self.table.item(row, 5)
                if status_cell is not None:
                    status_cell.setText("失败")
                    status_cell.setToolTip(err_msg)
                for c in range(self.table.columnCount()):
                    item_c = self.table.item(row, c)
                    if item_c is not None:
                        item_c.setBackground(QColor("#fee2e2"))
                        item_c.setForeground(QColor("#991b1b"))
        self.table.setSortingEnabled(True)
        self._updating_table = False

        self.progress_bar.setValue(self.progress_bar.maximum())
        self._clean_worker = None
        self._set_busy(False)
        self._update_stats()
        self._refresh_history_table()
        self.statusBar().showMessage(
            f"清理完成：成功 {summary.succeeded}，失败 {summary.failed}，跳过 {summary.skipped}，"
            f"释放 {format_size(summary.freed_bytes)}"
        )

        extra = f"\n• 隔离目录: {summary.quarantine_dir}" if summary.quarantine_dir else ""
        QMessageBox.information(
            self,
            "清理完成",
            f"清理已完成！\n\n"
            f"• 成功: {summary.succeeded} 项\n"
            f"• 失败: {summary.failed} 项\n"
            f"• 跳过: {summary.skipped} 项\n"
            f"• 释放空间: {format_size(summary.freed_bytes)}\n"
            f"• 耗时: {summary.elapsed_seconds:.2f} 秒{extra}\n\n"
            f"详细日志已保存至:\n{summary.log_file}",
        )

    def _on_worker_error(self, message: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._scan_worker = None
        self._clean_worker = None
        self._set_busy(False)
        self._append_log("ERROR", f"操作出错: {message}")
        QMessageBox.critical(self, "错误", message)

    # ---------- Context Menu ----------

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

        copy_action = QAction("复制完整路径", self)
        copy_action.triggered.connect(lambda: QApplication.clipboard().setText(scan_item.path))
        menu.addAction(copy_action)

        whitelist_action = QAction(f"将 \"{scan_item.name}\" 加入白名单并取消勾选", self)
        whitelist_action.triggered.connect(lambda: self._add_to_whitelist(row, scan_item))
        menu.addAction(whitelist_action)

        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _reveal_in_explorer(self, path: str) -> None:
        if os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    def _add_to_whitelist(self, row: int, scan_item: ScanItem) -> None:
        current = self.exclude_pattern_edit.text().strip()
        existing = parse_exclude_patterns(current)
        if scan_item.name.lower() not in {p.lower() for p in existing}:
            new_text = f"{current}, {scan_item.name}" if current else scan_item.name
            self.exclude_pattern_edit.setText(new_text)
        scan_item.checked = False
        self._updating_table = True
        cell = self.table.item(row, 0)
        if cell is not None:
            cell.setCheckState(Qt.CheckState.Unchecked)
        self._updating_table = False
        self._update_stats()
        self._append_log("INFO", f"已将 '{scan_item.name}' 加入白名单并取消勾选。")

    # ---------- History Panel ----------

    def _refresh_history_table(self) -> None:
        entries = list_log_history(self.log_dir)
        total_freed = sum(e.freed_bytes for e in entries)
        self.hist_summary_label.setText(
            f"历史统计: 共 {len(entries)} 次清理，累计释放 {format_size(total_freed)}"
        )
        self.hist_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            t_item = QTableWidgetItem(entry.start_time)
            t_item.setData(Qt.ItemDataRole.UserRole, entry.file_path)
            self.hist_table.setItem(row, 0, t_item)
            self.hist_table.setItem(row, 1, QTableWidgetItem(entry.delete_mode))
            self.hist_table.setItem(row, 2, QTableWidgetItem(str(entry.succeeded)))
            self.hist_table.setItem(row, 3, QTableWidgetItem(str(entry.failed)))
            self.hist_table.setItem(row, 4, QTableWidgetItem(str(entry.skipped)))
            self.hist_table.setItem(row, 5, QTableWidgetItem(entry.freed_text))
            self.hist_table.setItem(row, 6, QTableWidgetItem(entry.root_path))

    def _on_history_double_clicked(self, row: int, _col: int) -> None:
        cell = self.hist_table.item(row, 0)
        if cell is None:
            return
        log_path = cell.data(Qt.ItemDataRole.UserRole)
        if log_path and os.path.isfile(log_path):
            os.startfile(log_path)

    # ---------- About & Sponsor ----------

    def _get_resource_path(self, relative_path: str) -> Path:
        bundle_candidate = Path(__file__).resolve().parents[2] / relative_path
        if bundle_candidate.exists():
            return bundle_candidate
        return self.base_dir / relative_path

    def _on_open_repo(self) -> None:
        QDesktopServices.openUrl(QUrl(REPO_URL))

    def _on_open_about_sponsor(self) -> None:
        dlg = AboutSponsorDialog(self._get_resource_path, self)
        dlg.exec()

    # ---------- Auto Update (GitHub Releases) ----------

    def _start_update_check(self, manual: bool = False) -> None:
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        if manual:
            self.check_update_btn.setEnabled(False)
            self.check_update_btn.setText("检查中...")
        self._update_worker = UpdateCheckWorker(APP_VERSION, manual=manual, parent=self)
        self._update_worker.update_available.connect(
            lambda rel, m=manual: self._on_update_available(rel, m)
        )
        self._update_worker.up_to_date.connect(
            lambda m=manual: self._on_update_up_to_date(m)
        )
        self._update_worker.error.connect(
            lambda err, m=manual: self._on_update_error(err, m)
        )
        self._update_worker.start()

    def _reset_update_btn(self) -> None:
        self.check_update_btn.setEnabled(True)
        self.check_update_btn.setText("检查更新")

    def _on_update_available(self, release: ReleaseInfo, _manual: bool) -> None:
        self._reset_update_btn()
        self._append_log("INFO", f"发现新版本 {release.tag_name}（当前 {APP_VERSION}）。")
        dlg = UpdateDialog(release, self)
        dlg.exec()

    def _on_update_up_to_date(self, manual: bool) -> None:
        self._reset_update_btn()
        if manual:
            QMessageBox.information(self, "已是最新版本", f"当前版本 {APP_VERSION} 已是最新版本。")

    def _on_update_error(self, message: str, manual: bool) -> None:
        self._reset_update_btn()
        if manual:
            QMessageBox.warning(
                self,
                "检查更新失败",
                f"{message}\n\n请检查网络连接，或直接访问 GitHub Releases 页面查看。",
            )

    # ---------- Logging ----------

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
