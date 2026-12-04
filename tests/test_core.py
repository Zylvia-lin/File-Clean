from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from src.cleaner import clean_items, export_items_to_csv
from src.cli import run_cli
from src.logger import CleanLogger, list_log_history
from src.models import DeleteMode, ItemType, Preset, ScanConfig
from src.presets import PresetManager
from src.scanner import (
    parse_exclude_patterns,
    parse_patterns,
    scan_directory,
    summarize_by_extension,
)


class TestCleanAbcGeoCore(unittest.TestCase):
    def test_parse_patterns_files_and_dirs(self) -> None:
        self.assertEqual(
            parse_patterns(".abc, bgeo.sc； *.vdb\n.geo, .abc", is_file=True),
            ["*.abc", "*.bgeo.sc", "*.vdb", "*.geo"],
        )
        self.assertEqual(
            parse_patterns("geo, abc，*cache*; __pycache__", is_file=False),
            ["geo", "abc", "*cache*", "__pycache__"],
        )
        self.assertEqual(
            parse_exclude_patterns("*_final*, *publish*; *.hip"),
            ["*_final*", "*publish*", "*.hip"],
        )

    def test_scan_and_clean_with_detailed_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            log_dir = Path(tmp) / "logs"

            (root / "shot01" / "geo").mkdir(parents=True)
            (root / "shot01" / "geo" / "sim_0001.bgeo.sc").write_bytes(b"A" * 1024)
            (root / "shot01" / "keep").mkdir(parents=True)
            (root / "shot01" / "keep" / "hero.abc").write_bytes(b"B" * 2048)
            (root / "shot01" / "keep" / "scene.hip").write_bytes(b"C" * 512)
            (root / "shot02" / "tmp_cache").mkdir(parents=True)
            (root / "shot02" / "tmp_cache" / "junk.dat").write_bytes(b"D" * 256)

            cfg = ScanConfig(
                root_path=str(root),
                dir_patterns=parse_patterns("geo, *cache*", is_file=False),
                file_patterns=parse_patterns(".abc, .bgeo.sc", is_file=True),
                enable_dir_filter=True,
                enable_file_filter=True,
                recursive=True,
                skip_inside_matched_dir=True,
                calc_dir_size=True,
                max_workers=8,
            )

            items = scan_directory(cfg)
            names = {(it.item_type, it.name) for it in items}
            self.assertEqual(
                names,
                {
                    (ItemType.DIR, "geo"),
                    (ItemType.DIR, "tmp_cache"),
                    (ItemType.FILE, "hero.abc"),
                },
            )

            for it in items:
                if it.name == "tmp_cache":
                    it.checked = False

            logger = CleanLogger(log_dir)
            summary = clean_items(
                items=items,
                root_path=str(root),
                delete_mode=DeleteMode.PERMANENT,
                dir_patterns=cfg.dir_patterns,
                file_patterns=cfg.file_patterns,
                logger=logger,
            )

            self.assertEqual(summary.total_selected, 2)
            self.assertEqual(summary.succeeded, 2)
            self.assertEqual(summary.failed, 0)
            self.assertEqual(summary.freed_bytes, 1024 + 2048)

            self.assertFalse((root / "shot01" / "geo").exists())
            self.assertFalse((root / "shot01" / "keep" / "hero.abc").exists())
            self.assertTrue((root / "shot01" / "keep" / "scene.hip").exists())
            self.assertTrue((root / "shot02" / "tmp_cache" / "junk.dat").exists())

            # Verify log history parsing
            history = list_log_history(log_dir)
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0].succeeded, 2)
            self.assertGreater(history[0].freed_bytes, 0)

    def test_whitelist_age_size_and_version_retention(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            root.mkdir()

            # Whitelist protected file and dir
            (root / "publish").mkdir()
            (root / "publish" / "old.abc").write_bytes(b"X" * 4096)
            (root / "hero_final.abc").write_bytes(b"X" * 4096)

            # Versioned files: v001, v002, v003 (keep latest 1 -> only v001, v002 returned)
            for ver in ("v001", "v002", "v003"):
                p = root / f"sim_{ver}.abc"
                p.write_bytes(b"Y" * 2048)
                old_ts = time.time() - 10 * 86400  # 10 days old
                os.utime(p, (old_ts, old_ts))

            # Too small file
            small = root / "tiny.abc"
            small.write_bytes(b"Z" * 100)
            old_ts = time.time() - 10 * 86400
            os.utime(small, (old_ts, old_ts))

            # Too new file
            fresh = root / "fresh.abc"
            fresh.write_bytes(b"W" * 4096)

            cfg = ScanConfig(
                root_paths=[str(root)],
                file_patterns=["*.abc"],
                exclude_patterns=["*publish*", "*_final*"],
                enable_dir_filter=False,
                enable_file_filter=True,
                min_age_days=5.0,
                min_size_bytes=1024,
                keep_latest_versions=1,
            )
            items = scan_directory(cfg)
            names = sorted(it.name for it in items)
            self.assertEqual(names, ["sim_v001.abc", "sim_v002.abc"])

            groups = summarize_by_extension(items)
            self.assertEqual(groups[0][0], ".abc")
            self.assertEqual(groups[0][1], 2)

    def test_multi_root_quarantine_and_csv_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            r1 = Path(tmp) / "shotA"
            r2 = Path(tmp) / "shotB"
            quarantine = Path(tmp) / "quarantine"
            log_dir = Path(tmp) / "logs"
            csv_path = Path(tmp) / "preview.csv"

            (r1 / "cache").mkdir(parents=True)
            (r1 / "cache" / "a.bgeo.sc").write_bytes(b"1" * 512)
            (r2 / "sub").mkdir(parents=True)
            (r2 / "sub" / "b.abc").write_bytes(b"2" * 1024)

            cfg = ScanConfig(
                root_paths=[str(r1), str(r2)],
                dir_patterns=["cache"],
                file_patterns=["*.abc"],
                calc_dir_size=True,
            )
            items = scan_directory(cfg)
            self.assertEqual(len(items), 2)

            exported = export_items_to_csv(items, csv_path)
            self.assertEqual(exported, 2)
            self.assertTrue(csv_path.exists())

            logger = CleanLogger(log_dir)
            summary = clean_items(
                items=items,
                root_path=f"{r1} ; {r2}",
                delete_mode=DeleteMode.QUARANTINE,
                dir_patterns=cfg.dir_patterns,
                file_patterns=cfg.file_patterns,
                logger=logger,
                quarantine_dir=str(quarantine),
            )
            self.assertEqual(summary.succeeded, 2)
            self.assertFalse((r1 / "cache").exists())
            self.assertFalse((r2 / "sub" / "b.abc").exists())

            q_session = Path(summary.quarantine_dir)
            self.assertTrue((q_session / "shotA" / "cache" / "a.bgeo.sc").exists())
            self.assertTrue((q_session / "shotB" / "sub" / "b.abc").exists())

    def test_preset_manager_and_cli_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            mgr = PresetManager(base / "presets.json")
            custom = Preset(
                name="Studio Pyro",
                dirs="pyro",
                files=".vdb",
                excludes="*_final*",
                min_age_days=7.0,
                keep_latest_versions=2,
            )
            mgr.upsert_custom(custom)

            reloaded = PresetManager(base / "presets.json")
            self.assertIsNotNone(reloaded.get("Studio Pyro"))

            export_file = base / "exported.json"
            self.assertGreaterEqual(reloaded.export_to(export_file), 1)
            self.assertTrue(reloaded.delete_custom("Studio Pyro"))
            self.assertEqual(reloaded.import_from(export_file), 1)

            # CLI dry-run smoke test
            proj = base / "proj"
            (proj / "geo").mkdir(parents=True)
            (proj / "geo" / "test.abc").write_bytes(b"0" * 128)
            csv_out = base / "cli_out.csv"

            code = run_cli(
                [
                    "--root",
                    str(proj),
                    "--dirs",
                    "geo",
                    "--dry-run",
                    "--export-csv",
                    str(csv_out),
                ],
                base_dir=base,
            )
            self.assertEqual(code, 0)
            self.assertTrue(csv_out.exists())
            self.assertTrue((proj / "geo").exists())

    def test_edge_cases_version_regex_overlap_and_quarantine_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            sub = root / "shot01"
            sub.mkdir(parents=True)

            # Names containing 'v' inside word ('env01') must match trailing v001/v002, not 'v01'
            for name in ("env01_v001.abc", "env01_v002.abc", "env01_v003.abc"):
                (sub / name).write_bytes(b"A" * 16)

            # Overlapping roots must not produce duplicate items
            cfg = ScanConfig(
                root_paths=[str(root), str(sub)],
                file_patterns=["*.abc"],
                enable_dir_filter=False,
                enable_file_filter=True,
                keep_latest_versions=1,
            )
            items = scan_directory(cfg)
            self.assertEqual(sorted(it.name for it in items), ["env01_v001.abc", "env01_v002.abc"])

            # Quarantine inside target directory must be blocked cleanly as FAILED
            cache_dir = root / "cache"
            cache_dir.mkdir()
            (cache_dir / "a.vdb").write_bytes(b"B" * 16)
            q_inside = cache_dir / "_q"
            items_dir = scan_directory(
                ScanConfig(root_path=str(root), dir_patterns=["cache"], enable_file_filter=False)
            )
            log_dir = Path(tmp) / "logs"
            logger = CleanLogger(log_dir)
            summary = clean_items(
                items=items_dir,
                root_path=str(root),
                delete_mode=DeleteMode.QUARANTINE,
                dir_patterns=["cache"],
                file_patterns=[],
                logger=logger,
                quarantine_dir=str(q_inside),
            )
            self.assertEqual(summary.failed, 1)
            self.assertEqual(summary.succeeded, 0)

            # Two sessions in the same second must not overwrite each other's log file
            summary2 = clean_items(
                items=[],
                root_path=str(root),
                delete_mode=DeleteMode.PERMANENT,
                dir_patterns=[],
                file_patterns=[],
                logger=logger,
            )
            self.assertNotEqual(summary.log_file, summary2.log_file)


if __name__ == "__main__":
    unittest.main()
