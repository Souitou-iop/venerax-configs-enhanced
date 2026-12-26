import base64
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import e2e_health_check as health
from scripts import track_community_updates as tracker
from scripts.vsa.config import load_config
from scripts.vsa.schedule import choose, site_alerts
from scripts.vsa.diagnose_history import prune_history, snapshot_report, write_snapshot


class CommunityTests(unittest.TestCase):
    def test_default_branch_api_sanitizes_external_names(self):
        data = [{"key": "demo", "name": "@user | <a>\n", "version": "1.0.2"}]
        payload = base64.b64encode(json.dumps(data).encode()).decode()
        with patch.object(tracker, "api", return_value={"content": payload}) as call:
            entries = tracker.read_index("owner/project")
        call.assert_called_once_with("repos/owner/project/contents/index.json")
        self.assertEqual(entries["demo"], ["user  a", "1.0.2"])

    def test_aliases_retirements_and_community_duplicates(self):
        local = [{"key": "ManHuaGui", "version": "2.0"}, {"key": "manwaba", "version": "2.0"}]
        external = {
            "user/a": {"manhuagui": ["柜", "1.0"], "manwa": ["蛙", "1.0"],
                       "bukamh": ["布卡", "9.0"], "manga51": ["51", "2.0"], "new": ["新", "1.9"]},
            "user/b": {"New": ["新", "1.10"], "komga": ["Komga", "1.0"]},
        }
        found = tracker.candidates(local, external)
        self.assertEqual(set(found), {"new", "komga"})
        self.assertEqual(found["new"][3:], ["1.10", "user/b", 2])
        self.assertEqual(found["komga"][0], "自建书库")

    def test_outage_keeps_previous_data_and_cannot_clear_everything(self):
        def fetch(repo):
            if repo == "down":
                raise RuntimeError("unavailable")
            return {"new": ["新", "1.0"]}

        previous = {"down": {"demo": ["示例", "1.1"]}}
        with patch.object(tracker, "TRACKED_REPOSITORIES", [("down", ""), ("up", "")]):
            sources, failed = tracker.collect(previous, fetch)
            self.assertEqual(sources["down"], previous["down"])
            self.assertEqual(failed, ["down"])
        with patch.object(tracker, "TRACKED_REPOSITORIES", [("down", "")]):
            with self.assertRaises(RuntimeError):
                tracker.collect(previous, fetch)

    def test_only_edit_matching_bot_issue_when_rows_change(self):
        base = "repos/a/b/issues"
        original = {"number": 1, "title": tracker.TITLE, "body": tracker.HEADER,
                    "user": {"login": "github-actions[bot]"}}
        human = dict(original, user={"login": "someone"})
        with patch.object(tracker, "api", return_value=[human, original]) as api:
            item = tracker.find_board(base)
            self.assertIs(item, original)
            tracker.publish(base, item, tracker.HEADER + "\ncontent", {})
            self.assertEqual(api.call_args.args, (base + "/1", "PATCH"))
            original["body"] = api.call_args.kwargs["body"]
            api.reset_mock()
            tracker.publish(base, item, tracker.HEADER + "\ncontent", {})
            api.assert_not_called()


NOW = datetime(2026, 12, 25, 3, 30, tzinfo=timezone.utc)
CONTEXT = {"strict": True, "mode": "live", "runtime_build_id": "pin", "config_hash": "cfg"}


def record(days, states, scope="focused"):
    return {"complete": True, "context": CONTEXT, "scope": scope,
            "captured_at": (NOW - timedelta(days=days)).isoformat(),
            "sources": [{"key": key, "state": state, "source_sha256": "sha"} for key, state in states.items()]}


