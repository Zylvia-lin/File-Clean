# 文件清理工具 (File-Clean)

<p align="center">
  <img src="assets/app.png" alt="文件清理工具图标" width="96" height="96" />
</p>

一款面向 Windows 平台的轻量级、高性能文件与目录清理桌面工具，基于 **Python 3.12 + PySide6 (Qt6)** 开发，支持通过 **Nuitka** 编译为免安装单文件 `.exe`。特别针对 **本地大容量磁盘** 与 **SMB/NAS 网络服务器映射盘** 做了多线程并发扫描与可中断清理优化。

- 仓库地址：<https://github.com/Zylvia-lin/File-Clean>

---

## 功能特性

- **灵活的目标路径选择**：支持手动输入路径、弹窗浏览目录，以及一键在 Windows 资源管理器中打开。
- **多维度精准筛选**：
  - **目录名称筛选**：支持多规则（逗号、分号或换行分隔）及 `*`、`?` 通配符（如 `geo, abc, cache, *tmp*, __pycache__`）。
  - **文件格式筛选**：支持 `.abc`、`bgeo.sc`、`*.vdb`、`*.tmp` 等写法，无通配符时自动按扩展名匹配。
  - **内置快捷预设**：一键切换 `CG / VFX 缓存`、`临时与日志文件`、`开发构建缓存`。
- **网络盘 / 服务器极速扫描**：
  - 采用多线程并发目录遍历（支持 4 / 8 / 16 / 32 线程，默认 16 线程），大幅降低 SMB/NAS 网络往返延迟。
  - 默认关闭匹配目录内部大小统计（可按需开启），避免递归统计上万个小文件拖慢扫描。
  - 批量刷新表格 UI 与节流进度反馈，数千条结果依然流畅。
- **可视化勾选与安全清理**：
  - 扫描结果表格支持按名称、类型、字节大小、修改时间排序，支持 **全选 / 取消全选 / 反选** 及右键在资源管理器中定位。
  - 清理前弹出二次确认对话框，明确展示待删目录数、文件数、预计释放空间与删除方式。
  - 支持 **移入 Windows 回收站（安全推荐）** 与 **永久删除（不可恢复，逐文件可随时秒级中断，网络盘推荐）** 两种模式。
- **详细清理日志**：
  - 界面实时彩色输出每条清理状态（成功 / 跳过 / 失败）。
  - 自动在程序同级 `logs/` 目录下生成带时间戳的 UTF-8 日志文件（`clean_YYYYMMDD_HHMMSS.log`），完整记录目标路径、筛选规则、每项处理结果、释放空间与耗时。

---

## 环境要求与源码运行

### 1. 克隆仓库

```bash
git clone https://github.com/Zylvia-lin/File-Clean.git
cd File-Clean
```

### 2. 安装依赖

需要 Python 3.10+（推荐 Python 3.12）：

```bash
pip install -r requirements.txt
```

### 3. 启动程序

- 直接双击 [`run.bat`](run.bat)（无控制台黑框）
- 或在终端运行：

```bash
python main.py
```

---

## 使用 Nuitka 编译为单文件 EXE

本项目默认使用 **Nuitka** 编译为独立的 Windows 可执行程序 `dist\FileClean.exe`（内置 Qt6 运行时与图标，无需目标机器安装 Python）。

### 本地编译

```bash
pip install nuitka zstandard
```

然后双击运行 [`build_exe.bat`](build_exe.bat)，或在命令行执行：

```bash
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
```

---

## GitHub Actions 每日自动构建

仓库已配置 [`.github/workflows/daily-build.yml`](.github/workflows/daily-build.yml)：

- **每日定时构建**：每天北京时间 `02:00`（UTC `18:00`）自动在 `windows-latest` 上运行单元测试并使用 Nuitka 编译最新 `FileClean.exe`。
- **触发方式**：支持定时触发（`schedule`）、推送至 `main` 分支（`push`）以及在 GitHub Actions 页面手动触发（`workflow_dispatch`）。
- **产物获取**：
  - 每次构建都会上传名为 `FileClean-windows-x64` 的 Artifact（保留 14 天）。
  - 每日构建或手动触发后，会自动更新 `nightly` Pre-release，方便直接下载最新 `FileClean.exe`。

---

## 项目结构

```text
File-Clean/
├── .github/
│   └── workflows/
│       └── daily-build.yml   # GitHub Actions 每日自动构建工作流
├── assets/
│   ├── app.ico               # Windows 多分辨率应用图标
│   └── app.png               # 应用图标预览图
├── src/
│   ├── models.py             # 数据模型、配置项与大小格式化
│   ├── scanner.py            # 规则解析与多线程并发扫描引擎
│   ├── cleaner.py            # 回收站 / 可中断永久删除执行器
│   ├── logger.py             # 详细日志记录器
│   └── ui/
│       ├── main_window.py    # PySide6 主界面
│       └── workers.py        # 扫描与清理后台线程
├── tests/
│   └── test_core.py          # 核心逻辑单元测试
├── main.py                   # 程序入口
├── requirements.txt          # Python 依赖
├── run.bat                   # 一键无黑框启动脚本
├── build_exe.bat             # 一键 Nuitka 打包脚本
└── README.md                 # 项目说明文档
```

---

## 运行测试

```bash
python -m unittest discover -s tests -v
```

---

## 常见问题

1. **扫描网络映射盘（如 `P:\`、`Z:\`）较慢怎么办？**
   - 保持 **“统计匹配目录大小”** 为关闭状态，并将 **“并发扫描线程”** 设为 `16 线程` 或 `32 线程`。
2. **清理网络盘文件时建议选哪种删除方式？**
   - Windows 网络映射盘通常不支持回收站，建议选择 **“永久删除”**，速度更快且点击 **“停止”** 可立即中断。
3. **日志文件保存在哪里？**
   - 保存在程序所在目录的 `logs/` 文件夹下，可在界面日志区右上角点击 **“打开日志目录”** 快速查看。
