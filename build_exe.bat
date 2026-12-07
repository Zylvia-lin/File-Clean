@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "APP_VERSION=%~1"
if "%APP_VERSION%"=="" set "APP_VERSION=v2.0.0"
set "EXE_NAME=FileClean_%APP_VERSION%.exe"
python -c "from pathlib import Path; Path('src/version.py').write_text('from __future__ import annotations\n\nAPP_VERSION = \"%APP_VERSION%\"\n', encoding='utf-8')"
echo 正在使用 Nuitka 编译 %EXE_NAME% (文件清理工具 %APP_VERSION%) ...
python -m nuitka ^
  --standalone ^
  --onefile ^
  --windows-console-mode=disable ^
  --enable-plugin=pyside6 ^
  --windows-icon-from-ico=assets/app.ico ^
  --include-data-dir=assets=assets ^
  --assume-yes-for-downloads ^
  --output-dir=dist ^
  --output-filename=%EXE_NAME% ^
  main.py
if %ERRORLEVEL% EQU 0 (
    echo 编译完成！可执行文件位于: dist\%EXE_NAME%
) else (
    echo 编译失败，请检查 Nuitka 与 PySide6 环境。
)
pause
