# 文件清理工具

<p align="center">
  <img src="assets/app.png" alt="文件清理工具" width="96" height="96" />
</p>

<p align="center">
  <a href="https://github.com/Zylvia-lin/File-Clean">GitHub 仓库</a> ·
  <a href="https://github.com/Zylvia-lin/File-Clean/releases">下载最新版</a> ·
  <a href="https://github.com/Zylvia-lin/File-Clean/issues">问题反馈</a> ·
  <a href="#赞助支持">赞助支持</a>
</p>

一款面向 Windows 平台的 CG/VFX 缓存与通用文件批量清理工具，支持按目录名称、文件格式、修改时间、体积与版本号规则精准筛选扫描，勾选确认后安全清理（回收站 / 隔离区 / 永久删除），并提供无头 CLI 模式便于定时任务与自动化 Pipeline 集成。针对本地大容量磁盘及 SMB/NAS 网络映射盘进行了多线程并发扫描优化。

---

## 主要功能

- **多路径队列与拖拽**：支持手动输入多个目录（用分号 `;` 分隔）、点击“追加目录”或直接将多个文件夹拖入窗口批量扫描。
- **精细筛选与保护规则**：
  - **目录 / 文件通配符筛选**：多规则用逗号、分号或换行分隔，支持 `*`、`?` 通配符（如 `.abc`、`.bgeo.sc`、`*.vdb`、`geo`、`*cache*`）。
  - **排除 / 白名单保护**：支持配置永不删除的目录或文件模式（默认保护 `*_final*, *publish*, *master*, *.hip, *.nk`），支持在结果列表右键一键加入白名单。
  - **时间与体积过滤**：支持仅筛选“修改时间超过 N 天”或“体积 ≥ N MB”的项目。
  - **版本保留策略**：自动识别同目录下 `v001` / `v002` / `ver01` 等版本命名，支持**保留最新 N 个版本**，仅清理旧版本。
- **预设管理**：内置 5 套 CG/VFX 与常用预设，支持保存 / 删除自定义预设（持久化至 `presets.json`）以及 JSON 导入 / 导出。
- **高速并发扫描与异步体积统计**：
  - 支持 4 / 8 / 16 / 32 线程并发扫描，显著提升 SMB/NAS 网络映射盘的遍历速度。
  - 支持**扫描后后台异步统计目录大小**，不阻塞界面并实时更新表格与排序。
- **安全清理与可控性**：
  - **三种清理方式**：支持 **移入回收站**（本地盘推荐）、**移入隔离区**（NAS/网络盘推荐，保留相对目录结构移动至 `quarantine_<时间戳>` 目录）以及 **永久删除**（支持随时中断）。
  - **Dry-Run 清单导出**：支持将当前扫描结果一键导出为 UTF-8 CSV 清单供确认。
  - **失败高亮与一键重试**：清理失败（如文件被占用）的条目会红色高亮并显示原因，支持点击“重试失败项”。
- **结果分析与历史记录**：
  - 表格上方支持**实时关键词搜索**与**按扩展名/目录分组体积统计**；右键菜单支持资源管理器定位、复制路径、一键加入白名单。
  - 底部提供 **实时日志** 与 **历史记录** 双标签页，自动解析 `logs/clean_*.log` 统计累计释放空间，双击即可查看对应日志详情。
- **无头 CLI 命令行模式**：传入命令行参数时自动以无头模式运行（不启动 Qt 界面），适合 Windows 任务计划程序定时清理或集成到制作管线脚本中。

---

## 使用方式

### 直接下载运行（推荐）

