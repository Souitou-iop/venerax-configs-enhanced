"""Plan live acceptance from the last actual observation of each source."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import time
import re

from .config import load_config
from .diagnose import captured_at
from .diagnose_history import load_history

ROOT = Path(__file__).resolve().parents[2]


def choose(records, hashes, context, now, manual=False, alerts=()):
    # Sunday starts a new cycle. Recover a missed Sunday on the next scheduled run.
    sunday = now.date() - timedelta(days=(now.weekday() + 1) % 7)
    if manual:
        return "full", {}
    recent = []
    for record in records:
        meta = record.get("context", {})
        when = captured_at(record)
        if (record.get("complete") and when and sunday <= when.date() and when <= now
                and all(meta.get(k) == v for k, v in context.items())):
            recent.append((when, record))
    recent.sort(key=lambda item: item[0], reverse=True)
    if not any(r.get("scope", "full") == "full" for _, r in recent):
        return "full", {}

    observations = {key: [] for key in hashes}
    for when, record in recent:
        for src in record["sources"]:
            if src["key"] in observations:
                observations[src["key"]].append((when, src))
    reasons = {}
    for key, samples in observations.items():
        if not samples:
            reasons[key] = "新增"
            continue
        when, latest = samples[0]
        state = latest["state"]
        if hashes[key] != latest.get("source_sha256"):
            reasons[key] = "脚本变化"
        elif key in alerts and state == "PASS":
            reasons[key] = "网站异常"
        elif state == "BLOCKED":
            # Confirm once, then leave stable restrictions to the weekly run.
            if len(samples) < 2 or samples[1][1]["state"] != state:
                reasons[key] = "复核访问限制"
        elif state != "PASS":
            repeated = len(samples) >= 3 and all(
                (s["state"], s.get("error_code"), s.get("source_sha256")) ==
                (state, latest.get("error_code"), hashes[key]) for _, s in samples[:3])
            if not repeated or now - when >= timedelta(days=3):
                reasons[key] = "复查 " + state
    return ("focused" if reasons else "idle"), reasons


def site_alerts(path):
    if not path.is_file() or time.time() - path.stat().st_mtime > 36 * 3600:
        return set()
    try:
        state = json.loads(path.read_text())
        return {key.removeprefix("core:") for key, item in state.items()
                if item.get("alerted") or item.get("consecutive_bad")}
    except (ValueError, AttributeError):
        print("::warning::忽略格式异常的网站状态缓存")
        return set()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--history-dir", type=Path, required=True)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    config = ROOT / "scripts/vsa_sources.yml"
    cfg = load_config(config)
    index = json.loads((ROOT / "index.json").read_text())
    hashes = {}
    for item in index:
        key = item["key"]
        if not re.fullmatch(r"[a-zA-Z0-9_]+", key):
            raise ValueError(f"非法标识 {key!r}")
        if not cfg.get(key).exempt:
            hashes[key] = hashlib.sha256((ROOT / item["fileName"]).read_bytes()).hexdigest()
    context = {"mode": "live", "strict": True,
               "config_hash": hashlib.sha256(config.read_bytes()).hexdigest()[:16],
               "runtime_build_id": (ROOT / "scripts/vsa/RUNTIME_PIN").read_text().strip()}
    mode, reasons = choose(
        load_history(args.history_dir), hashes, context, datetime.now(timezone.utc),
        args.full, site_alerts(ROOT / "work/e2e_run/probe_state.json"),
    )
    summary = {"full": f"全量检查 {len(index)} 个源，含 {len(index) - len(hashes)} 个豁免项",
               "focused": f"按需复测 {len(reasons)} 个源",
               "idle": "没有需要复测的源，跳过构建和线上请求"}[mode]
    lines = ["## 本轮验收计划", "", summary, ""]
    lines.extend(f"- `{key}` {reason}" for key, reason in reasons.items())
    print("\n".join(lines))
    if output := os.getenv("GITHUB_OUTPUT"):
        with open(output, "a") as stream:
            print(f"mode={mode}\nkeys={','.join(reasons)}", file=stream)
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(path, "a") as stream:
            print("\n".join(lines), file=stream)


if __name__ == "__main__":
    main()
