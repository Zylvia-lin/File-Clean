from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Optional

from .models import Preset


BUILTIN_PRESETS: List[Preset] = [
    Preset(
        name="CG / VFX 缓存 (abc / bgeo / geo / vdb)",
        dirs="geo, abc, cache, sim, flip, pyro, vdb, backup",
        files=".abc, .bgeo, .bgeo.sc, .geo, .vdb, .sim, .simdata",
        excludes="*_final*, *publish*, *master*, *.hip, *.hipnc, *.nk, *.ma, *.mb",
        builtin=True,
    ),
    Preset(
        name="Alembic 与渲染代理 (abc / ass / rs / usd)",
        dirs="abc, proxy, ass, rs_proxy",
        files=".abc, .ass, .rs, .usd, .usdc, .usda",
        excludes="*_final*, *publish*, *master*",
        builtin=True,
    ),
    Preset(
        name="渲染临时与序列 (exr / tmp / render_temp)",
        dirs="render_temp, tmp_render, temp, tmp",
        files=".exr, .tmp, .log, .bak",
        excludes="*_final*, *publish*, *comp*",
        builtin=True,
    ),
    Preset(
        name="临时与日志文件 (tmp / log / bak)",
        dirs="temp, tmp, logs, *cache*",
        files=".tmp, .log, .bak, .old, ~$*",
        excludes="",
        builtin=True,
    ),
    Preset(
        name="开发构建缓存 (__pycache__ / node_modules / dist)",
        dirs="__pycache__, .pytest_cache, node_modules, dist, build, .mypy_cache",
        files=".pyc, .pyo, .DS_Store, Thumbs.db",
        excludes="",
        builtin=True,
    ),
]


class PresetManager:
    """Manages built-in and user-defined presets persisted in presets.json."""

    def __init__(self, preset_file: str | Path) -> None:
        self.preset_file = Path(preset_file)
        self._custom: Dict[str, Preset] = {}
        self.load()

    def load(self) -> None:
        self._custom.clear()
        if not self.preset_file.exists():
            return
        try:
            data = json.loads(self.preset_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and item.get("name"):
                        p = Preset(
                            name=str(item["name"]),
                            dirs=str(item.get("dirs", "")),
                            files=str(item.get("files", "")),
                            excludes=str(item.get("excludes", "")),
                            min_age_days=float(item.get("min_age_days", 0.0) or 0.0),
                            min_size_mb=float(item.get("min_size_mb", 0.0) or 0.0),
                            keep_latest_versions=int(item.get("keep_latest_versions", 0) or 0),
                            builtin=False,
                        )
                        self._custom[p.name] = p
        except (OSError, ValueError, TypeError):
            pass

    def save(self) -> None:
        self.preset_file.parent.mkdir(parents=True, exist_ok=True)
        payload = [asdict(p) for p in self._custom.values()]
        for item in payload:
            item.pop("builtin", None)
        self.preset_file.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def all_presets(self) -> List[Preset]:
        return list(BUILTIN_PRESETS) + list(self._custom.values())

    def get(self, name: str) -> Optional[Preset]:
        if name in self._custom:
            return self._custom[name]
        for p in BUILTIN_PRESETS:
            if p.name == name:
                return p
        return None

    def upsert_custom(self, preset: Preset) -> None:
        preset.builtin = False
        self._custom[preset.name] = preset
        self.save()

    def delete_custom(self, name: str) -> bool:
        if name in self._custom:
            del self._custom[name]
            self.save()
            return True
        return False

    def export_to(self, target_path: str | Path) -> int:
        target = Path(target_path)
        presets = list(self._custom.values()) or list(BUILTIN_PRESETS)
        payload = []
        for p in presets:
            d = asdict(p)
            d.pop("builtin", None)
            payload.append(d)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return len(payload)

    def import_from(self, source_path: str | Path) -> int:
        source = Path(source_path)
        data = json.loads(source.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise ValueError("预设 JSON 格式无效，应为对象或数组。")
        count = 0
        for item in data:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            p = Preset(
                name=str(item["name"]),
                dirs=str(item.get("dirs", "")),
                files=str(item.get("files", "")),
                excludes=str(item.get("excludes", "")),
                min_age_days=float(item.get("min_age_days", 0.0) or 0.0),
                min_size_mb=float(item.get("min_size_mb", 0.0) or 0.0),
                keep_latest_versions=int(item.get("keep_latest_versions", 0) or 0),
                builtin=False,
            )
            self._custom[p.name] = p
            count += 1
        if count:
            self.save()
        return count
