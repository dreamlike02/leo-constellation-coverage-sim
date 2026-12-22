# -*- coding: utf-8 -*-
"""M3 单元测试：过境分段、边界细化、零点定位。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from spg.passes import Pass, bisect_zero, find_passes

UTC = timezone.utc
T0 = datetime(2026, 1, 1, tzinfo=UTC)


def series(values, step=10.0):
    times = [T0 + timedelta(seconds=step * i) for i in range(len(values))]
    return times, values


def test_single_triangular_pass():
    # 0..300 s 一个三角峰，峰在 150 s（谷值取 -1，明确低于地平线）
    values = [max(-1.0, 30.0 - abs(i * 10 - 150) / 5.0) for i in range(31)]
    times, elev = series(values)
    passes = find_passes(times, elev, threshold_deg=0.0)
    assert len(passes) == 1
    p = passes[0]
    assert p.max_elevation_deg == pytest.approx(30.0, abs=0.02)
    assert abs((p.tca - (T0 + timedelta(seconds=150))).total_seconds()) <= 10.0
    assert p.duration_s > 0


def test_two_passes_and_threshold():
    values = [-1.0] * 10 + [20.0] * 5 + [-1.0] * 10 + [20.0] * 5 + [-1.0] * 10
    times, elev = series(values)
    assert len(find_passes(times, elev, threshold_deg=0.0)) == 2
    assert len(find_passes(times, elev, threshold_deg=25.0)) == 0


def test_pass_spanning_whole_window():
    values = [5.0] * 20
    times, elev = series(values)
    passes = find_passes(times, elev, threshold_deg=0.0)
    assert len(passes) == 1
    assert passes[0].aos == times[0]
    assert passes[0].los == times[-1]


def test_empty_and_short():
    assert find_passes([], []) == []
    assert find_passes([T0], [1.0]) == []


def test_bisect_zero():
    f = lambda t: (t - (T0 + timedelta(seconds=123.4))).total_seconds()
    root = bisect_zero(f, T0, T0 + timedelta(seconds=300), tol_s=0.01)
    assert abs((root - (T0 + timedelta(seconds=123.4))).total_seconds()) < 0.02


def test_bisect_zero_same_sign():
    with pytest.raises(ValueError):
        bisect_zero(lambda t: 1.0, T0, T0 + timedelta(seconds=10))


def test_pass_serialization():
    p = Pass(T0, T0 + timedelta(seconds=60), T0 + timedelta(seconds=120), 45.0)
    d = p.to_dict()
    assert d["duration_s"] == 120.0
    assert d["aos_utc"].endswith("Z")
    assert d["max_elevation_deg"] == 45.0