class ScheduleTests(unittest.TestCase):
    def test_non_utc_cli_stamps_live_report_in_utc_without_network(self):
        # Exercise the production writer with an exempt source and no external requests.
        config = load_config(Path("scripts/vsa_sources.yml"))
        exempt = next((k for k, item in config.sources.items() if item.exempt), None)
        if not exempt:
            self.skipTest("No exempt source available for this offline CLI check")
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            subprocess.run(
                [sys.executable, "scripts/source_assurance.py", "--sources", exempt,
                 "--runtime", str(tmp / "unused"), "--runner", str(tmp / "unused-runner"),
                 "--output", str(tmp), "--data-dir", str(tmp / "data")],
                env={**os.environ, "TZ": "Asia/Singapore", "GITHUB_STEP_SUMMARY": ""},
                capture_output=True, check=True, timeout=20,
            )
            data = json.loads(next(tmp.glob("vsa-live-*.json")).read_text())
            self.assertEqual(data["results"][0]["state"], "SKIP")
            self.assertEqual(data["meta"]["scope"], "focused")
            stamp = datetime.fromisoformat(data["meta"]["time"])
            self.assertEqual(stamp.utcoffset(), timedelta(0))
            self.assertLessEqual(stamp, datetime.now(timezone.utc))

    def test_bootstrap_manual_missed_sunday_and_changed_environment(self):
        for records in ([], [record(6, {}, "full")], [record(1, {})],
                        [dict(record(1, {}, "full"), complete=False)],
                        [dict(record(1, {}, "full"), context=dict(CONTEXT, strict=False))]):
            self.assertEqual(choose(records, {}, CONTEXT, NOW)[0], "full")
        full = record(1, {"a": "PASS"}, "full")
        self.assertEqual(choose([full], {"a": "sha"}, CONTEXT, NOW, manual=True)[0], "full")
        self.assertEqual(choose([full], {"a": "sha"}, CONTEXT, NOW)[0], "idle")

    def test_changed_and_missing_and_site_alert_override_a_pass(self):
        full = record(1, {"a": "PASS", "b": "PASS", "c": "PASS", "d": "PASS"}, "full")
        mode, keys = choose([full], {"a": "sha", "b": "changed", "c": "sha", "e": "sha"},
                            CONTEXT, NOW, alerts={"a", "retired"})
        self.assertEqual(mode, "focused")
        self.assertEqual(set(keys), {"a", "b", "e"})

    def test_failure_cooldown_and_blocked_recheck(self):
        states = {"a": "FAIL", "b": "BLOCKED", "c": "ERROR"}
        hashes = dict.fromkeys(states, "sha")
        full = record(5, states, "full")
        self.assertEqual(set(choose([full], hashes, CONTEXT, NOW)[1]), set(states))
        history = [record(4, states), full]
        self.assertEqual(set(choose(history, hashes, CONTEXT, NOW)[1]), {"a", "c"})
        self.assertEqual(choose(history + [record(1, states)], hashes, CONTEXT, NOW)[0], "idle")
        self.assertEqual(set(choose(history + [record(3, states)], hashes, CONTEXT, NOW)[1]), {"a", "c"})

    def test_probe_cache_and_light_tiers(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "probe_state.json"
            self.assertEqual(site_alerts(path), set())
            path.write_text(json.dumps({"core:copy_manga": {"alerted": True},
                                        "ccc": {"consecutive_bad": 1}, "hitomi": {"alerted": False}}))
            self.assertEqual(site_alerts(path), {"copy_manga", "ccc"})
            os.utime(path, (1, 1))
            self.assertEqual(site_alerts(path), set())
        counts = Counter(health.probe_tier(k, True, set()) for k in health.hhc.PROBES)
        self.assertEqual(counts["content"], len(health.CONTENT_PROBES) - len(health.VSA_DELEGATED))
        for k in health.VSA_DELEGATED:
            self.assertEqual(health.probe_tier(k, False, set()), "content")
            self.assertEqual(health.probe_tier(k, True, {k}), "content")
            self.assertEqual(health.probe_tier(k, True, set()), "conn")

    def test_pruning_uses_capture_date_not_checkout_time(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            for days in [3, 95]:
                item = snapshot_report({"meta": {"time": (datetime.now(timezone.utc) -
                                       timedelta(days=days)).isoformat()}, "results": []}, str(days))
                path = write_snapshot(item, folder)
                if days == 3:
                    os.utime(path, (1, 1))
            (folder / "other.json").write_text("{}")
            self.assertEqual(prune_history(folder), 1)
            self.assertTrue((folder / "3.json").exists())
            self.assertTrue((folder / "other.json").exists())
