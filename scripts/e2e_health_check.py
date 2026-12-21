#!/usr/bin/env python3
"""
VeneraX E2E (Content-Level) Health Check — 端到端内容级探针（新一代，试用版）

与 scripts/hybrid_health_check.py（现行 CI 探针）的核心区别：
  现行探针只验证「服务器有响应」（读 512 字节 + 403/429/210 也算成功），
  本脚本验证「真的能读到漫画」：搜索 → 详情 → 章节列表 → 图片 URL → 下载图片字节 → 校验 magic bytes。

判定等级（诚实分类，403/429/210/配额耗尽一律不给绿灯）：
  OK_CONTENT      🟢 端到端正常 —— 真实下载到图片字节并校验通过（content 级）
  OK_DATA         🟢 数据接口正常 —— 业务接口返回可解析数据（data 级）
  OK_CONN         🟢 可连通 —— 仅状态码连通性验证（conn 级）
  RISK_CONTROL    🟠 风控/限频 —— 210 限频、每日图片配额耗尽等（服务活着但读不了内容）
  LOGIN_REQUIRED  🟡 需登录 —— 接口正常但内容需要账号
  MAINTENANCE     🟠 官方维护 —— 计划内停服，暂不计入故障/告警
  BLOCKED         🔴 被拦截 —— 403/429 等（现行探针会把这些亮绿灯，本脚本修复）
  DOWN            ❌ 无法直连
  ERROR           ⚠️ 探测异常（结构变化、解析失败等，需要维护者关注）

大陆一列复用 hybrid 的双引擎（SSH 私有探针 → Globalping 故障转移），本脚本不重复实现。

输出（默认写入 work/e2e_run/，绝不修改真实 README.md）：
  results.json                 全量探测明细
  README_section_preview.md    若采纳本方案，README 将被替换成的新区块预览（含起止标记）
  step_summary.md              等同 GITHUB_STEP_SUMMARY 的内容
  has_alert.txt / health_check_alert.md  告警产物（与现有 workflow 告警步骤对接）

正式接入 GitHub Actions 时：把 workflow 里 `python scripts/hybrid_health_check.py`
换成 `python scripts/e2e_health_check.py`，并让 update_readme 真写 README（当前注释保留）。
"""

import json
import os
import re
import ssl
import struct
import sys
import time
import argparse
from pathlib import Path
import uuid
import base64
import hashlib
import hmac as hmac_mod
import importlib.util
import random
import subprocess
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.environ.get('E2E_OUT_DIR') or os.path.join(ROOT, 'work', 'e2e_run')
PRODUCTION = False
WRITE_README = False
KNOWN_RESTRICTED_SOURCES = {'ikmmh', 'ManHuaGui', 'ykmh'}
BEIJING_TZ = timezone(timedelta(hours=8))
CCC_MAINTENANCE_START = datetime(2026, 12, 12, 0, 0, tzinfo=BEIJING_TZ)
CCC_MAINTENANCE_END = datetime(2026, 12, 14, 20, 0, tzinfo=BEIJING_TZ)
CCC_MAINTENANCE_WINDOW = '2026-12-12 00:00 至 2026-12-14 20:00（UTC+8）'


def in_ccc_maintenance(now=None):
    now = now or datetime.now(BEIJING_TZ)
    return CCC_MAINTENANCE_START <= now <= CCC_MAINTENANCE_END

UA_BROWSER = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
              'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')

# 浏览器默认会带 Accept-Language; 部分中文站(如热门漫画 m.remenmanhua.com)缺中文语言头
# 会直接返回 404 而不是页面, 探针漏发这个头就会把在线站点判成故障。
ACCEPT_LANGUAGE_ZH = 'zh-CN,zh;q=0.9'

# 载入现行 hybrid 探针模块：复用其 PROBES 配置、pica 签名、双时间、Globalping 大陆引擎
_spec = importlib.util.spec_from_file_location("hhc", os.path.join(ROOT, 'scripts', 'hybrid_health_check.py'))
hhc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hhc)

# ---------------------------------------------------------------- 基础工具

def http_req(url, headers=None, data=None, method="GET", timeout=12, max_bytes=12 * 1024 * 1024, insecure=False):
    """返回 (status, body_bytes, elapsed_ms)；网络异常时 status='ERR'。
    insecure=True 时跳过 TLS 证书校验（仅用于证书链损坏的自家图片 CDN，如包子 bzcdn.net）。"""
    h = {"User-Agent": UA_BROWSER, "Accept-Language": ACCEPT_LANGUAGE_ZH}
    if headers:
        h.update(headers)
    url = urllib.parse.quote(url, safe=":/?&=#%+@[]!$'()*;,~-._")
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    ctx = ssl._create_unverified_context() if insecure else None
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            body = resp.read(max_bytes)
            return resp.status, body, int((time.time() - t0) * 1000)
    except urllib.error.HTTPError as e:
        try:
            body = e.read(4096)
        except Exception:
            body = b""
        return e.code, body, int((time.time() - t0) * 1000)
    except Exception as e:
        return "ERR", str(e).encode(), int((time.time() - t0) * 1000)


