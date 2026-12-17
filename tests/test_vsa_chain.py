import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from scripts.vsa.chain import run_source
from scripts.vsa.config import SourceTestConfig, VsaConfig
from scripts.vsa.runtime import CmdResult


class RunnerInfrastructureFailureTest(unittest.TestCase):
    def test_stage_preserves_runner_timeout(self):
        for stage, expected in (
            ("load_source", ["load"]),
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
                    True, 0, "", "", 2, {"data": [{"id": "1", "title": "Demo"}]}
                )
                runner.info.return_value = CmdResult(
                    True, 0, "", "", 3, {"data": {"chapters": {"2": "Chapter"}}}
                )
                getattr(runner, stage).return_value = CmdResult(False, 124, "", "RUNNER_TIMEOUT", 42)
                result = run_source(Mock(), js, SourceTestConfig("demo"), VsaConfig({}), None, runner)
                self.assertEqual([s.name for s in result.stages], expected)
                self.assertEqual((result.state, result.error_code), ("ERROR", "RUNNER_TIMEOUT"))
                last = result.stages[-1]
                self.assertEqual((last.state, last.elapsed_ms, last.error_code), ("ERROR", 42, "RUNNER_TIMEOUT"))
                self.assertEqual(last.evidence["evidence_type"], "runner")
                self.assertEqual(result.evidence["evidence_type"], "runner")
