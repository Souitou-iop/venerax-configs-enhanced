import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.vsa.chain import _runner_payload, run_source
from scripts.vsa.config import SourceTestConfig, VsaConfig
from scripts.vsa.runtime import CmdResult


class RunnerInfrastructureFailureTest(unittest.TestCase):
    def test_stage_preserves_runner_timeout(self):
        for stage, expected in (
            ("load_source", ["load"]),
            ("search", ["load", "metadata", "search"]),
            ("info", ["load", "metadata", "search", "info"]),
            ("pages", ["load", "metadata", "search", "info", "pages"]),
        ):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as td:
                js = Path(td) / "demo.js"
                js.write_text('class Demo { name = "Demo"; version = "1.0.0"; }')
                runner = Mock()
                runner.load_source.return_value = CmdResult(
                    True, 0, "", "", 1, {"meta": {"key": "demo", "name": "Demo", "version": "1.0.0"}}
                )
                runner.search.return_value = CmdResult(
                    True, 0, "", "", 2, {"data": [{"id": "1", "title": "Demo"}, {"id": "2"}]}
                )
                runner.info.return_value = CmdResult(
                    True, 0, "", "", 3, {"data": {"chapters": {"group": {"2": "Chapter"}, "next": {"3": "Next"}}}}
                )
                getattr(runner, stage).return_value = CmdResult(False, 124, "", "RUNNER_TIMEOUT", 42)
                result = run_source(Mock(), js, SourceTestConfig("demo"), VsaConfig({}), None, runner)
                getattr(runner, stage).assert_called_once()
                self.assertEqual([s.name for s in result.stages], expected)
                self.assertEqual((result.state, result.error_code), ("ERROR", "RUNNER_TIMEOUT"))
                last = result.stages[-1]
                self.assertEqual((last.state, last.elapsed_ms, last.error_code), ("ERROR", 42, "RUNNER_TIMEOUT"))
                self.assertEqual(last.evidence["evidence_type"], "runner")
                self.assertEqual(result.evidence["evidence_type"], "runner")

    def test_bad_json_envelopes_and_nonzero_success_are_protocol_errors(self):
        for stdout, code in [('[]', 0), ('{"ok":"false"}', 0), ('{"ok":true}', 1)]:
            result = _runner_payload(Mock(stdout=stdout, returncode=code))
            self.assertEqual(result["error_code"], "RUNNER_PROTOCOL_ERROR")
            self.assertFalse(result["ok"])

    def test_image_timeout_is_not_a_site_failure(self):
        runner = Mock(strict=True)
        runner.load_source.return_value = CmdResult(
            True, 0, "", "", 1, {"meta": {"key": "demo", "version": "1.0"}}
        )
        runner.search.return_value = CmdResult(True, 0, "", "", 1, {"data": [{"id": "1"}]})
        runner.info.return_value = CmdResult(True, 0, "", "", 1, {"data": {"chapters": {"2": "A"}}})
        runner.pages.return_value = CmdResult(True, 0, "", "", 1, {"data": ["https://example.invalid/a"]})
        failure = {"ok": False, "error_origin": "runner", "error_code": "RUNNER_TIMEOUT"}
        with patch("scripts.vsa.chain.verify_images_via_runner", return_value=failure):
            result = run_source(Mock(), Path(__file__), SourceTestConfig("demo"), VsaConfig({}), None, runner)
        self.assertEqual((result.state, result.error_code), ("ERROR", "RUNNER_TIMEOUT"))
        self.assertEqual(result.evidence["evidence_type"], "runner")