def img_magic(body):
    """识别图片 magic bytes（含 AVIF/HEIC 容器）。"""
    if len(body) < 12:
        return None
    if body[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if body[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "WebP"
    if body[:4] == b"GIF8":
        return "GIF"
    if body[4:8] == b"ftyp" and body[8:12] in (b"avif", b"avis", b"mif1", b"heic"):
        return "AVIF"
    if body[:2] == b"\x1f\x8b":
        return "GZIP(非图片)"
    head = body[:300].lower()
    if b"<html" in head or b"<!doctype" in head:
        return "HTML(非图片)"
    return None


def json_body(body):
    try:
        return json.loads(body.decode("utf-8", "ignore"))
    except Exception:
        return None


# ---------------------------------------------------------------- JS packer / LZString 解码工具

_B36 = '0123456789abcdefghijklmnopqrstuvwxyz'


def _packer_e(n, a):
    """Dean Edwards packer 的 e(c): 数字按进制 a 编码 (JS toString(36) + charCode 变体)。"""
    pre = _packer_e(n // a, a) if n >= a else ''
    n = n % a
    return pre + (chr(n + 29) if n > 35 else _B36[n])


def unpack_packer_words(raw_p, a, c, k):
    """manhuaren 式解包: d[e(i)] = k[i] || e(i), 再把 payload 里全部单词查表替换。"""
    d = {}
    for i in range(c - 1, -1, -1):
        w = k[i] if i < len(k) else ''
        d[_packer_e(i, a)] = w or _packer_e(i, a)
    return re.sub(r'\b\w+\b', lambda m: d.get(m.group(0), m.group(0)), raw_p)


def unpack_packer_tokens(raw_p, a, c, k):
    """manhuagui 式解包: 仅把 payload 中出现在词典里的 token 逐个替换。"""
    out = raw_p
    for i in range(c - 1, -1, -1):
        if i < len(k) and k[i]:
            out = re.sub(r'\b%s\b' % re.escape(_packer_e(i, a)),
                         lambda m, rep=k[i]: rep, out)
    return out


def lzstring_decompress_b64(s):
    """LZString.decompressFromBase64 的 Python 移植 (与 manhuagui.js 内置实现逐行对应)。"""
    if s is None:
        return ""
    if s == "":
        return None
    key_str = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="
    base_rev = {ch: i for i, ch in enumerate(key_str)}
    length, reset_value = len(s), 32
    get_next = lambda i: base_rev[s[i]]
    dictionary = [0, 1, 2]
    enlarge_in, dict_size, num_bits = 4, 4, 3
    result = []
    data = {"val": get_next(0), "position": reset_value, "index": 1}

    def read_bits(maxpower):
        bits, power = 0, 1
        while power != maxpower:
            resb = data["val"] & data["position"]
            data["position"] >>= 1
            if data["position"] == 0:
                data["position"] = reset_value
                data["val"] = get_next(data["index"])
                data["index"] += 1
            bits |= (1 if resb > 0 else 0) * power
            power <<= 1
        return bits

    nxt = read_bits(4)
    if nxt == 0:
        c = chr(read_bits(256))
    elif nxt == 1:
        c = chr(read_bits(65536))
    elif nxt == 2:
        return ""
    else:
        return None
    dictionary.append(c)
    w = c
    result.append(c)
    while True:
        if data["index"] > length:
            return ""
        c = read_bits(1 << num_bits)
        if c == 0:
            dictionary.append(chr(read_bits(256)))
            c = dict_size
            dict_size += 1
            enlarge_in -= 1
        elif c == 1:
            dictionary.append(chr(read_bits(65536)))
            c = dict_size
            dict_size += 1
            enlarge_in -= 1
        elif c == 2:
            return "".join(result)
        if enlarge_in == 0:
            enlarge_in = 1 << num_bits
            num_bits += 1
        if c < len(dictionary) and dictionary[c]:
            entry = dictionary[c]
        elif c == dict_size:
            entry = w + w[0]
        else:
            return None
        result.append(entry)
        dictionary.append(w + entry[0])
        dict_size += 1
        enlarge_in -= 1
        w = entry
        if enlarge_in == 0:
            enlarge_in = 1 << num_bits
            num_bits += 1


def result(verdict, tier, latency=-1, code=None, detail="", steps=None):
    return {"verdict": verdict, "tier": tier, "latency_ms": latency, "code": code,
            "detail": detail, "steps": steps or [], "env_limited": False}


def body_snippet(body, limit=80):
    """压缩响应体成一行，供告警详情引用（5xx 常只有 WAF/网关错误页，正文即线索）。"""
    if not isinstance(body, (bytes, bytearray)) or not body:
        return ''
    text = re.sub(r'\s+', ' ', body.decode('utf-8', 'ignore')).strip()
    return text[:limit]


def get_dual_time_str(include_seconds=False):
    return hhc.get_dual_time_str(include_seconds)

# ---------------------------------------------------------------- 连通级重试与 TLS 掐断识别

# 机房/云出口(如 GitHub Actions 的 Azure 网段)会对部分站点的 TLS 握手做间歇性丢弃:
# 同一秒内换节点即 200, 而握手超时既不代表站点宕机, 也不该按站点故障告警。
TLS_INTERRUPT_HINTS = (
    'handshake operation timed out',
    'handshake failure',
    'handshake',
    'ssl.c:',
    'tlsv1 alert',
    'connection reset by peer',
    'connection closed before',
    'connection terminated during handshake',
    'eof occurred in violation of protocol',
)

CONN_ATTEMPTS = 3
CONN_RETRY_DELAY = 1.0

# 独立网络复核: GitHub Actions 的 Azure 出口会被部分站点间歇性掐断 TLS 握手,
# 用 Globalping 从非 Microsoft 网络复测同一 HTTPS 地址, 才能区分「站点故障」与「出口限制」。
CROSS_CHECK_LOCATIONS = ({'country': 'US'}, {'country': 'JP'}, {'country': 'DE'},
                         {'country': 'SG'}, {'country': 'GB'})
CROSS_CHECK_TIMEOUT = 25
CLOUD_EGRESS_NETWORKS = ('microsoft', 'azure')


def is_tls_interrupt(body):
    """判断 ERR 响应体是否属于 TLS 握手被掐断/超时这类可重试的网络层异常。"""
    if not isinstance(body, (bytes, bytearray)) or not body:
        return False
    text = body.decode('utf-8', 'ignore').lower()
    return any(hint in text for hint in TLS_INTERRUPT_HINTS)


def globalping_https_check(url):
    """从独立网络复测同一 HTTPS 地址。

    返回 {'ok': bool, 'code': int|None, 'evidence': [str], 'error': str|None}；
    ok=True 表示有非云厂商探针完成了 TLS 握手并拿到 2xx/3xx，即站点在线而当前出口链路有问题。
    任何 API 异常都降级为无证据(ok=False)，让源照常进入告警流程，绝不因为复核失败而放过真实故障。
    """
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != 'https' or not parsed.netloc:
        return {'ok': False, 'evidence': [], 'error': 'not an https url'}
    payload = {
        'target': parsed.netloc,
        'type': 'http',
        'measurementOptions': {
            'request': {'method': 'GET', 'path': parsed.path or '/',
                        'headers': {'User-Agent': UA_BROWSER}},
            'protocol': 'HTTPS',
        },
        'locations': [dict(loc) for loc in CROSS_CHECK_LOCATIONS],
    }
    try:
        req = urllib.request.Request(
            'https://api.globalping.io/v1/measurements',
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'User-Agent': 'VeneraX-HealthCheck/1.0'},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            measurement_id = json.loads(resp.read().decode('utf-8'))['id']
    except Exception as e:
        return {'ok': False, 'evidence': [], 'error': f'globalping submit failed: {e}'}

    deadline = time.time() + CROSS_CHECK_TIMEOUT
    data = {}
    while time.time() < deadline:
        time.sleep(2)
        try:
            with urllib.request.urlopen(
                    f'https://api.globalping.io/v1/measurements/{measurement_id}', timeout=8) as resp:
                data = json.loads(resp.read().decode('utf-8'))
        except Exception as e:
            return {'ok': False, 'evidence': [], 'error': f'globalping poll failed: {e}'}
        if data.get('status') in ('finished', 'failed'):
            break

    evidence, ok, ok_code, cloud_only = [], False, None, 0
    for item in data.get('results') or []:
        probe = item.get('probe') or {}
        res = item.get('result') or {}
        network = str(probe.get('network') or '')
        if any(cloud in network.lower() for cloud in CLOUD_EGRESS_NETWORKS):
            # 与 runner 同属云厂商出口, 无法证明是「当前出口」的问题, 不作为证据。
            cloud_only += 1
            continue
        where = f"{probe.get('country', '?')}/{probe.get('city', '?')} ({network or '未知网络'})"
        code = res.get('statusCode')
        if isinstance(code, int):
            evidence.append(f"{where} → HTTP {code}")
            if 200 <= code < 400:
                ok = True
                ok_code = code if ok_code is None else ok_code
        else:
            evidence.append(f"{where} → 无响应")
    if evidence:
        error = None
    elif cloud_only:
        error = f'only cloud-vendor probes answered ({cloud_only})'
    else:
        error = data.get('status') or 'no independent result'
    return {'ok': ok, 'code': ok_code, 'evidence': evidence, 'error': error}


def conn_request(url, headers, data, method, timeout):
    """带重试的连通级请求: 只有 TLS 握手类异常才重试, HTTP 状态码一律不重试。"""
    attempts = []
    code, body, ms = 'ERR', b'', -1
    for attempt in range(1, CONN_ATTEMPTS + 1):
        code, body, ms = http_req(url, headers=headers, data=data, method=method, timeout=timeout)
        attempts.append((code, ms))
        if code != 'ERR' or not is_tls_interrupt(body) or attempt == CONN_ATTEMPTS:
            break
        time.sleep(CONN_RETRY_DELAY)
    return code, body, ms, attempts

# ---------------------------------------------------------------- 判定徽章（修复版）

VERDICT_BADGE = {
    'OK_CONTENT':     '🟢 **端到端正常**',
    'OK_DATA':        '🟢 **数据接口正常**',
    'OK_CONN':        '🟢 **可连通**',
    'RISK_CONTROL':   '🟠 **风控/限频**',
    'LOGIN_REQUIRED': '🟡 **需登录**',
    'MAINTENANCE':    '🟠 **官方维护**',
    'BLOCKED':        '🔴 **被拦截**',
    'DOWN':           '❌ **无法直连**',
    'ERROR':          '⚠️ **探测异常**',
    'NOT_IMPLEMENTED':'⚪ **内容级待接入**',
}

# 异常源报告用的人话解释: 判定 -> (问题标题, 一句话说明)
PROBLEM_EXPLAIN = {
    'DOWN':           '❌ **无法连通** —— 服务器完全无响应',
    'BLOCKED':        '🔴 **请求被拦截** (403/429) —— 无法确认内容是否可用',
    'RISK_CONTROL':   '🟠 **风控/限频 —— 图片加载不出** —— 接口活着但读内容被限制',
    'ERROR':          '⚠️ **探测异常** —— 返回了意料之外的内容，需人工关注',
}


def build_problem_report(overseas):
    """README 异常源报告: 只列实际故障/拦截/探测异常；需登录不是源故障。"""
    problems = [(k, v) for k, v in overseas.items() if v['verdict'] in PROBLEM_EXPLAIN]
    if not problems:
        n_content = sum(1 for v in overseas.values() if v['tier'] == 'content')
        n_ok = sum(1 for v in overseas.values() if v['verdict'] == 'OK_CONTENT')
        return (f"### ✅ 本次探测未发现异常源\n\n"
                f"内容级探测覆盖 {n_content} 个源，其中 **{n_ok} 个真实下载到漫画图片**，其余为需登录/风控冷却等非故障状态。\n\n")
    md = f"### 🚨 异常源报告（本次探测发现 {len(problems)} 个源存在问题）\n\n"
    md += ("> 以下按各源实际探测深度报告异常；连通级只反映入口响应，"
           "不代表正文图片通过或失败。\n\n")
    md += "| 漫画源 | 探测深度 | 出了什么问题 | 具体情况 |\n| :--- | :--- | :--- | :--- |\n"
    for k, v in problems:
        explanation = PROBLEM_EXPLAIN[v['verdict']]
        detail = v['detail'] or '—'
        if k == 'ccc' and v['verdict'] == 'BLOCKED':
            now = datetime.now(BEIJING_TZ)
            if now < CCC_MAINTENANCE_START:
                explanation = '🟠 **计划维护** —— 维护窗口尚未开始'
            elif now <= CCC_MAINTENANCE_END:
                explanation = '🟠 **官方维护中** —— 维护窗口内暂不按源代码故障处理'
            else:
                explanation = '🔴 **维护窗口已结束仍不可用** —— 需要继续排查服务状态'
            detail = f'官方维护窗口：{CCC_MAINTENANCE_WINDOW}；{detail}'
        md += f"| **{hhc.PROBES[k]['name']}** | {v['tier']} | {explanation} | {detail} |\n"
    return md + "\n"


def mainland_badge(latency_ms, code):
    """现行 format_badge 的修复版：403/429/210 不再给绿灯。"""
    if code in ['ERR', None] or latency_ms < 0:
        return '❌ **无法直连** (阻断)'
    if code in (401,):
        return f'🟡 **需登录** (`~{latency_ms}ms`)'
    if code in (403, 429, 210):
        return f'🔴 **被拦截/限频** (`HTTP {code}`)'
    if latency_ms < 500:
        return f'🟢 **秒开** (`~{latency_ms}ms`)'
    if latency_ms <= 1500:
        return f'🟢 **良好** (`~{latency_ms}ms`)'
    if latency_ms <= 3500:
        return f'🟡 **偏慢** (`~{latency_ms}ms`)'
    return f'🟡 **高延迟** (`~{latency_ms}ms`)'

# ---------------------------------------------------------------- 内容级 E2E 探针

COPY_ENDPOINTS = [
    'https://api.copy2000.online',
    'https://api.copy-manga.com',
    'https://api.mangacopy.com',
    'https://api.copy202601.com',
]


def load_copy_device_identity(out_dir):
    """拷贝漫画稳定设备身份：随首次运行生成并固定复用。
    之前实测教训：每次随机设备 ID 高频探测会触发 210 风控，固定身份 + 低频探测才能长期稳定。"""
    path = os.path.join(out_dir, 'copy_device.json')
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    alnum = letters + "0123456789" + letters.lower()
    ident = {
        "device": (''.join(random.choice(letters + "0123456789") for _ in range(3)) + "." +
                   ''.join(random.choice("0123456789") for _ in range(6)) + "." +
                   ''.join(random.choice("0123456789") for _ in range(3))),
        "pseudoid": ''.join(random.choice(alnum) for _ in range(16)),
        "deviceinfo": f"{random.randint(1000000, 9999999)}V-{random.randint(1000, 9999)}",
    }
    os.makedirs(out_dir, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(ident, f)
    return ident


def full_copy_headers(ident):
    now = datetime.now()
    dt = f"{now.year}.{now.month:02d}.{now.day:02d}"
    ts = str(int(now.timestamp()))
    secret = base64.b64decode("M2FmMDg1OTAzMTEwMzJlZmUwNjYwNTUwYTA1NjNhNTM=")
    sig = hmac_mod.new(secret, ts.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "User-Agent": "COPY/3.0.9", "source": "copyApp", "deviceinfo": ident["deviceinfo"],
        "dt": dt, "platform": "3", "referer": "com.copymanga.app-3.0.9", "version": "3.0.9",
        "device": ident["device"], "pseudoid": ident["pseudoid"],
        "Accept": "application/json", "region": "0", "authorization": "Token",
        "umstring": "b4c89ca4104ea9a97750314d791520ac",
        "x-auth-timestamp": ts, "x-auth-signature": sig,
    }


def copy_image_headers():
    now = datetime.now()
    return {"User-Agent": "COPY/3.0.9", "referer": "com.copymanga.app-3.0.9",
            "dt": f"{now.year}.{now.month:02d}.{now.day:02d}"}


def _copy_is_210(code, body):
    """拷贝漫画把 210 放在 HTTP 状态码和 JSON body 的 code 字段两处(镜像行为不一致)。"""
    if code == 210:
        return True
    if isinstance(code, int) and 200 <= code < 300:
        d = json_body(body)
        return isinstance(d, dict) and d.get("code") == 210
    return False


def _copy_210_message(body):
    d = json_body(body)
    if isinstance(d, dict):
        return str(d.get("message") or (d.get("results") or {}).get("detail") or "")
    return body_snippet(body)


def _copy_ok_json(code, body):
    if code != 200:
        return None
    d = json_body(body)
    if isinstance(d, dict) and d.get("code") == 200:
        return d
    return None


def e2e_copy_manga(out_dir):
    """拷贝漫画：列表 → 详情(分组) → 章节 → 章节图片 → 下载图片字节。

    关键点: 列表接口只验「端点活着」, 阅读链路(detail/chapters/chapter2)可能被
    单独风控(210)或掐断(ERR)。所以每一步都按 COPY_ENDPOINTS 逐个镜像重试,
    只有全部镜像都在同一步失败才判该步结论 —— 单条镜像抖动不再误报整源故障。
    """
    steps, headers = [], full_copy_headers(load_copy_device_identity(out_dir))

    base, list_data = None, None
    list_210 = None
    for ep in COPY_ENDPOINTS:
        code, body, ms = http_req(f"{ep}/api/v3/comics?limit=1", headers=headers, timeout=10)
        steps.append(f"列表 {ep} → HTTP {code} ({ms}ms)")
        d = _copy_ok_json(code, body)
        if d is not None:
            items = (d.get("results") or {}).get("list") or []
            if items:
                base, list_data = ep, d
                break
            steps.append("  列表为空, 换下一镜像")
            continue
        if _copy_is_210(code, body):
            list_210 = _copy_210_message(body)
            steps.append(f"  210 风控: {list_210[:100]}")
    if not base:
        if list_210 is not None:
            return result('RISK_CONTROL', 'content', code=210,
                          detail=f"全部镜像列表接口被 210 风控拦截: {list_210[:160]}", steps=steps)
        return result('DOWN', 'content', detail='全部镜像不可达', steps=steps)

    try:
        path_word = list_data["results"]["list"][0]["path_word"]
    except Exception:
        return result('ERROR', 'content', detail=f"列表结构异常: {str(list_data)[:150]}", steps=steps)
    steps.append(f"path_word = {path_word}")

    # 镜像优先级: 命中的列表镜像排最前, 其余镜像顺延
    mirrors = [base] + [ep for ep in COPY_ENDPOINTS if ep != base]

    # --- 详情 ---
    detail_mirror, detail_210, detail_last = None, None, None
    for ep in mirrors:
        code, body, ms = http_req(f"{ep}/api/v3/comic2/{path_word}?in_mainland=false&platform=3",
                                  headers=headers, timeout=10)
        steps.append(f"详情 {ep} → HTTP {code} ({ms}ms)")
        d = _copy_ok_json(code, body)
        if d is not None and (d.get("results") or {}).get("comic"):
            detail_mirror = ep
            detail_data = d["results"]
            break
        if _copy_is_210(code, body):
            detail_210 = _copy_210_message(body)
        else:
            detail_last = f"HTTP {code}"
    if not detail_mirror:
        if detail_210 is not None:
            return result('RISK_CONTROL', 'content', code=210,
                          detail=f"全部镜像详情接口被 210 风控拦截: {detail_210[:160]}", steps=steps)
        return result('ERROR', 'content',
                      detail=f"详情接口全部镜像异常 ({detail_last or '无响应'})", steps=steps)

    group_path, group_count = "default", None
    try:
        groups = detail_data.get("groups") or {}
        if groups:
            first = list(groups.values())[0]
            group_path = first["path_word"]
            group_count = first.get("count")
    except Exception:
        pass
    steps.append(f"分组 = {group_path}" + (f" (应含 {group_count} 话)" if group_count else ""))

    # --- 章节列表 ---
    chapter_ep, uuid_, chap_210, chap_last = None, None, None, None
    for ep in mirrors:
        code, body, ms = http_req(
            f"{ep}/api/v3/comic/{path_word}/group/{group_path}/chapters?limit=100&offset=0&in_mainland=false",
            headers=headers, timeout=10)
        steps.append(f"章节列表 {ep} → HTTP {code} ({ms}ms)")
        d = _copy_ok_json(code, body)
        if d is not None:
            r = d.get("results") or {}
            items = r.get("list") or r.get("chapters") or []
            if items and items[0].get("uuid"):
                uuid_ = items[0]["uuid"]
                chapter_ep = ep
                break
            # 200 但空列表: 与 groups.count 矛盾时是软风控形态, 换镜像再试
            if group_count:
                chap_210 = f"返回空列表 (分组计数 {group_count} 话)"
            else:
                chap_last = "章节列表为空"
            continue
        if _copy_is_210(code, body):
            chap_210 = _copy_210_message(body)
        else:
            chap_last = f"HTTP {code}"
    if not uuid_:
        if chap_210 is not None:
            return result('RISK_CONTROL', 'content', code=210,
                          detail=f"章节接口被风控拦截/返回空列表: {chap_210[:160]}", steps=steps)
        return result('ERROR', 'content',
                      detail=f"章节接口异常响应 ({chap_last or '无响应'})", steps=steps)

    # --- 章节图片 ---
    chapter_mirror, first_url, img_210, img_last = None, None, None, None
    for ep in [chapter_ep] + [m for m in mirrors if m != chapter_ep]:
        code, body, ms = http_req(
            f"{ep}/api/v3/comic/{path_word}/chapter2/{uuid_}?in_mainland=false",
            headers=headers, timeout=10)
        steps.append(f"章节图片接口 {ep} → HTTP {code} ({ms}ms)")
        d = _copy_ok_json(code, body)
        if d is not None:
            try:
                ch = d["results"]["chapter"]
                urls = [c["url"] for c in ch["contents"]]
                words = ch.get("words", [])
                first_url = urls[0]
                if len(words) == len(urls):
                    reordered = [None] * len(urls)
                    for i, w in enumerate(words):
                        reordered[w] = urls[i]
                    first_url = reordered[0]
                chapter_mirror = ep
                break
            except Exception:
                img_last = "章节结构异常"
                continue
        if _copy_is_210(code, body):
            img_210 = _copy_210_message(body)
        else:
            img_last = f"HTTP {code}"
    if not first_url:
        if img_210 is not None:
            return result('RISK_CONTROL', 'content', code=210,
                          detail=f"章节图片接口被 210 风控拦截: {img_210[:160]}", steps=steps)
        return result('ERROR', 'content',
                      detail=f"拿不到图片 URL ({img_last or '无响应'})", steps=steps)
    steps.append(f"图片域名 = {first_url.split('/')[2] if '://' in first_url else '?'}")

    code, body, ms = http_req(first_url, headers=copy_image_headers(), timeout=12)
    kind = img_magic(body)
    steps.append(f"下载图片 → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind}", steps=steps)
    return result('ERROR', 'content', code=code,
                  detail=f"API 可达但图片链路失败 ({kind or code}) —— 现行探针看不到的盲区", steps=steps)


KOMIIC_GQL = "https://komiic.com/api/query"


def komiic_gql(op, variables, query):
    payload = json.dumps({"operationName": op, "variables": variables, "query": query}).encode("utf-8")
    return http_req(KOMIIC_GQL,
                    headers={"User-Agent": UA_BROWSER, "Referer": "https://komiic.com/",
                             "Content-Type": "application/json"},
                    data=payload, method="POST", timeout=15)


def e2e_komiic():
    """Komiic：GraphQL 热门 → 章节(取最后一章省配额) → 图片 ticket → 下载图片字节。
    注意: GraphQL ID 必须是字符串; 每日图片配额 300/IP, 耗尽时 data=null + errors。"""
    steps = []
    code, body, ms = komiic_gql("hotComics",
        {"pagination": {"limit": 1, "offset": 0, "orderBy": "DATE_UPDATED", "status": "", "asc": True}},
        "query hotComics($pagination: Pagination!) {\n  hotComics(pagination: $pagination) {\n    id\n    title\n    __typename\n  }\n}")
    steps.append(f"热门漫画 GraphQL → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'BLOCKED', 'content', code=code, steps=steps)
    d = json_body(body)
    try:
        comic = d["data"]["hotComics"][0]
        comic_id, title = str(comic["id"]), comic["title"]
    except Exception:
        return result('ERROR', 'content', detail=f"GraphQL 结构异常: {str(d)[:150]}", steps=steps)
    steps.append(f"漫画: {title} (id={comic_id})")

    code, body, ms = komiic_gql("chapterByComicId", {"comicId": comic_id},
        "query chapterByComicId($comicId: ID!) {\n  chaptersByComicId(comicId: $comicId) {\n    id\n    serial\n    type\n    __typename\n  }\n}")
    steps.append(f"章节列表 → HTTP {code} ({ms}ms)")
    chapter_id = None
    if code == 200:
        d = json_body(body)
        try:
            chapters = [c for c in d["data"]["chaptersByComicId"] if c["type"] != "book"]
            if chapters:
                chapter_id = str(chapters[-1]["id"])
        except Exception:
            pass
    if not chapter_id:
        return result('ERROR', 'content', detail="拿不到章节", steps=steps)

    code, body, ms = komiic_gql("imageTicketsByChapterId", {"chapterId": chapter_id},
        "query imageTicketsByChapterId($chapterId: ID!) {\n  imageTicketsByChapterId(chapterId: $chapterId) {\n    url\n    ticket\n    kid\n    width\n    height\n  }\n}")
    steps.append(f"图片 ticket → HTTP {code} ({ms}ms)")
    first, n_pages = None, 0
    if code == 200:
        d = json_body(body) or {}
        tickets = (d.get("data") or {}).get("imageTicketsByChapterId")
        if tickets:
            first, n_pages = tickets[0], len(tickets)
        else:
            errs = d.get("errors") or []
            if any("quota" in (e.get("message") or "").lower() for e in errs):
                return result('RISK_CONTROL', 'content', code=200,
                              detail="每日图片配额耗尽 (QUOTA_EXCEEDED) —— API 全 200 但实际无图可看", steps=steps)
    if not first:
        return result('ERROR', 'content', detail="拿不到图片 ticket", steps=steps)
    steps.append(f"本章 {n_pages} 张图, 图片域 = {first['url'].split('/')[2] if '://' in first['url'] else '?'}")

    code, body, ms = http_req(first["url"],
                              headers={"User-Agent": UA_BROWSER, "Referer": "https://komiic.com/",
                                       "X-Image-Ticket": first.get("ticket", "")},
                              timeout=15)
    kind = img_magic(body)
    steps.append(f"下载图片 → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind}", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def e2e_mangadex():
    """MangaDex：列表 → 章节-feed → at-home 图片服务器 → 下载图片字节。
    feed 不限翻译语言（探针只关心有无真实页面），依次尝试前 3 本漫画防止单本无章节。"""
    steps = []
    ua = {"User-Agent": "VeneraX-e2e-health-check/1.0"}
    code, body, ms = http_req("https://api.mangadex.org/manga?limit=3&hasAvailableChapters=true",
                              headers=ua, timeout=12)
    steps.append(f"漫画列表 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'BLOCKED', 'content', code=code, steps=steps)
    try:
        manga_ids = [m["id"] for m in json_body(body)["data"][:3]]
    except Exception:
        return result('ERROR', 'content', detail="列表结构异常", steps=steps)

    chapter_id = None
    for manga_id in manga_ids:
        code, body, ms = http_req(
            f"https://api.mangadex.org/manga/{manga_id}/feed?limit=1&order[chapter]=desc",
            headers=ua, timeout=12)
        steps.append(f"章节列表 ({manga_id[:8]}…) → HTTP {code} ({ms}ms)")
        if code == 200:
            d = json_body(body)
            try:
                if d["data"]:
                    chapter_id = d["data"][0]["id"]
                    break
            except Exception:
                pass
    if not chapter_id:
        return result('ERROR', 'content', detail="前 3 本漫画均拿不到章节", steps=steps)

    code, body, ms = http_req(f"https://api.mangadex.org/at-home/server/{chapter_id}", headers=ua, timeout=12)
    steps.append(f"图片服务器分配 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('ERROR', 'content', code=code, steps=steps)
    try:
        d = json_body(body)
        img_url = f"{d['baseUrl']}/data/{d['chapter']['hash']}/{d['chapter']['data'][0]}"
    except Exception:
        return result('ERROR', 'content', detail="at-home 结构异常", steps=steps)

    code, body, ms = http_req(img_url, headers=ua, timeout=15)
    kind = img_magic(body)
    steps.append(f"下载图片 → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind}", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def e2e_nhentai():
    """nhentai：v2 搜索 → 画廊详情 → i3.nhentai.net 真实图片字节。
    CF 拦截(403/429)时诚实给出 BLOCKED —— 现行探针会把它亮绿灯。"""
    steps = []
    h = {"User-Agent": UA_BROWSER, "Accept": "application/json",
         "Referer": "https://nhentai.net/", "Accept-Language": "en-US,en;q=0.9"}
    code, body, ms = http_req("https://nhentai.net/api/v2/search?query=chinese&page=1&sort=date",
                              headers=h, timeout=12)
    steps.append(f"v2 搜索 → HTTP {code} ({ms}ms)")
    if code == 403 or code == 429:
        return result('BLOCKED', 'content', code=code,
                      detail=f"Cloudflare 拦截 (HTTP {code}) —— 现行探针对此亮绿灯", steps=steps)
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'ERROR', 'content', code=code, steps=steps)
    d = json_body(body)
    try:
        item = d["result"][0]
        gid = item["id"]
    except Exception:
        return result('ERROR', 'content', detail=f"搜索结构异常: {str(d)[:150]}", steps=steps)

    code, body, ms = http_req(f"https://nhentai.net/api/v2/galleries/{gid}", headers=h, timeout=12)
    steps.append(f"画廊详情 → HTTP {code} ({ms}ms)")
    img_url = None
    if code == 200:
        d = json_body(body)
        try:
            pages = d.get("pages") or d.get("images", {}).get("pages")
            if pages:
                img_url = "https://i3.nhentai.net/" + pages[0]["path"].lstrip("/")
        except Exception:
            pass
    if not img_url:
        return result('ERROR', 'content', detail="拿不到图片 path", steps=steps)

    code, body, ms = http_req(img_url, headers={"User-Agent": UA_BROWSER, "Referer": "https://nhentai.net/"},
                              timeout=15)
    kind = img_magic(body)
    steps.append(f"下载图片 → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind}", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def e2e_ehentai():
    """E-Hentai：首页(带 nw=1 穿过漫游页) → 任一画廊 → gdata API → ehgt.org 缩略图字节。"""
    steps = []
    h = {"User-Agent": UA_BROWSER, "Cookie": "nw=1", "Accept-Language": "en-US,en;q=0.9"}
    code, body, ms = http_req("https://e-hentai.org/", headers=h, timeout=15)
    steps.append(f"首页 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'BLOCKED', 'content', code=code, steps=steps)
    m = re.search(rb'href="https://e-hentai\.org/g/(\d+)/([0-9a-f]{10})/"', body)
    if not m:
        return result('ERROR', 'content', detail="首页无画廊链接（可能被 CF/漫游页拦截）", steps=steps)
    gid, token = m.group(1).decode(), m.group(2).decode()
    steps.append(f"取到画廊 gid={gid}")

    payload = json.dumps({"method": "gdata", "gidlist": [[int(gid), token]], "namespace": 1}).encode("utf-8")
    code, body, ms = http_req("https://api.e-hentai.org/api.php",
                              headers={"User-Agent": UA_BROWSER, "Content-Type": "application/json"},
                              data=payload, method="POST", timeout=15)
    steps.append(f"gdata API → HTTP {code} ({ms}ms)")
    thumb = None
    if code == 200:
        d = json_body(body)
        try:
            g = d["gmetadata"][0]
            thumb = g.get("thumb") or g.get("thumb_url")
        except Exception:
            pass
    if not thumb:
        return result('ERROR', 'content', detail="gdata 无 thumb_url", steps=steps)

    code, body, ms = http_req(thumb, headers={"User-Agent": UA_BROWSER, "Referer": "https://e-hentai.org/"},
                              timeout=15)
    kind = img_magic(body)
    steps.append(f"下载缩略图 → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind} (ehgt.org 图片域)", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def hitomi_load_gg():
    """运行时抓取 gg.js 并移植为 Python：m(g)=命中 case 表→0 否则 1; s(h)=int(h[-1]+h[-3:-1],16) 十进制; b=日期目录前缀。"""
    code, body, ms = http_req("https://ltn.gold-usergeneratedcontent.net/gg.js",
                              headers={"User-Agent": UA_BROWSER, "Referer": "https://hitomi.la/"}, timeout=12)
    if code != 200:
        return None
    text = body.decode("utf-8", "ignore")
    zero_cases = set(int(x) for x in re.findall(r"case (\d+):", text))
    mb = re.search(r"b:\s*'([^']+)'", text)
    if not mb:
        return None
    return {
        "m": lambda g: 0 if g in zero_cases else 1,
        "s": lambda h: str(int(h[-1] + h[-3:-1], 16)),
        "b": mb.group(1),
    }


def e2e_hitomi():
    """hitomi.la：index-all.nozomi（二进制画廊 id 列表, 首条为最新）→ ltn galleries/{gid}.js
    → 按 gg.js 算法拼图片 URL → 下载字节；失败时回退缩略图 URL（无需 gg.js）。"""
    steps = []
    gg = hitomi_load_gg()
    steps.append("gg.js 拉取/移植: " + ("成功 (b=%s)" % gg["b"][:24] if gg else "失败"))

    h = {"User-Agent": UA_BROWSER, "Referer": "https://hitomi.la/"}
    code, body, ms = http_req("https://ltn.gold-usergeneratedcontent.net/index-all.nozomi",
                              headers=h, timeout=20)
    steps.append(f"index-all.nozomi → HTTP {code}, {len(body)} 字节 ({ms}ms)")
    if code != 200 or len(body) < 4:
        return result('DOWN' if code == 'ERR' else 'ERROR', 'content', code=code, steps=steps)
    gid = struct.unpack('>I', body[:4])[0]

    code, body, ms = http_req(f"https://ltn.gold-usergeneratedcontent.net/galleries/{gid}.js",
                              headers=h, timeout=15)
    steps.append(f"galleries/{gid}.js → HTTP {code} ({ms}ms)")
    ghash = None
    if code == 200:
        text = body.decode("utf-8", "ignore")
        j = re.search(r"galleryinfo\s*=\s*(\{.*\})\s*;?\s*$", text, re.S)
        if j:
            try:
                info = json.loads(j.group(1))
                files = info.get("files") or []
                if files:
                    ghash = files[0].get("hash")
            except Exception:
                pass
    if not ghash:
        return result('ERROR', 'content', detail="拿不到图片 hash（ltn 域可能被拦截）", steps=steps)

    candidates = []
    if gg:
        g = int(ghash[-1] + ghash[-3:-1], 16)
        sub = "a" + str(1 + gg["m"](g))
        candidates.append(f"https://{sub}.gold-usergeneratedcontent.net/{gg['b']}{gg['s'](ghash)}/{ghash}.avif")
    candidates.append(f"https://atn.gold-usergeneratedcontent.net/avifsmalltn/{ghash[-1]}/{ghash[-3:-1]}/{ghash}.avif")

    for url in candidates:
        code, body, ms = http_req(url, headers=h, timeout=15)
        kind = img_magic(body)
        steps.append(f"下载 {url.split('/')[2]} → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
        if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
            return result('OK_CONTENT', 'content', latency=ms, code=200,
                          detail=f"端到端成功: {len(body)} 字节 {kind} (gg.js 算法拼图成功)", steps=steps)
    return result('ERROR', 'content', detail="图片 CDN 全部失败（数据域正常）", steps=steps)


def e2e_wnacg():
    """紳士漫畫：首页 → 相册 aid → 相册信息页封面图（t*.qy0.ru 域）→ 下载字节。
    实测: 正图域对非浏览器客户端一律 403, 封面域可取到真实图片字节。"""
    steps = []
    h = {"User-Agent": UA_BROWSER, "Referer": "https://www.wnacg.com/"}
    code, body, ms = http_req("https://www.wnacg.com/", headers=h, timeout=15)
    steps.append(f"首页 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'BLOCKED', 'content', code=code, steps=steps)
    m = re.search(rb'photos-index-aid-(\d+)\.html', body)
    if not m:
        return result('ERROR', 'content', detail="首页无相册链接", steps=steps)
    aid = m.group(1).decode()

    code, body, ms = http_req(f"https://www.wnacg.com/photos-index-page-1-aid-{aid}.html",
                              headers=h, timeout=15)
    steps.append(f"相册信息页 aid={aid} → HTTP {code} ({ms}ms)")
    img_url = None
    if code == 200:
        m2 = re.search(rb'src="(//[^"]+\.(?:jpg|jpeg|png|webp))"', body, re.I)
        if m2:
            img_url = "https://" + m2.group(1).decode().lstrip('/')
    if not img_url:
        return result('ERROR', 'content', detail="相册信息页无图片链接", steps=steps)

    code, body, ms = http_req(img_url, headers=h, timeout=15)
    kind = img_magic(body)
    steps.append(f"下载 {img_url.split('/')[2]} → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind} (图片域真实字节; 正图域对非浏览器 403)", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def decrypt_html_params(params):
    """Decrypt the AES-128-CBC params used by 51漫画/如漫画 using openssl.

    2026-11-27 起如漫画页面把 base64 经 JSON 编码输出(\\/ 与 \\u002b),
    须先反转义再解码; 对无转义的旧格式是 no-op, 双向兼容。
    """
    unescaped = re.sub(r"\\u([0-9a-fA-F]{4})",
                       lambda m: chr(int(m.group(1), 16)), params)
    unescaped = unescaped.replace("\\/", "/")
    raw = base64.b64decode(unescaped)
    if len(raw) <= 16 or len(raw[16:]) % 16:
        raise ValueError("invalid encrypted params")
    key = b"9S8$vJnU2ANeSRoF"
    proc = subprocess.run(
        ["openssl", "enc", "-d", "-aes-128-cbc", "-K", key.hex(), "-iv", raw[:16].hex()],
        input=raw[16:], capture_output=True, timeout=8, check=False,
    )
    if proc.returncode != 0:
        raise ValueError(proc.stderr.decode("utf-8", "ignore")[:160] or "openssl decrypt failed")
    return json.loads(proc.stdout.decode("utf-8"))


def e2e_html_aes_source(name, search_url, base_url, detail_pattern, chapter_pattern,
                       image_prefix="", search_headers=None):
    """Shared content probe for the two verified AES-backed HTML sources."""
    steps = []
    h = search_headers or {"User-Agent": UA_BROWSER, "Referer": base_url + "/"}
    code, body, ms = http_req(search_url, headers=h, timeout=15)
    steps.append(f"入口 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'BLOCKED', 'content', latency=ms, code=code, detail="入口请求失败", steps=steps)
    body_text = body.decode("utf-8", "ignore") if isinstance(body, (bytes, bytearray)) else body
    dm = re.search(detail_pattern, body_text, re.I)
    if not dm:
        return result('ERROR', 'content', code=code, detail="未解析到漫画详情链接", steps=steps)
    detail_url = dm.group(0) if dm.group(0).startswith("http") else base_url + dm.group(0)
    code, detail, ms = http_req(detail_url, headers=h, timeout=15)
    steps.append(f"详情 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('ERROR', 'content', code=code, detail="详情请求失败", steps=steps)
    detail_text = detail.decode("utf-8", "ignore") if isinstance(detail, (bytes, bytearray)) else detail
    chapter_urls = []
    for anchor in re.finditer(r'<a\b[^>]*href=[\"\']([^\"\']+)[\"\'][^>]*>(.*?)</a>', detail_text, re.I | re.S):
        cm = re.search(chapter_pattern, anchor.group(1), re.I)
        title = re.sub(r'<[^>]+>', '', anchor.group(2))
        if cm and not re.search(r'预告|公告|通知|宣传|请假|活动|人设|设定', title):
            link = cm.group(0)
            chapter_url = link if link.startswith('http') else base_url + link
            if chapter_url not in chapter_urls:
                chapter_urls.append(chapter_url)
    if not chapter_urls:
        return result('ERROR', 'content', code=code, detail="未解析到正文章节链接", steps=steps)
    last_code, last_kind, last_ms = None, None, -1
    last_error = "章节图片列表为空"
    for chapter_url in chapter_urls[:3]:
        code, chapter, ms = http_req(chapter_url, headers=h, timeout=15)
        last_code, last_ms = code, ms
        steps.append(f"章节页 → HTTP {code} ({ms}ms)")
        if code != 200:
            last_error = "章节请求失败"
            continue
        chapter_text = chapter.decode("utf-8", "ignore") if isinstance(chapter, (bytes, bytearray)) else chapter
        pm = re.search(r"params\s*=\s*'([^']+)'", chapter_text)
        try:
            if pm:
                images = decrypt_html_params(pm.group(1)).get('images') or []
            else:
                images = []
                for tag in re.findall(r'<img\b[^>]*>', chapter_text, re.I):
                    if not re.search(r'class=[\"\'][^\"\']*\blazy-read\b', tag, re.I):
                        continue
                    source = re.search(r'data-src=[\"\']([^\"\']+)[\"\']', tag, re.I)
                    if source:
                        images.append(source.group(1))
        except Exception as exc:
            last_error = f"章节解密失败: {exc}"
            continue
        if not images or (len(images) <= 2 and len(chapter_urls) > 1):
            last_error = "章节无正文图片或仅有短篇宣传样本"
            continue
        middle = len(images) // 2
        candidates = list(dict.fromkeys(images[middle:middle + 2] + images[:3]))
        for raw_image_url in candidates[:5]:
            image_url = raw_image_url
            if not re.match(r"^https?://", image_url):
                image_url = image_prefix + image_url
            code, image, ms = http_req(image_url, headers={"User-Agent": UA_BROWSER, "Referer": chapter_url}, timeout=15)
            kind = img_magic(image)
            last_code, last_kind, last_ms = code, kind, ms
            steps.append(f"下载图片 → HTTP {code}, {len(image)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
            if code == 200 and len(image) >= 3000 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
                return result('OK_CONTENT', 'content', latency=ms, code=200,
                              detail=f"端到端成功: {len(image)} 字节 {kind}", steps=steps)
        last_error = f"图片链路失败 ({last_kind or last_code})"
    return result('ERROR', 'content', latency=last_ms, code=last_code,
                  detail=last_error, steps=steps)


def e2e_manga51():
    return e2e_html_aes_source(
        '51漫画', 'https://m.51manga.com/search?key=%E7%99%BE%E5%90%88',
        'https://m.51manga.com', r'/mh/[A-Za-z0-9]+', r'/show/[A-Za-z0-9]+\.html',
        image_prefix='https://img1.baipiaoguai.org',
        search_headers={"User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"},
    )


def e2e_rumanhua_data():
    """如漫画新站 rumanhua2.com：Layer1 校验列表/详情/章节结构与解密载荷。

    章节图片由站点 all2.js 解密，图片字节的完整验收由 Layer2 VSA 真实源覆盖。
    """
    steps = []
    base = 'http://www.rumanhua2.com'
    h = {"User-Agent": UA_BROWSER, "Referer": base + "/"}
    code, body, ms = http_req(base + '/', headers=h, timeout=15)
    steps.append(f"首页 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'ERROR', 'data', code=code, steps=steps)
    html = body.decode('utf-8', 'ignore')
    if '如漫画' not in html:
        return result('ERROR', 'data', detail="首页结构异常", steps=steps)

    comics = re.findall(r'href="(/[A-Za-z0-9_-]{6,10}/)"', html)
    if not comics:
        return result('ERROR', 'data', detail="首页无漫画链接", steps=steps)
    comic = comics[0]

    code, body, ms = http_req(base + comic, headers=h, timeout=15)
    steps.append(f"详情 {comic} → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('ERROR', 'data', code=code, detail="详情请求失败", steps=steps)
    html = body.decode('utf-8', 'ignore')
    chapters = re.findall(r'href="(' + re.escape(comic) + r'[A-Za-z0-9_-]+\.html)"', html)
    if not chapters:
        chapters = re.findall(r'href="(/[A-Za-z0-9_-]{6,10}/[A-Za-z0-9_-]+\.html)"', html)
    if not chapters:
        return result('ERROR', 'data', detail="详情无章节链接", steps=steps)
    chapter = chapters[0]

    code, body, ms = http_req(base + chapter, headers=h, timeout=15)
    steps.append(f"章节 {chapter} → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('ERROR', 'data', code=code, detail="章节请求失败", steps=steps)
    html = body.decode('utf-8', 'ignore')
    if 'secretData' not in html or 'all2.js' not in html:
        return result('ERROR', 'data', detail="章节缺少解密载荷/脚本", steps=steps)

    return result('OK_DATA', 'data', latency=ms, code=200,
                  detail="列表/详情/章节结构与解密载荷正常 (图片字节由 VSA 覆盖)", steps=steps)


def e2e_zaimanhua():
    """再漫画：官方 JSON API (v4api.zaimanhua.com)。
    链路: 更新列表(前 3 本顺位回退) → 详情(data.data.chapters 分组结构) → 章节图片(page_url_hd/page_url) → 下载图片字节。"""
    steps = []
    h = {"User-Agent": "Mozilla/5.0 (Linux; Android) Mobile"}
    code, body, ms = http_req("https://v4api.zaimanhua.com/app/v1/comic/update/list/0/1",
                              headers=h, timeout=12)
    steps.append(f"更新列表 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'BLOCKED', 'content', code=code, steps=steps)
    cids = []
    try:
        for item in (json_body(body).get("data") or [])[:3]:
            cid = item.get("comic_id") or item.get("id")
            if cid and cid not in cids:
                cids.append(cid)
    except Exception:
        pass
    if not cids:
        return result('ERROR', 'content', detail="列表结构异常", steps=steps)

    last_code = None
    last_detail = "列表结构异常"
    for cid in cids:
        code, body, ms = http_req(f"https://v4api.zaimanhua.com/app/v1/comic/detail/{cid}?channel=android",
                                  headers=h, timeout=12)
        steps.append(f"详情 comic={cid} → HTTP {code} ({ms}ms)")
        ep = None
        if code == 200:
            d = json_body(body)
            try:
                groups = d["data"]["data"]["chapters"] or []
                if groups and groups[0].get("data"):
                    ep = groups[0]["data"][0]["chapter_id"]
            except Exception:
                pass
        if not ep:
            last_code = code
            last_detail = f"comic={cid} 详情无章节（结构异常或该作无章节）"
            continue

        code, body, ms = http_req(f"https://v4api.zaimanhua.com/app/v1/comic/chapter/{cid}/{ep}",
                                  headers=h, timeout=12)
        steps.append(f"章节图片接口 comic={cid} ep={ep} → HTTP {code} ({ms}ms)")
        image_urls = []
        if code == 200:
            d = json_body(body)
            try:
                dd = d["data"]["data"]
                # CDN 偶发只坏一张图；合并高清/普通列表并验证前五张，避免单点误报。
                for url in (dd.get("page_url_hd") or []) + (dd.get("page_url") or []):
                    if url and url not in image_urls:
                        image_urls.append(url)
            except Exception:
                pass
        if not image_urls:
            last_code = code
            last_detail = f"comic={cid} 章节无图片 URL"
            continue

        candidates = image_urls[:5]
        failures = []
        for index, img_url in enumerate(candidates, 1):
            code, body, ms = http_req(
                img_url,
                headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.zaimanhua.com/"},
                timeout=15,
            )
            kind = img_magic(body)
            steps.append(
                f"下载图片[{index}/{len(candidates)}] → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}"
            )
            if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
                return result('OK_CONTENT', 'content', latency=ms, code=200,
                              detail=f"端到端成功: 第 {index} 张图片 {len(body)} 字节 {kind}", steps=steps)
            failures.append(f"{code}/{kind or '非图片'}")
        last_code = code
        last_detail = f"comic={cid} 前 {len(candidates)} 张图片链路均失败 ({', '.join(failures)})"

    return result(
        'ERROR',
        'content',
        code=last_code,
        detail=last_detail,
        steps=steps,
    )


def e2e_baozi():
    """包子漫画：HTML 链。章节 URL 按序号拼接 /comic/chapter/{id}/0_{n}.html（与 baozi.js loadEp 一致）。
    图片 CDN (bzcdn.net) 证书链损坏，下载图片一步放宽证书校验（仅此一步，App 端同样不校验）。"""
    steps = []
    mirrors = ["https://www.baozimhcn.com", "https://www.bzmgcn.com",
               "https://www.webmota.com", "https://www.twmanga.com"]
    h = {"User-Agent": UA_BROWSER}
    base = mirrors[0]
    code, body, ms = http_req(base + "/", headers=h, timeout=15)
    steps.append(f"首页 {base.split('//')[1]} → HTTP {code} ({ms}ms)")
    if code != 200:
        for m in mirrors[1:]:
            code, body, ms = http_req(m + "/", headers=h, timeout=15)
            steps.append(f"镜像 {m.split('//')[1]} → HTTP {code} ({ms}ms)")
            if code == 200:
                base = m
                break
        else:
            return result('DOWN' if code == 'ERR' else 'BLOCKED', 'content', code=code, steps=steps)

    m = re.search(rb'href="/comic/([a-zA-Z0-9_-]+)"', body)
    if not m:
        return result('ERROR', 'content', detail="首页无漫画链接", steps=steps)
    cid = m.group(1).decode()

    code, body, ms = http_req(f"{base}/comic/{cid}", headers={**h, "Referer": base + "/"}, timeout=15)
    steps.append(f"详情 {cid[:20]}… → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('ERROR', 'content', code=code, steps=steps)

    img_url = None
    for ep in ("0_1", "0_2", "1_1"):
        code, body, ms = http_req(f"{base}/comic/chapter/{cid}/{ep}.html",
                                  headers={**h, "Referer": base + "/"}, timeout=15)
        steps.append(f"章节页 {ep} → HTTP {code} ({ms}ms)")
        if code == 200:
            m2 = re.search(rb'data-src="(https?://[^"]+/[a-z]comic/[^"]+)"', body)
            if m2:
                img_url = m2.group(1).decode()
                break
    if not img_url:
        return result('ERROR', 'content', detail="章节页无图片链接", steps=steps)

    code, body, ms = http_req(img_url, headers={**h, "Referer": base + "/"}, timeout=15, insecure=True)
    kind = img_magic(body)
    steps.append(f"下载图片 → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind}", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def e2e_manhuaren():
    """漫画人 (dm5 系): 章节页内嵌 Dean Edwards packer 混淆的图片数组, 解包后取图。
    链路: 搜索 → 详情(/m{章节ID}/) → 章节页 → 解包 → 下载(Referer=章节页, key 随会话刷新)。"""
    steps = []
    base = "https://www.manhuaren.com"
    h = {"User-Agent": UA_BROWSER, "Referer": base + "/"}
    code, body, ms = http_req(f"{base}/search?title=%E6%B5%B7%E8%B4%BC%E7%8E%8B&language=1&page=1",
                              headers=h, timeout=15)
    steps.append(f"搜索 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'BLOCKED', 'content', code=code, steps=steps)
    m = re.search(rb'href="(/manhua-[a-zA-Z0-9-]+/)"', body)
    if not m:
        return result('ERROR', 'content', detail="搜索页无漫画链接", steps=steps)
    slug = m.group(1).decode()

    code, body, ms = http_req(f"{base}{slug}", headers=h, timeout=15)
    steps.append(f"详情 {slug[:26]} → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('ERROR', 'content', code=code, steps=steps)
    chs = re.findall(rb'href="(/m\d+/)"', body)
    if not chs:
        return result('ERROR', 'content', detail="详情页无章节链接", steps=steps)
    ch_url = base + chs[0].decode()

    code, body, ms = http_req(ch_url, headers=h, timeout=15)
    steps.append(f"章节页 → HTTP {code} ({ms}ms)")
    ps = re.search(rb'eval\(function\(p,a,c,k,e,d\)(.*?)</script>', body, re.S)
    if not ps:
        return result('RISK_CONTROL', 'content', detail="章节页无 packer 脚本（可能为付费/下架章节）", steps=steps)
    s = ps.group(1).decode('utf-8', 'ignore')
    try:
        p_start = s.index("}('") + 3
        bm = re.search(r"',(\d+),(\d+),'", s[p_start:])
        boundary = p_start + bm.start()
        raw_p = s[p_start:boundary]
        k_start = boundary + len(bm.group(0))
        raw_k = s[k_start:s.index("'.split", k_start)]
        decrypted = unpack_packer_words(raw_p, int(bm.group(1)), int(bm.group(2)), raw_k.split('|'))
        arr = re.search(r'\[(.*?)\]', decrypted, re.S)
        imgs = [re.sub(r"^\\?['\"]|\\?['\"]$", '', x.strip()) for x in arr.group(1).split(',')]
        imgs = [u for u in imgs if u.startswith('http')]
    except Exception as e:
        return result('ERROR', 'content', detail=f"packer 解包失败: {e}", steps=steps)
    if not imgs:
        return result('ERROR', 'content', detail="解包后无图片 URL", steps=steps)
    steps.append(f"解包出 {len(imgs)} 张图")

    code, body, ms = http_req(imgs[0], headers={"User-Agent": UA_BROWSER, "Referer": ch_url}, timeout=15)
    kind = img_magic(body)
    steps.append(f"下载图片 → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind} (packer 解包)", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def e2e_shonen_jump_plus():
    """少年Jump+: 匿名设备 token → GraphQL(搜索→章节列表→免费话 viewer) → 图片(带 X-Giga-Page-Image-Auth)。"""
    steps = []
    h = {"Origin": "https://shonenjumpplus.com", "Referer": "https://shonenjumpplus.com/",
         "X-Giga-Device-Id": uuid.uuid4().hex, "User-Agent": UA_BROWSER}
    code, body, ms = http_req('https://shonenjumpplus.com/api/v1/user_account/access_token',
                              headers=h, data=b'', method='POST', timeout=12)
    steps.append(f"匿名 token → HTTP {code} ({ms}ms)")
    tok = json_body(body).get('access_token') if code == 200 else None
    if not tok:
        return result('DOWN' if code == 'ERR' else 'ERROR', 'content', code=code, steps=steps)
    gh = {**h, "Authorization": f"Bearer {tok}", "Content-Type": "application/json"}

    def gql(op, variables, query):
        return http_req('https://shonenjumpplus.com/api/v1/graphql', headers=gh,
                        data=json.dumps({"operationName": op, "variables": variables,
                                         "query": query}).encode(), method='POST', timeout=15)

    code, body, ms = gql("SearchResult", {"keyword": "SPY×FAMILY"},
        "query SearchResult($after: String, $keyword: String!) { search(after: $after, first: 50, "
        "keyword: $keyword, types: [SERIES,MAGAZINE_LABEL]) { edges { node { __typename ... on Series { id databaseId title } } } } }")
    steps.append(f"GraphQL 搜索 → HTTP {code} ({ms}ms)")
    series = None
    if code == 200:
        try:
            for e in json_body(body)["data"]["search"]["edges"]:
                if e["node"]["__typename"] == "Series":
                    series = e["node"]
                    break
        except Exception:
            pass
    if not series:
        return result('ERROR', 'content', detail="搜索无系列结果", steps=steps)

    code, body, ms = gql("SeriesDetailEpisodeList",
        {"id": str(series["databaseId"]), "episodeOffset": 0, "episodeFirst": 5, "episodeSort": "NUMBER_ASC"},
        "query SeriesDetailEpisodeList($id: String!, $episodeOffset: Int, $episodeFirst: Int, "
        "$episodeSort: ReadableProductSorting) { series(databaseId: $id) { episodes: readableProducts"
        "(types: [EPISODE], first: $episodeFirst, offset: $episodeOffset, sort: $episodeSort) "
        "{ edges { node { databaseId title } } } } }")
    steps.append(f"章节列表 ({series['title'][:12]}) → HTTP {code} ({ms}ms)")
    eps = []
    if code == 200:
        try:
            eps = [e["node"] for e in json_body(body)["data"]["series"]["episodes"]["edges"]]
        except Exception:
            pass
    if not eps:
        return result('ERROR', 'content', detail="拿不到章节列表", steps=steps)

    ep_data = None
    for ep in eps[:3]:
        code, body, ms = gql("EpisodeViewerConditionallyCacheable", {"episodeID": str(ep["databaseId"])},
            "query EpisodeViewerConditionallyCacheable($episodeID: String!) { episode(databaseId: $episodeID) "
            "{ id pageImages { edges { node { src } } } pageImageToken purchaseInfo { isFree hasPurchased hasRented } } }")
        steps.append(f"viewer 第{ep['databaseId'][-4:]}话 → HTTP {code} ({ms}ms)")
        d = json_body(body) if code == 200 else None
        d = (d or {}).get("data", {}).get("episode") or {}
        if d.get("purchaseInfo", {}).get("isFree") and d.get("pageImages", {}).get("edges"):
            ep_data = d
            break
    if not ep_data:
        return result('LOGIN_REQUIRED', 'content', detail="前几话均非免费（需点数购买/租借）", steps=steps)

    img_src = ep_data["pageImages"]["edges"][0]["node"]["src"]
    token = ep_data.get("pageImageToken") or ""
    code, body, ms = http_req(img_src, headers={**h, "X-Giga-Page-Image-Auth": token}, timeout=15)
    kind = img_magic(body)
    steps.append(f"下载图片 → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind} (免费话真实图片)", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def e2e_comic_walker():
    """カドコミ: 匿名设备注册 → 首页免费专区取漫画 → 章节 → viewer manuscripts → XOR(drm_hash) 还原图片。
    搜索接口已废弃(恒空), 漫画发现走 v2/screens/home 的免费专区, 清空时兜底新着/推荐专区。"""
    steps = []

    def req(url, **kw):
        # 该域名偶发在传输层直接掐断连接, 与业务响应区分: 仅对 ERR 重试一次, HTTP 状态码视为权威判定
        for _ in range(2):
            c, b, m = http_req(url, **kw)
            if c != 'ERR':
                return c, b, m
        return c, b, m

    # 服务端校验最低 App 版本，1.6.x 会被 400/upgrade_required 拒绝
    H = {"X-API-Environment-Key": "ytBrdQ2ZYdRQguqEusVLxQVUgakNnVht",
         "User-Agent": "BookWalkerApp/1.7.0 (Android 13)", "Content-Type": "application/json"}
    code, body, ms = req('https://mobileapp.comic-walker.com/v1/users',
                         headers=H, data=b'', method='POST', timeout=12)
    steps.append(f"匿名设备注册 → HTTP {code} ({ms}ms)")
    tok = json_body(body).get('resources', {}).get('access_token') if code == 200 else None
    if not tok:
        j = json_body(body)
        tag = (j.get('code') or (j.get('message') or '')[:40]) if isinstance(j, dict) else ''
        why = '网络异常' if code == 'ERR' else f"HTTP {code}" + (f" ({tag})" if tag else '')
        return result('DOWN' if code == 'ERR' else 'ERROR', 'content', code=code,
                      detail=f"设备注册失败: {why}", steps=steps)
    H["Authorization"] = f"Bearer {tok}"

    code, body, ms = req('https://mobileapp.comic-walker.com/v2/screens/home', headers=H, timeout=15)
    steps.append(f"首页 → HTTP {code} ({ms}ms)")
    comic = None
    if code == 200:
        res = json_body(body).get('resources') or {}
        # 免费专区常在部分时段整体清空，清空时兜底新着/推荐专区（第1话通常可免费试读）
        for section in ('new_first_time_free_comics', 'attention_comics', 'pickup_comics',
                        'new_arrival_comics', 'recommendation_comics'):
            items = res.get(section) or []
            if items and items[0].get('id'):
                comic = items[0]
                break
    if not comic:
        return result('ERROR', 'content', detail="首页无可用漫画", steps=steps)
    cid = comic['id']

    code, body, ms = req(f"https://mobileapp.comic-walker.com/v1/comics/{cid}/episodes?offset=0&limit=5&sort=asc",
                         headers=H, timeout=12)
    eps = json_body(body).get('resources') or [] if code == 200 else []
    if not eps:
        return result('ERROR', 'content', detail=f"拿不到章节 ({comic.get('title', '')[:14]})", steps=steps)
    mss = None
    for cand in eps[:3]:
        code, body, ms = req(
            f"https://mobileapp.comic-walker.com/v1/screens/comics/{cid}/episodes/{cand['id']}/viewer",
            headers=H, timeout=15)
        mss = (json_body(body).get('resources') or {}).get('manuscripts') or [] if code == 200 else []
        steps.append(f"viewer({cand.get('title', '')[:12]}) → {len(mss)} 页 ({ms}ms)")
        if mss:
            break
    if not mss:
        return result('RISK_CONTROL', 'content', code=code,
                      detail="前3话 viewer 均无可用页面（非免费章节或需租借点数）", steps=steps)
    m = mss[0]
    dh = m.get('drm_hash') or ''
    if not dh.startswith('01') or len(dh) < 18:
        return result('ERROR', 'content', detail=f"不支持的 drm_hash 版本: {dh[:8]}", steps=steps)
    key = [int(dh[2 + i * 2:4 + i * 2], 16) for i in range(8)]

    code, body, ms = req(m['drm_image_url'], headers=H, timeout=15)
    kind = img_magic(bytes(b ^ key[i % 8] for i, b in enumerate(body)))
    steps.append(f"下载+XOR 还原 → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
    if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
        return result('OK_CONTENT', 'content', latency=ms, code=200,
                      detail=f"端到端成功: {len(body)} 字节 {kind} (XOR 解密)", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def e2e_ccc():
    """验证 CCC 新版公开作品详情、免费章节和一张正文图；不登录、不付费。"""
    base = "https://www.creative-comic.tw/api/v1/comics/546"
    steps = []

    def checked(url, stage, post=False, image=False):
        headers = {"Accept": "image/*" if image else "application/json"}
        if post:
            headers["Content-Type"] = "application/json"
        code, raw, ms = http_req(url, headers=headers, data=b"{}" if post else None,
                                 method="POST" if post else "GET", timeout=12)
        steps.append(f"{stage} → HTTP {code} ({ms}ms)")
        return code, raw, ms

    def failed(code, detail):
        if in_ccc_maintenance():
            return result("MAINTENANCE", "content", code=code,
                          detail=f"官方停机维护/全面改版：{CCC_MAINTENANCE_WINDOW}", steps=steps)
        verdict = "DOWN" if code == "ERR" else "BLOCKED" if code in (403, 429) else "ERROR"
        return result(verdict, "content", code=code, detail=detail, steps=steps)

    code, raw, _ = checked(base, "作品詳情")
    if code != 200:
        return failed(code, "CCC 公开作品详情无法打开")
    data = json_body(raw)
    if not isinstance(data, dict) or not isinstance(data.get("chapters"), list):
        return failed(code, "CCC 详情无有效章节列表")
    chapter = next((x for x in reversed(data["chapters"]) if isinstance(x, dict) and
                    (x.get("access") or {}).get("kind") == "free" and not x.get("isAdult") and
                    not x.get("ageLimit") and str(x.get("legacyId", x.get("id"))).isdigit()), None)
    if chapter is None:
        return failed(code, "CCC 样本没有公开免费章节")
    chapter_id = chapter.get("legacyId", chapter.get("id"))
    code, raw, _ = checked(f"{base}/chapters/{chapter_id}/reader/session", "免費章節", post=True)
    if code not in (200, 201):
        return failed(code, "CCC 无法启动免费阅读")
    session = json_body(raw)
    images = (session.get("batch") or {}).get("images") if isinstance(session, dict) else None
    if not isinstance(images, list) or not images or not isinstance(images[0], dict):
        return failed(code, "CCC 免费章节无图片批次")
    url = images[0].get("url")
    if not isinstance(url, str) or not url.startswith(
        "https://storage.googleapis.com/creative-comic-collection-reader-private/"
    ):
        return failed(code, "CCC 返回了非预期的图片地址")
    code, raw, ms = checked(url, "正文首圖", image=True)
    kind = img_magic(raw)
    if code == 200 and kind in ("JPEG", "PNG", "WEBP", "GIF", "AVIF"):
        return result("OK_CONTENT", "content", latency=ms, code=200,
                      detail=f"CCC 免费章节首图：{kind}，{len(raw)} 字节", steps=steps)
    return failed(code, "CCC 免费章节首图无法下载或不是图片")


def e2e_manhuagui():
    """漫画柜: 章节数据被 Dean Edwards packer + LZString(base64) 双重混淆, 纯 Python 解包。
    链路: 首页→详情→章节页→解包(files/path/sl)→us.hamreus.com 图片下载。
    站点对部分网络 403, 以实际响应诚实判定。"""
    steps = []
    base = "https://www.manhuagui.com"
    h = dict(hhc.PROBES['ManHuaGui']['headers'])
    code, body, ms = http_req(base + '/', headers=h, timeout=15)
    steps.append(f"首页 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('DOWN' if code == 'ERR' else 'BLOCKED', 'content', code=code, steps=steps)
    m = re.search(rb'href="/comic/(\d+)/', body)
    if not m:
        return result('ERROR', 'content', detail="首页无漫画链接", steps=steps)
    cid = m.group(1).decode()

    code, body, ms = http_req(f"{base}/comic/{cid}/", headers=h, timeout=15)
    steps.append(f"详情 comic={cid} → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('ERROR', 'content', code=code, steps=steps)
    m = re.search(rb'href="/comic/\d+/(\d+)\.html', body)
    if not m:
        return result('ERROR', 'content', detail="详情页无章节链接", steps=steps)
    epid = m.group(1).decode()

    code, body, ms = http_req(f"{base}/comic/{cid}/{epid}.html",
                              headers={**h, 'Referer': f'{base}/comic/{cid}/'}, timeout=15)
    steps.append(f"章节页 → HTTP {code} ({ms}ms)")
    if code != 200:
        return result('ERROR', 'content', code=code, steps=steps)
    script = body.decode('utf-8', 'ignore')
    mm = re.search(r"\}\('(.+?)',\s*(\d+),\s*(\d+),\s*'(.+?)'\[\s*'\\x73\\x70\\x6c\\x69\\x63'\]\('\\x7c'\),0,\{\}\)",
                   script, re.S) or re.search(r"\}\('(.+?)',\s*(\d+),\s*(\d+),\s*'(.+?)'\.split\('\|'\),0,\{\}\)",
                                              script, re.S)
    if not mm:
        return result('ERROR', 'content', detail="找不到章节数据 packer 脚本", steps=steps)
    try:
        karr = lzstring_decompress_b64(mm.group(4)).split('|')
        decoded = unpack_packer_tokens(mm.group(1), int(mm.group(2)), int(mm.group(3)), karr)
        obj_start = decoded.index('{')
        depth, end = 0, -1
        for i, ch in enumerate(decoded[obj_start:], obj_start):
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    end = i
                    break
        obj = json.loads(decoded[obj_start:end + 1])
        files, path, sl = obj.get('files') or [], obj.get('path') or '', obj.get('sl') or {}
    except Exception as e:
        return result('ERROR', 'content', detail=f"章节数据解包失败: {e}", steps=steps)
    if not files:
        return result('ERROR', 'content', detail="解包后无图片文件列表", steps=steps)
    qs = f"?e={sl['e']}&m={sl['m']}" if sl.get('e') is not None else ""
    steps.append(f"解包出 {len(files)} 张图")

    image_headers = {**h, 'Referer': base + '/',
                     'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8'}
    code, body, ms, kind = 'ERR', b'', -1, None
    for domain in ('us.hamreus.com', 'i.hamreus.com'):
        code, body, ms = http_req(f"https://{domain}{path}{files[0]}{qs}", headers=image_headers, timeout=15)
        kind = img_magic(body)
        steps.append(f"下载 {domain} → HTTP {code}, {len(body)} 字节 ({ms}ms), 识别 {kind or '非图片'}")
        if code == 200 and kind in ("JPEG", "PNG", "WebP", "GIF", "AVIF"):
            return result('OK_CONTENT', 'content', latency=ms, code=200,
                          detail=f"端到端成功: {len(body)} 字节 {kind} (LZString 解包)", steps=steps)
    if code == 'ERR':
        return result('ERROR', 'content',
                      detail=f"章节数据解包成功({len(files)} 张图), 但图片 CDN 从当前网络不可达", steps=steps)
    return result('ERROR', 'content', code=code, detail=f"图片链路失败 ({kind or code})", steps=steps)


def e2e_picacg():
    """哔咔：HMAC 签名访问 init 接口（匿名）。能到数据级；取图需账号 → LOGIN_REQUIRED。"""
    steps = []
    code, body, ms = http_req("https://picaapi.picacomic.com/init",
                              headers=hhc.get_pica_headers(), timeout=12)
    steps.append(f"init (HMAC 签名) → HTTP {code} ({ms}ms)")
    if code == 200:
        d = json_body(body)
        if d and d.get("status") == "ok":
            return result('OK_DATA', 'data', latency=ms, code=200,
                          detail="签名接口正常; 图片需登录账号, 未验证到图（无 403 假绿）", steps=steps)
        return result('OK_DATA', 'data', latency=ms, code=200, detail="接口可达但响应异常", steps=steps)
    if code == 401:
        return result('LOGIN_REQUIRED', 'data', code=401, detail="需登录账号", steps=steps)
    if code in (403, 429):
        return result('BLOCKED', 'data', code=code, detail=f"HTTP {code}", steps=steps)
    return result('DOWN' if code == 'ERR' else 'ERROR', 'data', code=code, steps=steps)

# ---------------------------------------------------------------- 连通级兜底探针（复用 hybrid PROBES 配置）

# 禁漫的 cdn* 域名是纯 API 网关: 首页路径一律 403 (设计如此, 并非封锁)。
# 探针目标换成 jm.js 真实使用的 /setting API 路径 (海外列与大陆 Globalping 列共用)。
JM_DOMAINS = ['www.cdnhjk.net', 'www.cdngwc.cc', 'www.cdngwc.net', 'www.cdngwc.club', 'www.cdnutc.me']
hhc.PROBES['jm']['url'] = f"https://{JM_DOMAINS[3]}/setting?app_img_shunt=0&express="

# 爱看漫: 旧配置探测域名 ikamn.com 已是停放空壳域名 (Hostinger 停车页, 200 假绿),
# 换 ikmmh.js 里的真实域名 www.ikmmh.com + 其移动端 UA 探测。
hhc.PROBES['ikmmh']['url'] = 'https://www.ikmmh.com/'
hhc.PROBES['ikmmh']['headers'] = {
    'User-Agent': ('Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) '
                   'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1 Edg/140.0.0.0'),
}


def jm_app_headers():
    return {
        "User-Agent": ("Mozilla/5.0 (Linux; Android 10; K; wv) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Version/4.0 Chrome/130.0.0.0 Mobile Safari/537.36"),
        "Accept": "*/*", "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        "Origin": "https://localhost", "Referer": "https://localhost/",
        "X-Requested-With": "com.example.app",
    }


def e2e_jm():
    """禁漫天堂：按 jm.js 真实用法调 /setting API + App 专属头, 5 个官方域名故障转移。
    内容接口响应 AES 加密, 无法做内容级, 故为数据级。"""
    steps = []
    h = jm_app_headers()
    last_code = None
    for domain in JM_DOMAINS:
        code, body, ms = http_req(f"https://{domain}/setting?app_img_shunt=0&express=",
                                  headers=h, timeout=10)
        steps.append(f"{domain}/setting → HTTP {code} ({ms}ms)")
        last_code = code
        if code == 200:
            d = json_body(body)
            if d and d.get('code') == 200:
                return result('OK_DATA', 'data', latency=ms, code=200,
                              detail=f"网关 API 正常 ({domain}); 内容接口 AES 加密, 未做内容级探测", steps=steps)
    if last_code in (403, 429):
        return result('BLOCKED', 'data', code=last_code, detail="全部官方域名被拦截", steps=steps)
    if last_code == 'ERR':
        return result('DOWN', 'data', code=last_code, detail="全部官方域名无法连接", steps=steps)
    return result('ERROR', 'data', code=last_code, detail=f"全部域名响应异常 (最后 HTTP {last_code})", steps=steps)


def conn_probe(key):
    p = hhc.PROBES[key]
    headers = p.get('headers')
    if headers is None and key == 'picacg':
        headers = hhc.get_pica_headers()
    if headers is None:
        headers = {'User-Agent': UA_BROWSER}
    code, body, ms, attempts = conn_request(p['url'], headers=headers, data=p.get('data'),
                                            method=p.get('method', 'GET'), timeout=10)
    steps = [f"{p['url']} → HTTP {code} ({ms}ms)"]
    if len(attempts) > 1:
        steps.append("重试记录: " + " → ".join(f"HTTP {c} ({m}ms)" for c, m in attempts))
    # 告警表只渲染 detail 字段，任何非 OK 分支都必须自带可读说明，否则 Issue 里是一片空白。
    snippet = body_snippet(body)
    if snippet:
        steps.append(f"响应体片段: {snippet}")
    tail = f"（{snippet}）" if snippet else ''
    if code in (200, 201, 206):
        return result('OK_CONN', 'conn', latency=ms, code=code,
                      detail=f"连通正常; 未接入内容级探测（仅状态码）", steps=steps)
    if code == 401:
        return result('LOGIN_REQUIRED', 'conn', code=code,
                      detail=f"HTTP {code} —— 入口需登录账号", steps=steps)
    if code in (403, 429):
        if key == 'ikmmh':
            # 爱看漫真实域名仅大陆网络可达, 海外/代理网络永久 403, 属已知网络限制而非站点故障。
            detail = (f"HTTP {code} —— 站点拦截海外/机房网络；"
                      "www.ikmmh.com 仅大陆网络可达, 出海或代理环境无法使用")
        elif key == 'ykmh':
            detail = (f"HTTP {code} —— Cloudflare 拦截当前探测出口；"
                      "连通级探针无法判断正文是否可读")
        else:
            detail = f"HTTP {code} —— 站点或出口被拦截" + tail
        return result('BLOCKED', 'conn', code=code, detail=detail, steps=steps)
    if code == 210:
        return result('RISK_CONTROL', 'conn', code=code,
                      detail=f"HTTP {code} —— 站点限频/风控拦截" + tail, steps=steps)
    if code == 'ERR':
        if is_tls_interrupt(body):
            # 握手被掐断是网络层现象, 需独立网络复核才能断定站点是否真的活着;
            # 复核无证据时按原判定 DOWN 走告警, 不让复核本身成为漏报通道。
            cross = globalping_https_check(p['url'])
            steps.extend(f"独立网络复核: {line}" for line in cross['evidence'])
            if cross['ok']:
                # 本地握手失败, 耗时无参考价值; 延迟留空由表格显示为 -1, 状态码取自独立复核。
                res = result('OK_CONN', 'conn', code=cross['code'],
                             detail=(f"当前出口 HTTPS 握手被掐断（{snippet or '连接超时'}），"
                                     "独立网络 HTTPS 复核可达 —— 站点在线，属机房/云出口网络限制，非站点故障"),
                             steps=steps)
                res['env_limited'] = True
                return res
            if cross['error']:
                steps.append(f"独立网络复核未取到结果: {cross['error']}")
            attempts_note = f"（共 {len(attempts)} 次尝试）" if len(attempts) > 1 else ''
            return result('DOWN', 'conn', code=code,
                          detail=f"无法连接{attempts_note}: {snippet or '连接超时或被拒绝'}",
                          steps=steps)
        return result('DOWN', 'conn', code=code,
                      detail=f"无法连接: {snippet or '连接超时或被拒绝'}", steps=steps)
    if isinstance(code, int) and 500 <= code < 600:
        # 5xx 多为站点自身或 CDN/WAF 回源失败（如百合会 yamibo 的 BAIDU_WAF 521），非探针问题。
        return result('ERROR', 'conn', code=code,
                      detail=f"HTTP {code} —— 站点/网关自身故障" + tail, steps=steps)
    return result('ERROR', 'conn', code=code,
                  detail=f"HTTP {code} —— 非预期状态码" + tail, steps=steps)


CONTENT_PROBES = {
    'copy_manga': lambda: e2e_copy_manga(OUT_DIR),
    'Komiic': e2e_komiic,
    'manga_dex': e2e_mangadex,
    'nhentai': e2e_nhentai,
    'ehentai': e2e_ehentai,
    'hitomi': e2e_hitomi,
    'wnacg': e2e_wnacg,
    'zaimanhua': e2e_zaimanhua,
    'baozi': e2e_baozi,
    'manhuaren': e2e_manhuaren,
    'shonen_jump_plus': e2e_shonen_jump_plus,
    'comic_walker': e2e_comic_walker,
    'ManHuaGui': e2e_manhuagui,
    'manga51': e2e_manga51,
    'ccc': e2e_ccc,
}
DATA_PROBES = {'picacg': e2e_picacg, 'jm': e2e_jm, 'rumanhua': e2e_rumanhua_data}


def run_overseas():
    print("\n🌍 [海外列] 按源分级探测（内容／数据／连通）...")
    results = {}
    for key, p in hhc.PROBES.items():
        name = p['name']
        try:
            if key in CONTENT_PROBES:
                res = CONTENT_PROBES[key]()
            elif key in DATA_PROBES:
                res = DATA_PROBES[key]()
            else:
                res = conn_probe(key)
        except Exception as e:
            tier = 'content' if key in CONTENT_PROBES else 'data' if key in DATA_PROBES else 'conn'
            res = result('ERROR', tier, detail=f"探针自身异常: {e}")
        results[key] = res
        print(f"  [{key:16}] {res['verdict']:14} ({res['latency_ms']}ms) {res['detail'][:70]}")
        time.sleep(0.3)
    return results

# ---------------------------------------------------------------- 大陆列（复用 hybrid 双引擎）

def run_mainland():
    ssh_key = os.environ.get('PROBE_SSH_KEY')
    ssh_host = os.environ.get('PROBE_HOST')
    ssh_user = os.environ.get('PROBE_USER', 'probe-runner')
    data, engine = None, None
    if ssh_key and ssh_host:
        data, engine = hhc.probe_mainland_primary_ssh(ssh_host, ssh_key, ssh_user)
    if not data:
        data, engine = hhc.probe_mainland_fallback_globalping()
    return data, engine

# ---------------------------------------------------------------- 输出产物

TIER_LABEL = {'content': '`内容级` (真实下载图片字节)', 'data': '`数据级` (业务接口校验)',
              'conn': '`连通级` (仅状态码)', 'none': '—'}


def build_readme_section(overseas, mainland, engine_name):
    dual_time = get_dual_time_str(False)
    start_marker = "## 🧭 各漫画源最佳线路与网络推荐指南 (Recommended Lines)"
    end_marker = "## 🛠️ 修复与更新日志 (Changelog)"
    problem_report = build_problem_report(overseas)

    md = f"""{start_marker}

> 🕒 **实测数据更新时间**：{dual_time}  
> 🌐 **双网络实测节点**：**中国大陆直连**（{engine_name}） vs **海外代理网络**（GitHub Actions Runner）  
> 🔬 **探测深度**：`内容级` = 真实走完 搜索→详情→章节→下载图片字节 并校验图片格式；`数据级` = 业务接口返回可解析数据；`连通级` = 仅状态码  
> 🚦 **判定口径**：🟢 端到端正常/数据正常/可连通 ｜ 🟠 风控·限频·配额耗尽 ｜ 🟡 需登录 ｜ 🔴 被拦截 (403/429/210，**不再亮绿灯**) ｜ ❌ 无法直连
> **覆盖说明**：按表内深度解释结果；新增源目前为连通级，不能据此判断正文是否可读；大陆节点缺项显示“未测”。

{problem_report}| 漫画源 | 线路 / 分流选项 | 探测深度 | 大陆骨干直连实测 | 海外代理实测 (分级判定) | 实测说明 |
| :--- | :--- | :---: | :---: | :---: | :--- |
"""
    for key, p in hhc.PROBES.items():
        ov = overseas.get(key) or result('NOT_IMPLEMENTED', 'none')
        cn = mainland.get(key) if mainland else None
        cn_badge = mainland_badge(cn['latency'], cn['code']) if cn else '未测（节点未覆盖或引擎不可用）'
        lat = f" (~{ov['latency_ms']}ms)" if ov['latency_ms'] and ov['latency_ms'] > 0 else ""
        badge = f"{VERDICT_BADGE[ov['verdict']]}{lat}"
        note = ov['detail'] or '—'
        if ov['tier'] == 'conn' and p.get('advice'):
            note += '; ' + p['advice']
        md += (f"| **{p['name']}** | {p['line_opts']} | {TIER_LABEL[ov['tier']]} | "
               f"{cn_badge} | {badge} | {note} |\n")
    md += f"\n---\n\n{end_marker}\n"
    return md


def load_probe_state():
    path = os.path.join(OUT_DIR, 'probe_state.json')
    try:
        with open(path, encoding='utf-8') as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_probe_state(state):
    path = os.path.join(OUT_DIR, 'probe_state.json')
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def update_alert_state(overseas, mainland, engine_failed, conn_core_bad):
    """推进告警状态机，返回本轮告警决策。

    should_alert  本轮有源首次达到告警阈值（连续 2 次异常）
    triggered     本轮新触发告警的 key（标题/正文只写这些，避免把偶发抖动的源并列成同案）
    recovered     本轮由告警态恢复正常、可以销单的 key
    outstanding   仍处于告警态的 key（workflow 据此判断能否关闭未结的告警 Issue）
    """
    state = load_probe_state()
    alertable = set()
    if engine_failed:
        alertable.add('__mainland_engine__')
    for key, value in overseas.items():
        # 已知受限源仅在 README 展示，避免把运行环境限制当作站点故障告警。
        # env_limited 已由独立网络 HTTPS 复核证明站点在线(云出口掐断 TLS), 同样不计入告警。
        if (key not in KNOWN_RESTRICTED_SOURCES and not value.get('env_limited')
                and value.get('verdict') in ('DOWN', 'BLOCKED', 'ERROR')):
            alertable.add(key)
    alertable.update(f'core:{key}' for key in conn_core_bad)
    maintenance = {key for key, value in overseas.items()
                   if value.get('verdict') == 'MAINTENANCE'}
    triggered, recovered = [], []
    for key in set(state) | alertable | maintenance:
        item = state.get(key, {'consecutive_bad': 0, 'alerted': False})
        was_alerted = bool(item.get('alerted', False))
        if key in maintenance:
            # 计划内停服: 不新开告警、不误销单; 已存在的告警保持, 等服务恢复后再走 recovered。
            item['last_verdict'] = 'MAINTENANCE'
        elif key in alertable:
            item['consecutive_bad'] = int(item.get('consecutive_bad', 0)) + 1
            if item['consecutive_bad'] >= 2 and not was_alerted:
                triggered.append(key)
                item['alerted'] = True
            if key == '__mainland_engine__':
                item['last_verdict'] = 'ENGINE_FAILED'
            elif key.startswith('core:'):
                item['last_verdict'] = 'CORE_SOURCE_DOWN'
            else:
                item['last_verdict'] = overseas[key]['verdict']
        else:
            if was_alerted:
                recovered.append(key)
            item['consecutive_bad'] = 0
            item['alerted'] = False
            item['last_verdict'] = 'OK'
        state[key] = item
    save_probe_state(state)
    outstanding = [k for k, v in state.items() if v.get('alerted')]
    return {'should_alert': bool(triggered), 'triggered': triggered,
            'recovered': recovered, 'outstanding': outstanding}


def write_readme_section(readme_section):
    """探针快照不再写入 README(即时态数据留在 GH Step Summary 与 artifacts)。

    保留本函数占位是为了兼容 --production/--write-readme 的调用方与日志语义;
    返回 False 表示本轮 README 无变化, workflow 的提交步骤会自然跳过。
    """
    print('[Step 5] README 不再承载探针快照(2026-11-14 起), 结果见 GH Step Summary 与 artifacts')
    return False


def build_step_summary(overseas, mainland, engine_name, alert_msg=None):
    md = "# 🩺 VeneraX 漫画源端到端探活报告 (E2E)\n\n"
    md += f"- **测速时间**：{get_dual_time_str(True)}\n"
    md += f"- **大陆直连引擎**：`{engine_name or '全部失效 (已报警)'}`\n"
    md += f"- **海外探测方式**：`GitHub Actions Runner 按源采用内容／数据／连通分级探测`\n\n"
    if alert_msg:
        md += f"### 🚨 异常告警提醒\n> {alert_msg}\n\n"
    md += "| 漫画源 | 探测深度 | 判定 | 海外实测 | 大陆连通 |\n| :--- | :---: | :--- | :---: | :---: |\n"
    for key, p in hhc.PROBES.items():
        ov = overseas.get(key) or result('NOT_IMPLEMENTED', 'none')
        cn = mainland.get(key) if mainland else None
        cn_cell = f"`{cn['code']}` ({cn['latency']}ms)" if cn else '未测（节点未覆盖或引擎不可用）'
        ov_code = ov['code'] if ov['code'] is not None else '-'
        ov_badge = VERDICT_BADGE[ov['verdict']]
        if ov.get('env_limited'):
            ov_badge += '（出口受限）'
        ov_lat = f"{ov['latency_ms']}ms" if ov['latency_ms'] and ov['latency_ms'] > 0 else '—'
        md += (f"| **{p['name']}** | {ov['tier']} | {ov_badge} | "
               f"`{ov_code}` ({ov_lat}) | {cn_cell} |\n")
    return md


def _alert_key_names(keys):
    """把内部告警 key 转成可读名称（含引擎失效/主力源下线的虚拟 key）。"""
    names = []
    for k in keys:
        if k == '__mainland_engine__':
            names.append('大陆双探活引擎')
        elif k.startswith('core:'):
            src = k.split(':', 1)[1]
            names.append(f"{hhc.PROBES.get(src, {}).get('name', src)} (主力源)")
        else:
            names.append(hhc.PROBES.get(k, {}).get('name', k))
    return names


def build_alert_body(overseas, mainland, engine_name, content_bad, conn_core_bad,
                     triggered=None, recovered=None, outstanding=None):
    keys = list(triggered) if triggered is not None else list(content_bad) + list(conn_core_bad)
    body = f"## 🚨 [VeneraX 探活告警] 源探测发现异常\n\n"
    body += f"- **检测时间**：{get_dual_time_str(True)}\n"
    body += f"- **大陆直连引擎**：`{engine_name or '全部失效 (已报警)'}`\n\n"
    if not mainland:
        body += "### ❗ 大陆双探活引擎失效\n私有 SSH 探针连接失败，且 Globalping 备用公共探针无响应。请检查探针服务器或 Secrets 配置。\n\n"
    rows = []
    for k in keys:
        if k.startswith('core:'):
            src = k.split(':', 1)[1]
            name = hhc.PROBES.get(src, {}).get('name', src)
            ov = overseas.get(src) or {}
            cn_item = (mainland or {}).get(src, {})
            # 主力的告警条件是「双端延迟 -1」，但海外 210/403 属于有响应却被风控，不能写成无法直连。
            badge = VERDICT_BADGE.get(ov.get('verdict'), VERDICT_BADGE['DOWN']) \
                if ov.get('verdict') else VERDICT_BADGE['DOWN']
            detail = (f"大陆直连不可用 (`{cn_item.get('code', '-')}`)；"
                      f"海外 `{ov.get('code', '-')}` —— {ov.get('detail') or '无响应'}")
            rows.append(f"| **{name}** (主力源) | {ov.get('tier', 'conn')} | {badge} | {detail} |")
        elif k in overseas:
            ov = overseas[k]
            badge = VERDICT_BADGE[ov['verdict']]
            if ov.get('env_limited'):
                badge += '（出口受限）'
            rows.append(f"| **{hhc.PROBES[k]['name']}** | {ov['tier']} | {badge} | "
                        f"{ov['detail'] or '—'} |")
        elif k == '__mainland_engine__':
            rows.append(f"| **大陆双探活引擎** | engine | ❌ **无法直连** | SSH 私有探针与 Globalping 备用探针均无响应 |")
    if rows:
        body += "### 📉 源探测异常（连续 2 次异常才计入告警）\n\n"
        body += "| 漫画源 | 探测深度 | 判定 | 详情 |\n| :--- | :--- | :--- | :--- |\n"
        body += "\n".join(rows) + "\n\n"
    if outstanding:
        still = "、".join(_alert_key_names(outstanding))
        body += f"### ⏳ 仍在告警态的源\n{still}\n\n"
    if recovered:
        back = "、".join(_alert_key_names(recovered))
        body += (f"### ✅ 已恢复\n以下源本轮恢复正常，对应告警状态已清除：**{back}**\n\n")
    if not rows and not recovered:
        body += "### ❗ 告警触发\n本轮存在达到告警阈值的异常，详见运行产物中的 `results.json`。\n\n"
    return body

# ---------------------------------------------------------------- 主流程（模拟 GitHub workflow 步骤）

def main():
    global OUT_DIR, PRODUCTION, WRITE_README
    parser = argparse.ArgumentParser(description='VeneraX E2E health probe')
    parser.add_argument('--production', action='store_true', help='enable README update and persistent alert state')
    parser.add_argument('--write-readme', action='store_true', help='write the generated section into README.md')
    args = parser.parse_args()
    PRODUCTION = args.production
    WRITE_README = args.write_readme or PRODUCTION
    os.makedirs(OUT_DIR, exist_ok=True)
    for filename in ('has_alert.txt', 'health_check_alert.md', 'alert_title.txt', 'alert_meta.json'):
        path = os.path.join(OUT_DIR, filename)
        if os.path.exists(path):
            os.remove(path)
    started = time.time()
    print("=" * 66)
    print("VeneraX E2E Health Check — 本地完整流程演练 (模拟 GitHub Actions)")
    print("=" * 66)

    # Step 1: 验证索引（对应 workflow "Validate indexed source files"）
    sources = json.loads(open(os.path.join(ROOT, 'index.json'), encoding='utf-8').read())
    for s in sources:
        assert os.path.isfile(os.path.join(ROOT, s['fileName'])), f"Missing indexed source file: {s['fileName']}"
    print(f"[Step 1] 索引校验通过: {len(sources)} 个源文件齐全")

    # Step 2: 海外端到端探测（对应 "Run Hybrid Health Check" 海外列）
    overseas = run_overseas()

    # Step 3: 大陆双引擎探测（SSH 优先 → Globalping 故障转移；本地无 SSH Secret, 演练故障转移路径）
    mainland, engine_name = run_mainland()

    # Step 4: 判定汇总 + 告警规则
    content_bad = [k for k, v in overseas.items()
                   if k not in KNOWN_RESTRICTED_SOURCES
                   and not v.get('env_limited')
                   and v['verdict'] in ('DOWN', 'BLOCKED', 'ERROR')]
    conn_core_bad = []
    if mainland:
        for core_key in ('copy_manga', 'Komiic', 'baozi'):
            if overseas.get(core_key, {}).get('latency_ms', -1) < 0 and mainland.get(core_key, {}).get('latency', -1) < 0:
                conn_core_bad.append(core_key)
    engine_failed = mainland is None

    if PRODUCTION:
        decision = update_alert_state(overseas, mainland, engine_failed, conn_core_bad)
    else:
        # 演练模式不落盘状态机，等价于「首次即告警」：本轮异常源全部计为仍在告警，产物才不会自相矛盾。
        dry_triggered = list(content_bad) + [f'core:{k}' for k in conn_core_bad] \
                        + (['__mainland_engine__'] if engine_failed else [])
        decision = {'should_alert': bool(dry_triggered),
                    'triggered': dry_triggered, 'recovered': [], 'outstanding': dry_triggered}
    has_alert = decision['should_alert']
    triggered, recovered, outstanding = (decision['triggered'], decision['recovered'],
                                         decision['outstanding'])
    alert_msg = None
    if has_alert:
        alert_msg = "源探测发现异常" if (triggered or content_bad or conn_core_bad) else "大陆双探活引擎失效"
        alert_body = build_alert_body(overseas, mainland, engine_name, content_bad, conn_core_bad,
                                      triggered=triggered, recovered=recovered,
                                      outstanding=[k for k in outstanding if k not in triggered])
        with open(os.path.join(OUT_DIR, 'health_check_alert.md'), 'w', encoding='utf-8') as f:
            f.write(alert_body)
        # Issue 标题只写本轮越过告警阈值的源，避免把单次抖动的源并进真实故障的标题。
        bad_names = _alert_key_names([k for k in dict.fromkeys(triggered)])
        if bad_names:
            shown = '、'.join(bad_names[:3])
            if len(bad_names) > 3:
                shown += f" 等{len(bad_names)}源"
            alert_title = f"[🚨 探活异常告警] {alert_msg}: {shown}"
        else:
            alert_title = f"[🚨 探活异常告警] {alert_msg}"
        with open(os.path.join(OUT_DIR, 'alert_title.txt'), 'w', encoding='utf-8') as f:
            f.write(alert_title)
        print(f"\n🚨 告警成立: {alert_msg} → {OUT_DIR}/health_check_alert.md")

    # 告警状态机元数据：scripts/alert_issues.py 据此按 Issue 维度自动销单/补评论。
    # 内部 key（recovered_keys/outstanding_keys）供判断，显示名供评论正文使用。
    # 全量源名 -> 内部 key 映射：历史 Issue 标题里的源可能本轮已不在告警态（如 CCC），
    # 只看本轮集合会映射不到，导致该 Issue 永远无法判断是否可销单。
    name_to_key = {}
    for _key in hhc.PROBES:
        name_to_key[hhc.PROBES[_key].get('name', _key)] = _key
        name_to_key[_key] = _key
    name_to_key['大陆双探活引擎'] = '__mainland_engine__'
    for _key in hhc.PROBES:
        name_to_key[f"{hhc.PROBES[_key].get('name', _key)} (主力源)"] = f'core:{_key}'
    with open(os.path.join(OUT_DIR, 'alert_meta.json'), 'w', encoding='utf-8') as f:
        json.dump({'has_alert': has_alert,
                   'triggered': _alert_key_names(triggered),
                   'recovered': _alert_key_names(recovered),
                   'outstanding': _alert_key_names(outstanding),
                   'recovered_keys': recovered,
                   'outstanding_keys': outstanding,
                   'name_to_key': name_to_key}, f, ensure_ascii=False, indent=2)

    # Step 5: 产物输出（全部写入 work/e2e_run/, 不触碰真实 README.md）
    with open(os.path.join(OUT_DIR, 'results.json'), 'w', encoding='utf-8') as f:
        json.dump({"generated_at": datetime.now(timezone.utc).isoformat(),
                   "engine_mainland": engine_name, "has_alert": has_alert,
                   "overseas": overseas, "mainland": mainland}, f, ensure_ascii=False, indent=2)

    readme_section = build_readme_section(overseas, mainland, engine_name)
    with open(os.path.join(OUT_DIR, 'README_section_preview.md'), 'w', encoding='utf-8') as f:
        f.write(readme_section)
    readme_warn = None
    if WRITE_README:
        # README 自 2026-11-14 起不再承载探针快照; 本调用为兼容占位, 恒返回 False
        if write_readme_section(readme_section):  # pragma: no cover
            print('[Step 5] README.md 已更新')
    else:
        print(f"[Step 5] README 区块预览 → {OUT_DIR}/README_section_preview.md (真实 README 未改动)")

    summary = build_step_summary(overseas, mainland, engine_name, alert_msg)
    if readme_warn:
        # 标记丢失若只走日志会被淹没，必须进 step summary 才能在每次运行页面被看到。
        summary += f"\n---\n\n> ⚠️ **README 更新已跳过**: {readme_warn}\n"
    with open(os.path.join(OUT_DIR, 'step_summary.md'), 'w', encoding='utf-8') as f:
        f.write(summary)
    gh_summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if gh_summary:
        with open(gh_summary, 'a', encoding='utf-8') as f:
            f.write(summary)
    with open(os.path.join(OUT_DIR, 'has_alert.txt'), 'w') as f:
        f.write('true' if has_alert else 'false')

    # 汇总打印
    print("\n" + "=" * 66)
    print(f"{'漫画源':<12} {'深度':<8} {'判定':<16} 延迟")
    print("-" * 66)
    for key, p in hhc.PROBES.items():
        ov = overseas[key]
        print(f"{p['name']:<12} {ov['tier']:<8} {ov['verdict']:<16} {ov['latency_ms']}ms")
    print("-" * 66)
    n_ok = sum(1 for v in overseas.values() if v['verdict'].startswith('OK'))
    print(f"内容级 {sum(1 for v in overseas.values() if v['tier']=='content')} 个 | "
          f"端到端通过 {sum(1 for v in overseas.values() if v['verdict']=='OK_CONTENT')} 个 | "
          f"总耗时 {time.time()-started:.0f}s | 产物目录: {OUT_DIR}")

    # 模拟 workflow 的 Propagate Final Status（引擎失效才整体失败, 与现行 main() 行为一致）
    if engine_failed:
        sys.exit(1)


if __name__ == '__main__':
    main()
