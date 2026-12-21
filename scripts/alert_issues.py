#!/usr/bin/env python3
"""按 issue 维度自动销单 / 补评论探活告警 Issue。

旧逻辑（workflow 内联 bash）只有 `outstanding == 0` 才关闭 Issue。只要还有
长期不可达的源（如 51漫画/布卡漫画站点下线），所有历史告警 Issue 都永远关不掉，
且每轮都会往每个 Issue 重复发一条「部分恢复」评论。

新逻辑：每个告警 Issue 标题里列出的源就是它跟踪的范围（`_alert_name_map` 把
显示名映射回内部 key）。这些源全部不再处于告警态时关闭该 Issue；只有本轮确实
恢复了该 Issue 跟踪的源时才补一条评论，避免刷屏。

用法：
    python3 scripts/alert_issues.py work/e2e_run/alert_meta.json [--dry-run]
"""
import json
import os
import subprocess
import sys

ALERT_TITLE_MARK = '探活异常告警'
CRASH_TITLE_MARK = '探针进程崩溃'
BAD_SOURCE_MARK = '源探测发现异常'


def parse_issue_source_keys(title, name_to_key):
    """返回 (is_alert_issue, keys)。

    keys 为 None 表示标题未列具体源（全局告警），只有全部源恢复才关闭。
    keys 里的 `?name` 表示无法映射的源名：保守起见不自动关闭该 Issue。
    """
    if ALERT_TITLE_MARK not in title or CRASH_TITLE_MARK in title:
        return False, []
    if BAD_SOURCE_MARK not in title:
        return True, None
    rest = title.split(BAD_SOURCE_MARK, 1)[1].lstrip(':： ')
    if not rest.strip():
        return True, None
    # 标题超过 3 个源时会写成「A、B、C 等N源」：只看列出的前 3 个不够，
    # 保守起见按「源名单不完整」处理，不自动关闭。
    if ' 等' in rest and rest.rstrip().endswith('源'):
        return True, ['?truncated-title']
    keys = []
    for name in rest.split('、'):
        name = name.strip()
        if not name:
            continue
        key = name_to_key.get(name)
        keys.append(key if key else '?' + name)
    return True, keys


def _display_names(keys, name_to_key):
    """内部 key -> 显示名（取 name_to_key 里第一个映射到该 key 的名字）。"""
    rev = {}
    for name, key in name_to_key.items():
        rev.setdefault(key, name)
    return [rev.get(k, k) for k in keys]


def decide_issue_actions(issues, meta):
    """issues: [{number, title}]；meta: alert_meta.json 内容。

    返回 [{number, title, action: 'close' | 'comment' | None, body}]。
    """
    name_to_key = meta.get('name_to_key') or {}
    outstanding = set(meta.get('outstanding_keys') or [])
    recovered = set(meta.get('recovered_keys') or [])
    actions = []
    for issue in issues:
        title = issue.get('title', '')
        is_alert, keys = parse_issue_source_keys(title, name_to_key)
        if not is_alert:
            continue
        if keys is None:
            # 全局告警：全部源恢复才关闭
            if not outstanding:
                action = 'close'
                names = meta.get('recovered') or []
                body = ('**自动销单**：本轮探测未发现任何处于告警态的源，本 Issue 已无对应故障。\n\n'
                        + (f'本轮恢复的源：**{"、".join(names)}**\n\n' if names else '')
                        + '若后续再次连续 2 次异常，探针会自动开新 Issue。')
            elif recovered:
                action = 'comment'
                names = meta.get('recovered') or []
                body = ('**部分恢复**：本轮以下源已恢复正常：**' + '、'.join(names) + '**\n\n'
                        f'仍有 {len(outstanding)} 个源处于告警态，本 Issue 保持打开。')
            else:
                action = None
                body = ''
        else:
            unknown = [k for k in keys if k.startswith('?')]
            still = [k for k in keys if k in outstanding]
            rec_here = [k for k in keys if k in recovered]
            if not still and not unknown:
                action = 'close'
                names = _display_names(rec_here or keys, name_to_key)
                body = ('**自动销单**：本 Issue 跟踪的源已全部恢复正常：**'
                        + '、'.join(names) + '**\n\n'
                        '若后续再次连续 2 次异常，探针会自动开新 Issue。')
            elif rec_here:
                action = 'comment'
                names = _display_names(rec_here, name_to_key)
                still_names = _display_names(still, name_to_key)
                body = ('**部分恢复**：以下源本轮已恢复正常：**'
                        + '、'.join(names) + '**\n\n'
                        + (f'本 Issue 仍有 {len(still)} 个源处于告警态（{"、".join(still_names)}），保持打开。'
                           if still else '本 Issue 保持打开。'))
            else:
                action = None
                body = ''
        actions.append({'number': issue['number'], 'title': title,
                        'action': action, 'body': body})
    return actions


def _gh(*args):
    return subprocess.run(['gh', *args], check=True, capture_output=True, text=True).stdout


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    meta_path = argv[1]
    dry_run = '--dry-run' in argv[2:]
    with open(meta_path, encoding='utf-8') as f:
        meta = json.load(f)
    issues = json.loads(_gh('issue', 'list', '--state', 'open', '--limit', '100',
                            '--json', 'number,title'))
    for item in decide_issue_actions(issues, meta):
        n, action = item['number'], item['action']
        if not action:
            continue
        if dry_run:
            print(f"[dry-run] #{n} {action}: {item['title']}")
            continue
        if action == 'comment':
            print(f"ℹ️ 部分恢复 — commenting on Issue #{n}.")
            _gh('issue', 'comment', str(n), '--body', item['body'])
        elif action == 'close':
            print(f"✅ 对应源已全部恢复 — closing Issue #{n}.")
            _gh('issue', 'comment', str(n), '--body', item['body'])
            _gh('issue', 'close', str(n), '--reason', 'completed')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
