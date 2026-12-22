# -*- coding: utf-8 -*-
"""UTC 时间解析工具（M1–M5 共用）。"""

from __future__ import annotations

from datetime import datetime, timezone

UTC = timezone.utc


def parse_utc(text: str) -> datetime:
    """解析 ISO 8601；无时区按 UTC；支持 ``now``。"""
    value = (text or "").strip()
    if value.lower() in ("now", "当前"):
        return datetime.now(UTC).replace(microsecond=0)
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"无法解析时间 {text!r}，请用 ISO 8601，例如 2026-10-27T00:00:00Z"
        ) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)
