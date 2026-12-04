@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在使用 Nuitka 编译 FileClean.exe (文件清理工具) ...
python -m nuitka ^
  --standalone ^
  --onefile ^
  --windows-console-mode=disable ^
  --enable-plugin=pyside6 ^
  --windows-icon-from-ico=assets/app.ico ^
  --include-data-file=assets/app.ico=assets/app.ico ^
  --assume-yes-for-downloads ^
  --output-dir=dist ^
  --output-filename=FileClean.exe ^
  main.py
if %ERRORLEVEL% EQU 0 (
    echo 编译完成！可执行文件位于: dist\FileClean.exe
) else (
    echo 编译失败，请检查 Nuitka 与 PySide6 环境。
)
pause
