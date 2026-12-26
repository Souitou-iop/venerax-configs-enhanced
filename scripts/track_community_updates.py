"""Compare public default-branch indexes. Dry run unless explicitly published by CI."""
import argparse
import base64
import collections
import json
import os
from pathlib import Path
import re
import subprocess
import sys

TRACKED_REPOSITORIES = [
    ('senran-N/venera-configs', 'senran-N (禁漫/Hitomi/拷贝增强)'),
    ('YHQY-Dev/venera-sources', 'YHQY (国内小众源集合)'),
    ('AXmishell/venera-configs', 'AXmishell (漫蛙/GoDa/hipmh)'),
    ('Qing-Novel/venerax-configs', 'Qing-Novel (VeneraX配套源)'),
    ('EricDasha/venera-configs', 'EricDasha (nhentai/manwaba)'),
    ('coldnighten/venera-configs', 'coldnighten (清理停运源)'),
    ('venera-app/venera-configs', '官方原版仓库'),
]

TITLE = "[社区更新动态] 发现社区漫画源有新版本或新源发布"
HEADER = "## 🔍 社区漫画源更新巡检报告"
MARKER = "<!-- community-index-v2 "
ALIASES = {"manwa": "manwaba", "rumanhua2": "rumanhua"}
RETIRED = {"manga51", "bukamh"}
SELF_HOSTED = {"komga", "lanraragi", "kavita"}
ROOT = Path(__file__).resolve().parents[1]


def parse_semver(version):
    fields = version.lstrip("vV").split("-")[0].split(".")
    return tuple(map(int, fields + ["0"] * max(0, 3 - len(fields))))


def api(path, method="GET", **fields):
    args = ["gh", "api", "--method", method, path]
    if fields:
        args += ["--input", "-"]
    result = subprocess.run(args, input=json.dumps(fields) if fields else None,
                            text=True, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(f"GitHub {method} {path} 请求失败")
    return json.loads(result.stdout)


def read_index(repo):
    # Omitting ref uses the repository's actual default branch, including latest.
    data = api(f"repos/{repo}/contents/index.json")
    rows = json.loads(base64.b64decode(data["content"]).decode("utf-8-sig"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("空索引")
    entries = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("索引格式异常")
        key, version = row.get("key"), row.get("version", "1.0.0")
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_]{1,80}", key):
            raise ValueError("无效的 key")
        if not isinstance(version, str) or not re.fullmatch(r"[vV]?\d+(?:\.\d+)*(?:-[\w.]+)?", version):
            raise ValueError("无效的版本号")
        # Do not publish remote markdown, mentions, URLs or arbitrary HTML.
        name = re.sub(r"[^\w .()（）·一-龥]", "", str(row.get("name") or key))[:50]
        if key not in entries or parse_semver(version) > parse_semver(entries[key][1]):
            entries[key] = [name, version]
    return entries


def collect(previous, reader=read_index):
    sources, unavailable = {}, []
    for repo, _ in TRACKED_REPOSITORIES:
        try:
            sources[repo] = reader(repo)
        except (ValueError, KeyError, TypeError, RuntimeError, subprocess.TimeoutExpired):
            unavailable.append(repo)
            if repo in previous:
                sources[repo] = previous[repo]
    if len(unavailable) == len(TRACKED_REPOSITORIES):
        raise RuntimeError("所有社区仓库均不可读，保留上次报告")
    return sources, unavailable


def candidates(local, sources):
    known = {x["key"].casefold(): x["version"] for x in local}
    grouped = collections.defaultdict(list)
    for repo, entries in sources.items():
        for key, (name, version) in entries.items():
            key = ALIASES.get(key.casefold(), key.casefold())
            if key in RETIRED:
                continue
            if key in known and parse_semver(version) <= parse_semver(known[key]):
                continue
            grouped[key].append((repo, name, version))
    result = {}
    for key, rows in sorted(grouped.items()):
        rows.sort(key=lambda x: x[0])
        best = max(rows, key=lambda x: parse_semver(x[2]))
        kind = "版本差异" if key in known else ("自建书库" if key in SELF_HOSTED else "待评估")
        result[key] = [kind, best[1], known.get(key, "—"), best[2], best[0], len(rows)]
    return result


def render(local, sources, unavailable):
    rows = candidates(local, sources)
    lines = [HEADER, "", "社区版本号只作比较。候选尚未核实免费阅读范围和登录要求。", ""]
    if unavailable:
        lines += ["本轮未能读取以下仓库，有历史记录时沿用上次结果。", ", ".join(unavailable), ""]
    lines += ["| 分类 | 名称及标识 | 本库 | 参考版本 | 参考仓库 | 同类记录 |",
              "|---|---|---|---|---|---|"]
    for key, (kind, name, local_v, version, repo, count) in sorted(rows.items(), key=lambda x: x[1]):
        lines.append(f"| {kind} | {name} `{key}` | {local_v} | {version} | [{repo}](https://github.com/{repo}) | {count} |")
    if not rows:
        lines.append("\n本轮没有候选或较高版本。")
    return "\n".join(lines)


def find_board(base):
    # Only edit the existing bot-owned report, never a user issue with a similar title.
    for page in range(1, 11):
        items = api(f"{base}?state=open&per_page=100&page={page}")
        for item in items:
            if ("pull_request" not in item and item["title"] == TITLE
                    and item["user"]["login"] == "github-actions[bot]"
                    and (item.get("body") or "").startswith(HEADER)):
                return item
        if len(items) < 100:
            return None
    raise RuntimeError("未能完整检查现有 Issue，停止发布")


def publish(base, board, report, sources):
    old = (board or {}).get("body") or ""
    if old.split(MARKER)[0].rstrip() == report.rstrip():
        return "没有变化"
    # Keep the last public index per repository so a temporary outage cannot erase candidates.
    state = json.dumps(sources, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    body = f"{report}\n\n{MARKER}{state} -->"
    if len(body.encode()) > 65000:
        raise ValueError("报告过长，保留上次结果")
    if board:
        api(f"{base}/{board['number']}", "PATCH", body=body)
        return "已更新原报告"
    api(base, "POST", title=TITLE, body=body)
    return "已创建报告"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    local = json.loads((ROOT / "index.json").read_text())
    base = f"repos/{os.environ['GITHUB_REPOSITORY']}/issues" if args.publish else ""
    board = find_board(base) if args.publish else None
    old = (board or {}).get("body") or ""
    previous = json.loads(old.split(MARKER, 1)[1].split(" -->", 1)[0]) if MARKER in old else {}
    sources, unavailable = collect(previous)
    report = render(local, sources, unavailable)
    print(report)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as stream:
            print(report, file=stream)
    if args.publish:
        print(publish(base, board, report, sources))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
