from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from src.cleaner import clean_items
from src.logger import CleanLogger
from src.models import DeleteMode, ItemType, ScanConfig
from src.scanner import parse_patterns, scan_directory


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

    def test_scan_and_clean_with_detailed_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            log_dir = Path(tmp) / "logs"

            # Create sample structure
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

            # Uncheck tmp_cache so it must NOT be deleted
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

            # Verify filesystem state
            self.assertFalse((root / "shot01" / "geo").exists())
            self.assertFalse((root / "shot01" / "keep" / "hero.abc").exists())
            self.assertTrue((root / "shot01" / "keep" / "scene.hip").exists())
            self.assertTrue((root / "shot02" / "tmp_cache" / "junk.dat").exists())

            # Verify detailed log file
            self.assertTrue(os.path.isfile(summary.log_file))
            log_text = Path(summary.log_file).read_text(encoding="utf-8")
            self.assertIn("文件清理工具 - 清理日志", log_text)
            self.assertIn("hero.abc", log_text)
            self.assertIn("成功: 2", log_text)


if __name__ == "__main__":
    unittest.main()
