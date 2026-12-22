# -*- coding: utf-8 -*-
"""M5 测试：离线布局、HTTP 端点、回调数值与后端一致。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".pylibs"))

m5 = pytest.importorskip("M5.m5_web", reason="需要 dash/plotly")


def test_layout_has_title():
    text = json.dumps(m5.app.layout, ensure_ascii=False, default=str)
    assert "低轨卫星星座实时覆盖仿真系统" in text
    assert "离线视图" in text


def test_http_endpoints():
    client = m5.app.server.test_client()
    root = client.get("/")
    assert root.status_code == 200
    layout = client.get("/_dash-layout")
    assert layout.status_code == 200
    payload = layout.get_json()
    assert payload["type"] == "Div"
    deps = client.get("/_dash-dependencies")
    assert deps.status_code == 200


def test_offline_no_external_urls():
    text = json.dumps(m5.app.layout, ensure_ascii=False, default=str)
    assert "http://" not in text
    assert "https://" not in text
    assert m5.GEOJSON.exists()
    assert m5.GEOJSON.stat().st_size > 50_000


def test_callback_matches_backend():
    index = 10
    threshold = 5.0
    map_fig, heat_fig, series_fig, kpi, table, label = m5.update_view(
        "oneweb", index, threshold
    )
    displayed = int(kpi[0].children[1].children)
    expected = int((m5.DATA["oneweb"].elev[:, index] >= threshold).sum())
    assert displayed == expected
    assert len(map_fig.data) > 50
    assert len(heat_fig.data) > 50
    assert len(series_fig.data) >= 1
    assert isinstance(table, list)
    assert "UTC" in label


def test_threshold_monotonic():
    counts = []
    for threshold in (0, 10, 30):
        _, _, _, kpi, _, _ = m5.update_view("oneweb", 0, threshold)
        counts.append(int(kpi[0].children[1].children))
    assert counts[0] >= counts[1] >= counts[2]


def test_pass_table_content():
    table = m5.DATA["oneweb"].passes
    assert len(table) > 0
    row = table[0]
    for key in ("AOS (UTC)", "TCA (UTC)", "LOS (UTC)", "最大仰角", "时长"):
        assert key in row


def test_backend_single_time_agrees():
    from spg.coverage import coverage_at_points

    index = 20
    times = [m5.TIMES[index]]
    result = coverage_at_points(
        m5.RAW["oneweb"], times, [22.5], [114.0], 0.0
    )
    expected = int(result.counts[0][0])
    _, _, _, kpi, _, _ = m5.update_view("oneweb", index, 0.0)
    assert int(kpi[0].children[1].children) == expected
