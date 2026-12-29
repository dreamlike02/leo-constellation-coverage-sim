# -*- coding: utf-8 -*-
"""M4 单元测试：网格生成、重访统计、可见性定义。"""

from __future__ import annotations

import numpy as np
import pytest

from spg.coverage import grid_points, revisit_statistics


class TestGrid:
    def test_shape_and_endpoints(self):
        lats, lons = grid_points(22.0, 24.0, 113.0, 115.0, 1.0)
        assert len(lats) == len(lons) == 9
        assert lats.min() == 22.0 and lats.max() == 24.0
        assert lons.min() == 113.0 and lons.max() == 115.0

    def test_reversed_bounds(self):
        lats, lons = grid_points(24.0, 22.0, 115.0, 113.0, 1.0)
        assert lats.min() == 22.0 and lats.max() == 24.0

    def test_invalid_step(self):
        with pytest.raises(ValueError):
            grid_points(0, 1, 0, 1, 0)


class TestRevisit:
    def test_two_intervals(self):
        visible = np.array([0, 1, 1, 0, 0, 1, 1, 0], dtype=bool)
        mean, mx = revisit_statistics(visible, step_s=60)
        # 两个不可见采样点，按采样区间中点界定切换时刻
        assert mean == pytest.approx(120.0)
        assert mx == pytest.approx(120.0)

    def test_never_visible(self):
        mean, mx = revisit_statistics(np.zeros(10, dtype=bool), 60)
        assert np.isnan(mean) and np.isnan(mx)

    def test_always_visible(self):
        mean, mx = revisit_statistics(np.ones(10, dtype=bool), 60)
        assert np.isnan(mean) and np.isnan(mx)

    def test_single_interval(self):
        mean, _ = revisit_statistics(np.array([0, 1, 1, 1, 0], dtype=bool), 60)
        assert np.isnan(mean)
