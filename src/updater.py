from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

from .version import APP_VERSION

GITHUB_REPO = "Zylvia-lin/File-Clean"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"


@dataclass
class ReleaseInfo:
    tag_name: str
    name: str
    body: str
    html_url: str
    asset_name: str
    download_url: str
    asset_size: int = 0


def parse_version(tag: str) -> Tuple[int, ...]:
    """Parse a semantic version tag like 'v1.0.2' into a comparable int tuple."""
    cleaned = tag.strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums)


def is_newer_version(remote_tag: str, local_tag: str = APP_VERSION) -> bool:
    """Return True if remote_tag is strictly newer than local_tag."""
    r = parse_version(remote_tag)
    l = parse_version(local_tag)
    max_len = max(len(r), len(l))
    r_pad = r + (0,) * (max_len - len(r))
    l_pad = l + (0,) * (max_len - len(l))
    return r_pad > l_pad


def check_for_update(
    current_version: str = APP_VERSION,
    timeout: float = 8.0,
) -> Optional[ReleaseInfo]:
    """Query GitHub Releases API for the latest release.

    Returns ReleaseInfo if a newer version is available, or None if already up to date.
    Raises RuntimeError on network or API errors.
    """
    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"File-Clean/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise RuntimeError(f"GitHub API 请求失败 (HTTP {exc.code})") from exc
    except Exception as exc:
        raise RuntimeError(f"无法连接 GitHub 检查更新: {exc}") from exc

    tag_name = str(data.get("tag_name") or "").strip()
    if not tag_name or not is_newer_version(tag_name, current_version):
        return None

    asset_name = ""
    download_url = ""
    asset_size = 0
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if name.lower().endswith(".exe") and url:
            asset_name = name
            download_url = url
            asset_size = int(asset.get("size") or 0)
            break

    return ReleaseInfo(
        tag_name=tag_name,
        name=str(data.get("name") or tag_name),
        body=str(data.get("body") or "").strip(),
        html_url=str(data.get("html_url") or RELEASES_PAGE_URL),
        asset_name=asset_name,
        download_url=download_url,
        asset_size=asset_size,
    )


def download_release_asset(
    release: ReleaseInfo,
    dest_dir: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    timeout: float = 30.0,
) -> Path:
    """Download the release .exe asset to dest_dir (default: system temp dir)."""
    if not release.download_url:
        raise RuntimeError("该发布版本未包含可下载的 .exe 安装包，请前往发布页手动下载。")

    target_dir = dest_dir or Path(tempfile.gettempdir()) / "FileClean_Update"
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = release.asset_name or f"FileClean_{release.tag_name}.exe"
    final_path = target_dir / filename
    part_path = target_dir / f"{filename}.part"

    req = urllib.request.Request(
        release.download_url,
        headers={"User-Agent": f"File-Clean/{APP_VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or release.asset_size or 0)
            downloaded = 0
            with open(part_path, "wb") as f:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("已取消下载")
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb is not None:
                        progress_cb(downloaded, total)
        if final_path.exists():
            final_path.unlink()
        part_path.replace(final_path)
        return final_path
    except Exception:
        if part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass
        raise


def get_running_exe_path() -> Optional[Path]:
    """Return the current packaged .exe path if running as a compiled binary, else None."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    exe_candidate = Path(sys.argv[0]).resolve()
    if exe_candidate.suffix.lower() == ".exe" and exe_candidate.name.lower() not in (
        "python.exe",
        "pythonw.exe",
    ):
        return exe_candidate
    return None


def launch_updater_script(new_exe_path: Path, current_exe_path: Path) -> Path:
    """Create and launch a hidden PowerShell updater script that waits for this
    process to exit (with a bounded timeout), moves the new EXE into place,
    cleans up the old EXE if renamed, and starts the new EXE.
    """
    target_dir = current_exe_path.parent
    target_exe = target_dir / new_exe_path.name
    pid = os.getpid()

    ps1_path = Path(tempfile.gettempdir()) / f"fileclean_update_{pid}.ps1"
    same_name = target_exe.resolve() == current_exe_path.resolve()

    def _ps_quote(p: Path) -> str:
        return "'" + str(p).replace("'", "''") + "'"

    ps1_content = f"""$ErrorActionPreference = 'SilentlyContinue'
$oldPid = {pid}
$newExe = {_ps_quote(new_exe_path)}
$targetExe = {_ps_quote(target_exe)}
$currentExe = {_ps_quote(current_exe_path)}
$sameName = ${str(same_name).lower()}

# Wait up to 8 seconds for the old process to exit cleanly
for ($i = 0; $i -lt 16; $i++) {{
    if (-not (Get-Process -Id $oldPid -ErrorAction SilentlyContinue)) {{
        break
    }}
    Start-Sleep -Milliseconds 500
}}
# Force-stop if still lingering
if (Get-Process -Id $oldPid -ErrorAction SilentlyContinue) {{
    Stop-Process -Id $oldPid -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
}}

# Retry moving the new EXE into place (handles Nuitka bootloader lock release)
$moved = $false
for ($i = 0; $i -lt 15; $i++) {{
    try {{
        Move-Item -LiteralPath $newExe -Destination $targetExe -Force -ErrorAction Stop
        $moved = $true
        break
    }} catch {{
        Start-Sleep -Milliseconds 500
    }}
}}

if ($moved -and -not $sameName -and (Test-Path -LiteralPath $currentExe)) {{
    for ($i = 0; $i -lt 10; $i++) {{
        try {{
            Remove-Item -LiteralPath $currentExe -Force -ErrorAction Stop
            break
        }} catch {{
            Start-Sleep -Milliseconds 400
        }}
    }}
}}

$launchPath = if ($moved) {{ $targetExe }} else {{ $newExe }}
if (Test-Path -LiteralPath $launchPath) {{
    Start-Process -FilePath $launchPath
}}

Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
"""
    ps1_path.write_text(ps1_content, encoding="utf-8-sig")

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ps1_path),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creation_flags,
        close_fds=True,
    )
    return target_exe
