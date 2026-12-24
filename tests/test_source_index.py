import json
import tempfile
import unittest
from pathlib import Path

from scripts.source_assurance import (
    SourceTestConfig, VsaConfig, check_coverage, load_index,
)


class SourceIndexTest(unittest.TestCase):
    def test_duplicate_keys_and_filenames_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "index.json"
            original = {"key": "demo", "fileName": "demo.js"}
            for duplicate in ({"key": "other"}, {"fileName": "other.js"}):
                with self.subTest(duplicate=duplicate):
                    path.write_text(json.dumps([original, original | duplicate]))
                    with self.assertRaisesRegex(ValueError, "重复"):
                        load_index(path)

    def test_exemption_skips_live_requests_only(self):
        cfg = VsaConfig(sources={
            "demo": SourceTestConfig(key="demo", exempt=True, exempt_reason="login"),
        })
        index = {"demo": {"fileName": "demo.js", "version": "1.0"}}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            problems, ok = check_coverage(index, cfg, root)
            self.assertFalse(ok)
            self.assertEqual(problems[0]["code"], "SOURCE_FILE_MISSING")
            for version in ("1.1", "1.0"):
                with self.subTest(version=version):
                    (root / "demo.js").write_text(f"key = 'demo'\nversion = '{version}'\n")
                    problems, ok = check_coverage(index, cfg, root)
                    self.assertEqual(ok, version == "1.0")
                    if not ok:
                        self.assertEqual(problems[0]["code"], "SOURCE_METADATA_MISMATCH")

    def test_duplicate_yaml_keys_are_rejected(self):
        from scripts.source_assurance import load_config

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.yml"
            for content in ("  demo: {}\n  demo: {}", "  demo:\n    entry: search\n    entry: explore"):
                path.write_text("sources:\n" + content)
                with self.assertRaisesRegex(ValueError, "重复键"):
                    load_config(path)

    def test_string_false_cannot_silently_exempt_a_source(self):
        from scripts.source_assurance import load_config

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.yml"
            path.write_text('sources:\n  demo:\n    exempt: "false"\n')
            with self.assertRaisesRegex(ValueError, "exempt"):
                load_config(path)
