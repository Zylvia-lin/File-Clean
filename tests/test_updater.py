import unittest

from src.updater import is_newer_version, parse_version


class TestUpdater(unittest.TestCase):
    def test_parse_version(self) -> None:
        self.assertEqual(parse_version("v1.0.0"), (1, 0, 0))
        self.assertEqual(parse_version("V2.10.3"), (2, 10, 3))
        self.assertEqual(parse_version("1.2"), (1, 2))
        self.assertEqual(parse_version("invalid"), (0,))

    def test_is_newer_version(self) -> None:
        self.assertTrue(is_newer_version("v1.0.1", "v1.0.0"))
        self.assertTrue(is_newer_version("v1.10.0", "v1.2.0"))
        self.assertTrue(is_newer_version("v2.0.0", "v1.9.9"))
        self.assertFalse(is_newer_version("v1.0.0", "v1.0.0"))
        self.assertFalse(is_newer_version("v1.0.0", "v1.0.1"))


if __name__ == "__main__":
    unittest.main()