前往 [Releases](https://github.com/Zylvia-lin/File-Clean/releases) 页面下载最新的 `FileClean_vX.Y.Z.exe`，双击即可使用，无需安装 Python 环境。

### 从源码运行

需要 Python 3.10+：

```bash
pip install -r requirements.txt
python main.py
```

---

## CLI 命令行无头模式

当 `main.py` 或打包后的 `FileClean_vX.Y.Z.exe` 接收到命令行参数时，会自动进入 CLI 无头模式（退出码：`0` 成功，`1` 存在失败项，`2` 参数错误）。

### 常用命令示例

```powershell
# 查看所有内置与自定义预设
python main.py --list-presets

# 使用 VFX 预设模拟扫描（Dry-Run）并导出 CSV 清单，不执行删除
python main.py --root D:\Projects\Shot01 --preset VFX --older-than 14 --keep-versions 2 --dry-run --export-csv preview.csv

# 批量扫描多个目录，将 7 天前、超过 100MB 且非最新 2 个版本的缓存移入隔离区
python main.py --root Z:\NAS\Shot01 --root Z:\NAS\Shot02 --dirs "geo, cache" --files ".abc, .bgeo.sc, .vdb" --exclude "*_final*, *publish*" --older-than 7 --min-size-mb 100 --keep-versions 2 --mode quarantine --quarantine-dir Z:\NAS\_quarantine
```

### 主要参数说明

| 参数 | 说明 |
| --- | --- |
| `--root <路径>` | 目标根目录（可多次传入以批量扫描多个目录） |
| `--preset <名称>` | 使用指定预设（支持完整名称或关键词模糊匹配） |
| `--list-presets` | 列出所有可用预设并退出 |
| `--dirs <规则>` | 目录筛选规则（逗号分隔，如 `"geo, abc, *cache*"`） |
| `--files <规则>` | 文件筛选规则（逗号分隔，如 `".abc, .bgeo.sc, .vdb"`） |
| `--exclude <规则>` | 排除/白名单规则（逗号分隔，如 `"*_final*, *publish*"`） |
| `--older-than <天数>` | 仅匹配修改时间超过 N 天的项目（支持小数） |
| `--min-size-mb <MB>` | 仅匹配体积 ≥ N MB 的项目 |
| `--keep-versions <N>` | 同组版本中保留最新 N 个版本（识别 `v001`/`ver01`） |
| `--mode <模式>` | `recycle`（回收站，默认）/ `quarantine`（隔离区）/ `permanent`（永久删除） |
| `--quarantine-dir <路径>` | 隔离区目标目录（`--mode quarantine` 时必填） |
| `--dry-run` | 仅扫描并输出统计摘要，不执行删除或移动 |
| `--export-csv <路径>` | 将扫描结果导出为 CSV 清单 |
| `--calc-dir-size` | 扫描时统计匹配目录的体积 |
| `--threads <数量>` | 并发扫描线程数（默认 `16`） |
| `--log-dir <路径>` | 自定义日志输出目录（默认程序同级 `logs/`） |

---

## 使用建议

- 扫描网络映射盘（如 `P:\`、`Z:\`）时，建议关闭自动统计目录大小、将并发线程设为 `16` 或 `32`，扫描完成后按需点击 **“计算目录大小”** 后台异步统计。
- 清理网络映射盘文件时，由于网络盘通常不支持 Windows 回收站，推荐优先使用 **“移入隔离区”**（观察确认无误后再统一清空），或选择 **“永久删除”**。

---

## 赞助支持

本软件**完全免费、开源**，无广告、无任何功能限制。

如果你在使用过程中觉得它确实帮到了你、为你节省了宝贵的时间，欢迎：
- 在 GitHub 仓库 [Zylvia-lin/File-Clean](https://github.com/Zylvia-lin/File-Clean) 点一个 **⭐ Star**；
- 或者扫描下方二维码请作者喝杯咖啡，你的支持是我持续维护和迭代的动力，非常感谢！

<table>
  <tr>
    <td align="center">
      <b>微信赞赏</b><br />
      <img src="assets/donate_wechat.png" alt="微信赞赏码" width="200" />
    </td>
    <td align="center">
      <b>支付宝赞赏</b><br />
      <img src="assets/donate_alipay.png" alt="支付宝赞赏码" width="200" />
    </td>
  </tr>
</table>
