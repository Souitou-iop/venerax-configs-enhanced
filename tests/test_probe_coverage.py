import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import e2e_health_check as probe


class ProbeCoverageTests(unittest.TestCase):
    def test_all_sources_have_a_probe(self):
        entries = json.loads((Path(probe.ROOT) / "index.json").read_text())
        self.assertEqual({row["key"] for row in entries}, set(probe.hhc.PROBES))
        self.assertFalse(probe.CONTENT_PROBES.keys() & probe.DATA_PROBES.keys())
        self.assertLessEqual(probe.CONTENT_PROBES.keys() | probe.DATA_PROBES.keys(),
                             probe.hhc.PROBES.keys())

    def test_fast_errors_are_not_successes(self):
        for code in (404, 500, "503", 403, "429", "ERR", None):
            with self.subTest(code=code):
                self.assertNotIn("🟢", probe.mainland_badge(20, code))
        self.assertIn("🟢", probe.mainland_badge(20, 200))

    def test_globalping_missing_status_is_not_a_success(self):
        def reply(req, **kwargs):
            if hasattr(req, "data"):
                return io.BytesIO(b'{"id":"demo"}')
            return io.BytesIO(b'{"results":[{"result":{"timings":{"total":12}}}]}')

        probes = {key: {"url": "https://example.invalid/"} for key in "abc"}
        with patch.object(probe.hhc, "PROBES", probes), \
             patch.object(probe.hhc.urllib.request, "urlopen", side_effect=reply), \
             patch.object(probe.hhc.time, "sleep"):
            self.assertEqual(probe.hhc.probe_mainland_fallback_globalping(), (None, None))

    def test_temporary_identity_is_private_and_removed_on_failure(self):
        paths = []

        def capture(cmd, **kwargs):
            path = Path(cmd[cmd.index("-i") + 1])
            paths.append((path, path.stat().st_mode & 0o777, path.read_text()))
            raise TimeoutError("simulated")

        with tempfile.TemporaryDirectory() as td, patch.object(tempfile, "tempdir", td), \
             patch.object(probe.hhc.subprocess, "run", side_effect=capture):
            for _ in range(2):
                probe.hhc.probe_mainland_primary_ssh("example.invalid", "fixture")
            self.assertEqual(len(set(paths)), 2)
            for path, mode, contents in paths:
                self.assertEqual((mode, contents), (0o600, "fixture\n"))
                self.assertFalse(path.exists())
