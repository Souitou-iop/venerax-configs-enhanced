import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("e2e_health_check", ROOT / "scripts/e2e_health_check.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

TLS_TIMEOUT = b"<urlopen error _ssl.c:1001: The handshake operation timed out>"


class _ProbeStub:
    """临时替换 PROBES[wmanhua] 与 http_req, 避免真实联网。"""

    def __init__(self, key, responses, cross_check=None):
        self.key = key
        self.responses = list(responses)
        self.cross_check = cross_check
        self.calls = []

    def __enter__(self):
        self.original_probe = MODULE.hhc.PROBES.get(self.key)
        self.original_request = MODULE.http_req
        self.original_cross_check = MODULE.globalping_https_check
        MODULE.hhc.PROBES[self.key] = {
            "url": "https://www.wmanhua.com/",
            "headers": {},
            "method": "GET",
            "data": None,
        }
        MODULE.http_req = self._fake_request
        MODULE.globalping_https_check = self._fake_cross_check
        return self

    def _fake_request(self, url, **kwargs):
        self.calls.append(url)
        if not self.responses:
            raise AssertionError(f"unexpected extra request: {url}")
        return self.responses.pop(0)

    def _fake_cross_check(self, url):
        if self.cross_check is None:
            raise AssertionError(f"cross check should not run: {url}")
        return self.cross_check

    def __exit__(self, *exc):
        MODULE.http_req = self.original_request
        MODULE.globalping_https_check = self.original_cross_check
        if self.original_probe is None:
            MODULE.hhc.PROBES.pop(self.key, None)
        else:
            MODULE.hhc.PROBES[self.key] = self.original_probe
        return False


class HealthProbeTests(unittest.TestCase):
    def test_ykmh_cloudflare_is_environment_restriction(self):
        original_probe = MODULE.hhc.PROBES.get("ykmh")
        original_request = MODULE.http_req
        try:
            MODULE.hhc.PROBES["ykmh"] = {
                "url": "https://www.ykmh.net/",
                "headers": {},
                "method": "GET",
                "data": None,
            }
            MODULE.http_req = lambda *args, **kwargs: (403, b"<html><title>Just a moment...</title></html>", 120)
            result = MODULE.conn_probe("ykmh")
            self.assertEqual(result["verdict"], "BLOCKED")
            self.assertIn("Cloudflare", result["detail"])
            self.assertNotIn("亮绿灯", result["detail"])
            self.assertIn("ykmh", MODULE.KNOWN_RESTRICTED_SOURCES)
        finally:
            MODULE.http_req = original_request
            if original_probe is None:
                MODULE.hhc.PROBES.pop("ykmh", None)
            else:
                MODULE.hhc.PROBES["ykmh"] = original_probe

    def test_cycomic_overseas_datacenter_403_is_known_restriction(self):
        original_probe = MODULE.hhc.PROBES.get("cycomic")
        original_request = MODULE.http_req
        try:
            MODULE.hhc.PROBES["cycomic"] = {
                "url": "https://2cycomic.com/",
                "headers": {},
                "method": "GET",
                "data": None,
            }
            MODULE.http_req = lambda *args, **kwargs: (
                403,
                b'<!DOCTYPE html><html lang="en"><head><title>403 Forbidden</title></head></html>',
                340,
            )
            result = MODULE.conn_probe("cycomic")
            self.assertEqual(result["verdict"], "BLOCKED")
            self.assertIn("已知网络限制", result["detail"])
            self.assertIn("cycomic", MODULE.KNOWN_RESTRICTED_SOURCES)
        finally:
            MODULE.http_req = original_request
            if original_probe is None:
                MODULE.hhc.PROBES.pop("cycomic", None)
            else:
                MODULE.hhc.PROBES["cycomic"] = original_probe

    def test_tls_interrupt_retries_then_succeeds(self):
        """一次握手超时后重试成功, 不应判 DOWN(本次 Issue #14 的直接成因)。"""
        with _ProbeStub("wmanhua", [("ERR", TLS_TIMEOUT, 10000),
                                    (200, b"<html>ok</html>", 800)]) as stub:
            res = MODULE.conn_probe("wmanhua")
        self.assertEqual(res["verdict"], "OK_CONN")
        self.assertFalse(res["env_limited"])
        self.assertEqual(len(stub.calls), 2)
        self.assertTrue(any("重试记录" in step for step in res["steps"]))

    def test_tls_interrupt_confirmed_by_independent_network_is_environment_limit(self):
        """三次握手都超时, 但独立网络 HTTPS 可达: 站点在线, 归为出口网络限制而非站点故障。"""
        cross = {"ok": True, "code": 200, "evidence": ["JP/Tokyo (Oracle) → HTTP 200"], "error": None}
        with _ProbeStub("wmanhua", [("ERR", TLS_TIMEOUT, 10000)] * MODULE.CONN_ATTEMPTS,
                        cross_check=cross):
            res = MODULE.conn_probe("wmanhua")
        self.assertEqual(res["verdict"], "OK_CONN")
        self.assertTrue(res["env_limited"])
        self.assertIn("非站点故障", res["detail"])
        self.assertEqual(res["code"], 200)
        self.assertTrue(any("独立网络复核" in step for step in res["steps"]))

    def test_tls_interrupt_without_independent_evidence_stays_down(self):
        """握手超时且独立网络也拿不到结果时仍判 DOWN —— 复核失败不能变成漏报通道。"""
        cross = {"ok": False, "code": None, "evidence": [], "error": "globalping submit failed: 503"}
        with _ProbeStub("wmanhua", [("ERR", TLS_TIMEOUT, 10000)] * MODULE.CONN_ATTEMPTS,
                        cross_check=cross):
            res = MODULE.conn_probe("wmanhua")
        self.assertEqual(res["verdict"], "DOWN")
        self.assertFalse(res["env_limited"])
        self.assertIn("3 次尝试", res["detail"])

    def test_tls_interrupt_with_failing_independent_network_stays_down(self):
        """独立网络同样无响应时, 说明站点或线路真的有问题, 必须照常告警。"""
        cross = {"ok": False, "code": None,
                 "evidence": ["US/Buffalo (Cogent) → 无响应"], "error": None}
        with _ProbeStub("wmanhua", [("ERR", TLS_TIMEOUT, 10000)] * MODULE.CONN_ATTEMPTS,
                        cross_check=cross):
            res = MODULE.conn_probe("wmanhua")
        self.assertEqual(res["verdict"], "DOWN")
        self.assertFalse(res["env_limited"])

    def test_http_status_is_not_retried(self):
        """403 是站点明确答复, 不该重试也不该被改写成环境限制。"""
        with _ProbeStub("wmanhua", [(403, b"<html>forbidden</html>", 300)]) as stub:
            res = MODULE.conn_probe("wmanhua")
        self.assertEqual(res["verdict"], "BLOCKED")
        self.assertEqual(len(stub.calls), 1)
        self.assertFalse(res["env_limited"])

    def test_probe_sends_chinese_accept_language(self):
        """热门漫画缺中文语言头会返回 404, 探针必须带上 Accept-Language 才不误判。"""
        sent = {}
        original_request = MODULE.http_req

        def _capture(url, headers=None, **kwargs):
            sent.update(headers or {})
            return 200, b"<html>ok</html>", 500

        try:
            MODULE.http_req = _capture
            MODULE.conn_probe("remenmanhua")
        finally:
            MODULE.http_req = original_request
        self.assertEqual(sent.get("Accept-Language"), MODULE.ACCEPT_LANGUAGE_ZH)
        self.assertIn("zh", sent.get("Accept-Language", ""))

    def test_env_limited_source_does_not_enter_alert_state(self):
        """env_limited 不应累计连续异常; 已在告警态的源应在本轮恢复销单。"""
        with tempfile.TemporaryDirectory() as tmp:
            original_out = MODULE.OUT_DIR
            MODULE.OUT_DIR = Path(tmp)
            try:
                MODULE.save_probe_state(
                    {"wmanhua": {"consecutive_bad": 2, "alerted": True, "last_verdict": "DOWN"}})
                res = MODULE.result("OK_CONN", "conn", latency=1900, code=200, detail="ok")
                res["env_limited"] = True
                decision = MODULE.update_alert_state({"wmanhua": res}, {}, False, [])
                self.assertEqual(decision["recovered"], ["wmanhua"])
                self.assertEqual(decision["outstanding"], [])
                self.assertFalse(decision["should_alert"])
                self.assertEqual(MODULE.load_probe_state()["wmanhua"]["consecutive_bad"], 0)
            finally:
                MODULE.OUT_DIR = original_out

    def test_cross_check_ignores_cloud_networks_as_evidence(self):
        """复核结果只来自云厂商出口时不能当作独立证据, 否则等于自己证明自己。"""
        measurement = {
            "status": "finished",
            "results": [
                {"probe": {"country": "US", "city": "Des Moines", "network": "Microsoft"},
                 "result": {"statusCode": 200}},
                {"probe": {"country": "NL", "city": "Amsterdam", "network": "Microsoft"},
                 "result": {"statusCode": None, "rawOutput": "TLS handshake timed out"}},
            ],
        }
        original_urlopen = MODULE.urllib.request.urlopen
        original_sleep = MODULE.time.sleep

        class _Resp:
            def __init__(self, payload):
                self._payload = payload

            def read(self):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def _fake_urlopen(req, timeout=None):
            url = getattr(req, 'full_url', req)
            if isinstance(url, str) and url.endswith('/v1/measurements'):
                return _Resp(b'{"id": "abc"}')
            return _Resp(json.dumps(measurement).encode())

        try:
            MODULE.urllib.request.urlopen = _fake_urlopen
            MODULE.time.sleep = lambda *_: None
            result = MODULE.globalping_https_check("https://www.wmanhua.com/")
        finally:
            MODULE.urllib.request.urlopen = original_urlopen
            MODULE.time.sleep = original_sleep
        self.assertFalse(result["ok"])
        self.assertEqual(result["evidence"], [])
        self.assertIn("cloud-vendor", result["error"])

    def test_zaimanhua_falls_back_when_first_comic_returns_404_nosuchkey(self):
        """首本新更漫画 CDN 404 时顺位回退下一本, 全部失败才判 ERROR。"""
        fake_jpeg = b"\xff\xd8\xff\xe0" + b"0" * 64
        responses = [
            (200, json.dumps({"data": [{"comic_id": 89692}, {"comic_id": 86003}]}).encode(), 50),
            (200, json.dumps({"data": {"data": {"chapters": [{"data": [{"chapter_id": 101}]}]}}}).encode(), 50),
            (200, json.dumps({"data": {"data": {"page_url_hd": ["https://images.zaimanhua.com/bad.jpg"]}}}).encode(), 50),
            (404, b'{"Code":"NoSuchKey"}', 50),
            (200, json.dumps({"data": {"data": {"chapters": [{"data": [{"chapter_id": 202}]}]}}}).encode(), 50),
            (200, json.dumps({"data": {"data": {"page_url_hd": ["https://images.zaimanhua.com/ok.jpg"]}}}).encode(), 50),
            (200, fake_jpeg, 45),
        ]
        original_request = MODULE.http_req

        def _fake_request(url, **kwargs):
            return responses.pop(0)

        try:
            MODULE.http_req = _fake_request
            res = MODULE.e2e_zaimanhua()
        finally:
            MODULE.http_req = original_request

        self.assertEqual(res["verdict"], "OK_CONTENT")
        self.assertEqual(res["latency_ms"], 45)
        self.assertFalse(responses)

    def test_zaimanhua_errors_when_all_candidate_comics_fail(self):
        responses = [
            (200, json.dumps({"data": [{"comic_id": 1}, {"comic_id": 2}]}).encode(), 50),
            (200, json.dumps({"data": {"data": {"chapters": [{"data": [{"chapter_id": 11}]}]}}}).encode(), 50),
            (200, json.dumps({"data": {"data": {"page_url_hd": ["https://images.zaimanhua.com/1.jpg"]}}}).encode(), 50),
            (404, b'{"Code":"NoSuchKey"}', 50),
            (200, json.dumps({"data": {"data": {"chapters": [{"data": [{"chapter_id": 22}]}]}}}).encode(), 50),
            (200, json.dumps({"data": {"data": {"page_url_hd": ["https://images.zaimanhua.com/2.jpg"]}}}).encode(), 50),
            (404, b'{"Code":"NoSuchKey"}', 50),
        ]
        original_request = MODULE.http_req

        def _fake_request(url, **kwargs):
            return responses.pop(0)

        try:
            MODULE.http_req = _fake_request
            res = MODULE.e2e_zaimanhua()
        finally:
            MODULE.http_req = original_request

        self.assertEqual(res["verdict"], "ERROR")
        self.assertIn("comic=2", res["detail"])
        self.assertFalse(responses)

    def test_rumanhua_data_probe_ok(self):
        responses = [
            (200, b'<html><title>\xe5\xa6\x82\xe6\xbc\xab\xe7\x94\xbb</title><a href="/Abc1234/">x</a></html>', 100),
            (200, b'<a href="/Abc1234/Chap1.html">\xe7\xac\xac1\xe8\xaf\x9d</a>', 120),
            (200, b'<input id="secretData" value="deadbeef"><script src="/static/js/all2.js?v=2.3"></script>', 80),
        ]
        original_request = MODULE.http_req

        def _fake_request(url, **kwargs):
            return responses.pop(0)

        try:
            MODULE.http_req = _fake_request
            res = MODULE.e2e_rumanhua_data()
        finally:
            MODULE.http_req = original_request

        self.assertEqual(res["verdict"], "OK_DATA")
        self.assertEqual(res["tier"], "data")
        self.assertIn("图片字节由 VSA 覆盖", res["detail"])
        self.assertEqual(len(res["steps"]), 3)
        self.assertFalse(responses)

    def test_rumanhua_data_probe_rejects_missing_decoder_payload(self):
        responses = [
            (200, b'<title>\xe5\xa6\x82\xe6\xbc\xab\xe7\x94\xbb</title><a href="/Abc1234/">x</a>', 100),
            (200, b'<a href="/Abc1234/Chap1.html">\xe7\xac\xac1\xe8\xaf\x9d</a>', 120),
            (200, b'<html>no decoder here</html>', 80),
        ]
        original_request = MODULE.http_req

        def _fake_request(url, **kwargs):
            return responses.pop(0)

        try:
            MODULE.http_req = _fake_request
            res = MODULE.e2e_rumanhua_data()
        finally:
            MODULE.http_req = original_request

        self.assertEqual(res["verdict"], "ERROR")
        self.assertIn("章节缺少解密载荷/脚本", res["detail"])
        self.assertFalse(responses)

    def test_mangadex_verification_is_not_a_json_parse_failure(self):
        from unittest.mock import patch
        challenge = b"<html><title>MangaDex - Browser verification...</title></html>"
        with patch.object(MODULE, "http_req", return_value=(200, challenge, 12)):
            result = MODULE.e2e_mangadex()
        self.assertEqual(result["verdict"], "BLOCKED")
        self.assertIn("浏览器验证", result["detail"])
        with patch.object(MODULE, "http_req", return_value=(200, b"<html>bad gateway</html>", 12)):
            self.assertEqual(MODULE.e2e_mangadex()["verdict"], "ERROR")

    def test_ccc_image_headers(self):
        official_image = "https://storage.googleapis.com/creative-comic-collection-reader-private/page.jpg"
        details = {"chapters": [{"id": 7788, "access": {"kind": "free"}},
                                {"id": 7789, "access": {"kind": "paid"}}]}
        session = {"batch": {"images": [{"url": official_image}]}}
        for fake_img, expected in [(b"\xff\xd8\xff" + b"x" * 12, "OK_CONTENT"),
                                   (b"RIFF1234WEBPVP8 ", "OK_CONTENT"),
                                   (b"<html>blocked</html>", "ERROR")]:
            requests = []
            pending = [(200, json.dumps(details).encode(), 20),
                       (201, json.dumps(session).encode(), 30), (200, fake_img, 40)]
            def fake(url, **kwargs):
                requests.append((url, kwargs["method"]))
                return pending.pop(0)
            original_request = MODULE.http_req
            original_check = MODULE.in_ccc_maintenance
            try:
                MODULE.http_req = fake
                MODULE.in_ccc_maintenance = lambda now=None: False
                res = MODULE.e2e_ccc()
            finally:
                MODULE.http_req = original_request
                MODULE.in_ccc_maintenance = original_check
            self.assertEqual(res["verdict"], expected)
            self.assertTrue(requests[1][0].endswith("/7788/reader/session"))
            self.assertEqual(requests[1][1], "POST")
            self.assertEqual(requests[2], (official_image, "GET"))

    def test_ccc_maintenance_returns_maintenance_not_blocked(self):
        original_request = MODULE.http_req
        original_check = MODULE.in_ccc_maintenance

        try:
            MODULE.http_req = lambda *args, **kwargs: (403, b"", 10)
            MODULE.in_ccc_maintenance = lambda now=None: True
            res = MODULE.e2e_ccc()
        finally:
            MODULE.http_req = original_request
            MODULE.in_ccc_maintenance = original_check

        self.assertEqual(res["verdict"], "MAINTENANCE")
        self.assertEqual(res["code"], 403)
        self.assertIn("2026-12-12 00:00 至 2026-12-14 20:00", res["detail"])

    def test_ccc_after_maintenance_remains_blocked(self):
        original_request = MODULE.http_req
        original_check = MODULE.in_ccc_maintenance

        try:
            MODULE.http_req = lambda *args, **kwargs: (403, b"", 10)
            MODULE.in_ccc_maintenance = lambda now=None: False
            res = MODULE.e2e_ccc()
        finally:
            MODULE.http_req = original_request
            MODULE.in_ccc_maintenance = original_check

        self.assertEqual(res["verdict"], "BLOCKED")
        report = MODULE.build_problem_report({"ccc": res})
        self.assertIn("请求被拦截", report)
        self.assertNotIn("维护窗口", report)

    def test_maintenance_does_not_recover_alerted_source(self):
        original_out = MODULE.OUT_DIR
        with tempfile.TemporaryDirectory() as directory:
            try:
                MODULE.OUT_DIR = directory
                MODULE.save_probe_state(
                    {"ccc": {"consecutive_bad": 2, "alerted": True, "last_verdict": "BLOCKED"}})
                res = MODULE.result("MAINTENANCE", "data", code=403, detail="official maintenance")
                decision = MODULE.update_alert_state({"ccc": res}, {}, False, [])
                self.assertFalse(decision["should_alert"])
                self.assertEqual(decision["recovered"], [])
                self.assertIn("ccc", decision["outstanding"])
                state = MODULE.load_probe_state()["ccc"]
                self.assertTrue(state["alerted"])
                self.assertEqual(state["last_verdict"], "MAINTENANCE")
            finally:
                MODULE.OUT_DIR = original_out

    # ---------------- 拷贝漫画镜像故障转移 (Issue #18) ----------------

    @staticmethod
    def _copy_routes(fake_jpeg):
        """按 URL 前缀返回 (status, body, ms) 的伪响应表。"""
        detail_ok = json.dumps({"code": 200, "results": {
            "comic": {"uuid": "u-1"}, "groups": {"default": {"path_word": "default", "count": 2}}}}).encode()
        chapters_ok = json.dumps({"code": 200, "results": {
            "total": 2, "list": [{"uuid": "ch-1", "name": "1"}, {"uuid": "ch-2", "name": "2"}]}}).encode()
        chapter2_ok = json.dumps({"code": 200, "results": {"chapter": {
            "contents": [{"url": "https://img.example/c1x.jpg"}], "words": [0]}}}).encode()
        list_ok = json.dumps({"code": 200, "results": {"list": [{"path_word": "pw"}]}}).encode()
        msg_210 = json.dumps({"code": 210, "message": "請到官網更新最新APP"}).encode()
        return {
            "list": (200, list_ok, 50),
            "detail": (200, detail_ok, 60),
            "chapters": (200, chapters_ok, 70),
            "chapter2": (200, chapter2_ok, 80),
            "query": (200, json.dumps({"code": 200, "results": {"collect": None}}).encode(), 40),
            "image": (200, fake_jpeg, 30),
            "210": (200, msg_210, 45),
            "err": ("ERR", b"timeout", 500),
        }

    def _run_copy_probe(self, overrides):
        """overrides: {(endpoint_substr, kind): kind} —— 命中则用该 kind 的伪响应。"""
        fake_jpeg = b"\xff\xd8\xff" + b"0" * 32
        table = self._copy_routes(fake_jpeg)
        original_request = MODULE.http_req

        def fake(url, **kwargs):
            kind = None
            if url.endswith("/api/v3/comics?limit=1"):
                kind = "list"
            elif "/api/v3/comic2/" in url and url.endswith("platform=3"):
                kind = "detail"
            elif "/chapters?" in url:
                kind = "chapters"
            elif "/chapter2/" in url:
                kind = "chapter2"
            elif url.endswith("/query"):
                kind = "query"
            elif "img.example" in url:
                kind = "image"
            for (sub, k), override in overrides.items():
                if sub in url and k == kind:
                    kind = override
                    break
            return table[kind]

        try:
            MODULE.http_req = fake
            return MODULE.e2e_copy_manga(tempfile.mkdtemp())
        finally:
            MODULE.http_req = original_request

    def test_copy_probe_fails_over_when_primary_mirror_returns_210(self):
        """主镜像列表正常、详情 210 时, 应换下一个镜像走完整条链路而不是判整源异常。"""
        res = self._run_copy_probe({
            ("api.copy2000.online", "detail"): "210",
            ("api.copy-manga.com", "detail"): "210",
        })
        self.assertEqual(res["verdict"], "OK_CONTENT")
        self.assertTrue(any("api.mangacopy.com" in s for s in res["steps"]))

    def test_copy_probe_reports_risk_control_when_every_mirror_is_210(self):
        """全部镜像详情都 210 时判风控, 不是 ERROR —— 站点活着, 只是当前出口被限制。"""
        res = self._run_copy_probe({
            (ep, "detail"): "210" for ep in MODULE.COPY_ENDPOINTS
        })
        self.assertEqual(res["verdict"], "RISK_CONTROL")
        self.assertEqual(res["code"], 210)
        self.assertIn("210", res["detail"])

    def test_copy_probe_fails_over_when_primary_mirror_connection_drops(self):
        """主镜像详情连接被掐断(ERR)时同样应换镜像, 这正是 Issue #18 的告警形态。"""
        res = self._run_copy_probe({
            ("api.copy-manga.com", "detail"): "err",
            ("api.copy-manga.com", "chapters"): "err",
        })
        self.assertEqual(res["verdict"], "OK_CONTENT")


if __name__ == "__main__":
    unittest.main()
