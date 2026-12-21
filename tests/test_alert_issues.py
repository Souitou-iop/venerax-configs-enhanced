"""探活告警 Issue 自动销单逻辑的离线单测（scripts/alert_issues.py）。"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("alert_issues", ROOT / "scripts" / "alert_issues.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

NAME_TO_KEY = {
    "拷贝漫画 (主力源)": "core:copy_manga",
    "拷贝漫画": "copy_manga",
    "51漫画": "manga51",
    "布卡漫画": "bukamh",
    "CCC追漫台": "ccc",
    "如漫画": "rumanhua",
}


def _meta(**over):
    meta = {
        "has_alert": False,
        "triggered": [],
        "recovered": ["拷贝漫画 (主力源)", "拷贝漫画"],
        "outstanding": ["51漫画", "布卡漫画"],
        "recovered_keys": ["core:copy_manga", "copy_manga"],
        "outstanding_keys": ["manga51", "bukamh"],
        "name_to_key": NAME_TO_KEY,
    }
    meta.update(over)
    return meta


ISSUES = [
    {"number": 16, "title": "[🚨 探活异常告警] 源探测发现异常: 布卡漫画、51漫画、如漫画"},
    {"number": 17, "title": "[🚨 探活异常告警] 源探测发现异常: CCC追漫台"},
    {"number": 18, "title": "[🚨 探活异常告警] 源探测发现异常: 拷贝漫画 (主力源)、拷贝漫画"},
    {"number": 1, "title": "[社区更新动态] 发现社区漫画源有新版本或新源发布"},
]


def _by_number(actions):
    return {a["number"]: a for a in actions}


class AlertIssuesTests(unittest.TestCase):
    def test_issue_closes_when_all_its_own_sources_recovered(self):
        """已恢复源的 Issue 不应被其他长期告警源拖住（#17/#18 永远关不掉的根因）。"""
        got = _by_number(MODULE.decide_issue_actions(ISSUES, _meta()))
        self.assertEqual(got[18]["action"], "close")
        self.assertEqual(got[17]["action"], "close")
        self.assertIn("拷贝漫画", got[18]["body"])
        self.assertIn("CCC追漫台", got[17]["body"])

    def test_issue_stays_open_when_any_tracked_source_still_alerting(self):
        got = _by_number(MODULE.decide_issue_actions(ISSUES, _meta()))
        self.assertIsNone(got[16]["action"])

    def test_partial_recovery_comments_only_affected_issue(self):
        """只在本轮恢复了该 Issue 跟踪的源时才评论，避免每轮往所有 Issue 刷屏。"""
        meta = _meta(
            recovered=["如漫画"], recovered_keys=["rumanhua"],
            outstanding=["51漫画", "布卡漫画", "CCC追漫台", "拷贝漫画"],
            outstanding_keys=["manga51", "bukamh", "ccc", "copy_manga"],
        )
        got = _by_number(MODULE.decide_issue_actions(ISSUES, meta))
        self.assertEqual(got[16]["action"], "comment")
        self.assertIn("如漫画", got[16]["body"])
        self.assertIsNone(got[17]["action"])
        self.assertIsNone(got[18]["action"])

    def test_no_comment_when_nothing_recovered(self):
        meta = _meta(recovered=[], recovered_keys=[],
                     outstanding=["51漫画", "布卡漫画", "CCC追漫台", "拷贝漫画"],
                     outstanding_keys=["manga51", "bukamh", "ccc", "copy_manga"])
        got = _by_number(MODULE.decide_issue_actions(ISSUES, meta))
        self.assertIsNone(got[16]["action"])
        self.assertIsNone(got[17]["action"])
        self.assertIsNone(got[18]["action"])

    def test_non_alert_issues_are_never_touched(self):
        got = _by_number(MODULE.decide_issue_actions(ISSUES, _meta()))
        self.assertNotIn(1, got)

    def test_truncated_title_is_not_auto_closed(self):
        """标题写成「A、B、C 等N源」时列出的源不全，保守起见不自动关闭。"""
        issues = [{"number": 99, "title": "[🚨 探活异常告警] 源探测发现异常: 拷贝漫画、51漫画、布卡漫画 等5源"}]
        meta = _meta(recovered_keys=[], recovered=[], outstanding_keys=[], outstanding=[])
        got = _by_number(MODULE.decide_issue_actions(issues, meta))
        self.assertIsNone(got[99]["action"])

    def test_unknown_source_name_keeps_issue_open(self):
        issues = [{"number": 98, "title": "[🚨 探活异常告警] 源探测发现异常: 某个新源"}]
        meta = _meta(outstanding_keys=[], outstanding=[], recovered=[], recovered_keys=[])
        got = _by_number(MODULE.decide_issue_actions(issues, meta))
        self.assertIsNone(got[98]["action"])

    def test_global_alert_issue_closes_only_when_nothing_outstanding(self):
        issues = [{"number": 4, "title": "[🚨 探活异常告警] 漫画源或测速引擎发生严重异常"}]
        still = _by_number(MODULE.decide_issue_actions(
            issues, _meta(recovered=[], recovered_keys=[])))
        self.assertIsNone(still[4]["action"])
        all_clear = _by_number(MODULE.decide_issue_actions(
            issues, _meta(outstanding=[], outstanding_keys=[], recovered=["拷贝漫画"],
                          recovered_keys=["copy_manga"])))
        self.assertEqual(all_clear[4]["action"], "close")


if __name__ == "__main__":
    unittest.main()
