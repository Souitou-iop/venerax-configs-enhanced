"""Sanitized history snapshots and idempotent local history storage."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .diagnose import (
    DIAGNOSE_HISTORY_SCHEMA_VERSION,
    DiagnoseInputError,
    compare_context,
    normalize_report,
    observation_order,
    captured_at,
)


def snapshot_report(report: dict, run_id: str | None = None) -> dict:
    normalized = normalize_report(report)
    meta = normalized["context"]
    run_id = run_id or normalized["report_hash"][:24]
    return {
        "diagnose_history_schema_version": DIAGNOSE_HISTORY_SCHEMA_VERSION,
        "run_id": run_id,
        "report_hash": normalized["report_hash"],
        "captured_at": normalized["time"],
        "context": meta,
        "complete": normalized["complete"],
        "scope": report.get("meta", {}).get("scope", "full"),
        "source_count": len(normalized["sources"]),
        "sources": list(normalized["sources"].values()),
    }


def write_snapshot(snapshot: dict, history_dir: Path) -> Path:
    history_dir.mkdir(parents=True, exist_ok=True)
    run_id = str(snapshot.get("run_id", ""))
    if not run_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in run_id):
        raise DiagnoseInputError("run_id 含有非法字符")
    path = history_dir / f"{run_id}.json"
    encoded = json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n"
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = None
        if existing != snapshot:
            raise DiagnoseInputError(f"相同 run_id 已存在不同快照: {run_id}")
        return path
    path.write_text(encoded, encoding="utf-8")
    return path


def load_history(history_dir: Path) -> list[dict]:
    if not history_dir.exists():
        return []
    records = []
    for path in sorted(history_dir.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(record, dict) or
                    record.get("diagnose_history_schema_version") != DIAGNOSE_HISTORY_SCHEMA_VERSION):
                continue
            rows = record.get("sources")
            if (isinstance(rows, list) and rows and isinstance(record.get("context"), dict)
                    and all(isinstance(row, dict) and isinstance(row.get("key"), str)
                            and row["key"] and isinstance(row.get("state"), str) for row in rows)
                    and len({row["key"] for row in rows}) == record.get("source_count") == len(rows)
                    and captured_at(record)):
                records.append(record)
        except (OSError, json.JSONDecodeError):
            continue
    return records


def prune_history(history_dir: Path, days: int = 90) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    removed = 0
    if not history_dir.exists():
        return removed
    for path in history_dir.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(record, dict) or
                    record.get("diagnose_history_schema_version") != DIAGNOSE_HISTORY_SCHEMA_VERSION):
                continue
            when = captured_at(record)
            if record.get("run_id") == path.stem and when and when < cutoff:
                path.unlink()
                removed += 1
        except (OSError, ValueError):
            continue
    return removed


def history_as_report(record: dict) -> dict:
    return {
        "schema_version": 2,
        "meta": record.get("context") or {},
        "results": record.get("sources") or [],
    }


def select_baseline(current_report: dict, history: list[dict]) -> dict | None:
    current = normalize_report(current_report)
    candidates = []
    for record in history:
        if record.get("report_hash") == current["report_hash"]:
            continue
        if not record.get("complete") or not compare_context(current, record).comparable:
            continue
        candidates.append(record)
    if not candidates:
        return None
    candidates.sort(key=observation_order, reverse=True)
    # A focused run says nothing about sources it did not test. Keep the latest
    # compatible observation per key, stopping at the last catalog-wide run.
    selected = {}
    focused = current_report.get("meta", {}).get("scope") == "focused"
    for record in candidates:
        for source in record["sources"]:
            key = source["key"]
            if not focused or key in current["sources"]:
                selected.setdefault(key, source)
        if record.get("scope", "full") == "full":
            break
    return history_as_report({**candidates[0], "sources": list(selected.values())})
