from __future__ import annotations

import sys
from pathlib import Path


def get_base_dir() -> Path:
    if "__compiled__" in globals():
        return Path(sys.argv[0]).resolve().parent
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_resource_path(relative_path: str) -> Path:
    # In Nuitka onefile, data files live next to __file__ inside the extracted bundle
    bundle_dir = Path(__file__).resolve().parent
    candidate = bundle_dir / relative_path
    if candidate.exists():
        return candidate
    return get_base_dir() / relative_path


def _launch_gui() -> int:
    from PySide6.QtGui import QColor, QIcon, QPalette
    from PySide6.QtWidgets import QApplication

    from src.ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#f5f7fa"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#1e293b"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#0f172a"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#1e293b"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#94a3b8"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#2563eb"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    app.setPalette(palette)

    icon_path = get_resource_path("assets/app.ico")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow(base_dir=get_base_dir())
    window.show()
    return app.exec()


def main() -> int:
    # If any CLI arguments are passed, run in headless CLI mode without starting Qt
    if len(sys.argv) > 1:
        from src.cli import run_cli

        return run_cli(sys.argv[1:], base_dir=get_base_dir())
    return _launch_gui()


if __name__ == "__main__":
    raise SystemExit(main())
