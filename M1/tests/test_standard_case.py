# -*- coding: utf-8 -*-
"""M1 验证：SGP4 标准算例（官方验证向量，位置误差 < 1 m）。

算例：NORAD 00005，TLE 与 TEME 位置/速度取自
Spacetrack Report #3 / Vallado《Fundamentals of Astrodynamics》配套的
SGP4 验证数据（CelesTrak SGP4 Verification Tutorial 亦以该实现为基准）。
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest

from spg.propagate import SGP4Propagator
from spg.tle import TLE

L1 = "1 00005U 58002B   00179.78495062  .00000023  00000-0  28098-4 0  4753"
L2 = "2 00005  34.2682 348.7242 1859667 331.7664  19.3264 10.82419157413667"

#: 官方 SGP4 验证向量：分钟数 → (TEME 位置 km, TEME 速度 km/s)
REFERENCE = {
    0: (
        (7022.46529266, -1400.08296755, 0.03995155),
        (1.893841015, 6.405893759, 4.534807250),
    ),
    360: (
        (-7154.03120202, -3783.17682504, -3536.19412294),
        (4.741887409, -4.151817765, -2.093935425),
    ),
    720: (
        (-7134.59340119, 6531.68641334, 3260.27186483),
        (-4.113793027, -2.911922039, -2.557327851),
    ),
    1080: (
        (5568.53901181, 4492.06992591, 3863.87641983),
        (-4.209106476, 5.159719888, 2.744852980),
    ),
}


@pytest.fixture(scope="module")
def propagator() -> SGP4Propagator:
    return SGP4Propagator(TLE.from_lines("SGP4 TEST 00005", L1, L2))


class TestStandardCase:
    @pytest.mark.parametrize("minutes", sorted(REFERENCE))
    def test_position_error_below_1m(self, propagator, minutes):
        ref_pos, ref_vel = REFERENCE[minutes]
        state = propagator.propagate_strict(
            propagator.tle.epoch + timedelta(minutes=minutes)
        )
        error_km = np.linalg.norm(state.position_km - np.array(ref_pos))
        assert error_km < 1e-3, f"t+{minutes} min 位置误差 {error_km * 1000:.3f} m"

    @pytest.mark.parametrize("minutes", sorted(REFERENCE))
    def test_velocity_error_below_1mm_s(self, propagator, minutes):
        _, ref_vel = REFERENCE[minutes]
        state = propagator.propagate_strict(
            propagator.tle.epoch + timedelta(minutes=minutes)
        )
        error = np.linalg.norm(state.velocity_km_s - np.array(ref_vel))
        assert error < 1e-6, f"t+{minutes} min 速度误差 {error * 1e6:.3f} mm/s"

    def test_epoch_is_2000_06_27(self, propagator):
        epoch = propagator.tle.epoch
        assert (epoch.year, epoch.month, epoch.day) == (2000, 6, 27)
        assert epoch.hour == 18 and epoch.minute == 50

    def test_minutes_since_epoch_zero(self, propagator):
        assert abs(propagator.minutes_since_epoch(propagator.tle.epoch)) < 1e-9

    def test_error_code_zero(self, propagator):
        state = propagator.propagate(propagator.tle.epoch)
        assert state.ok, state.error_message
        assert state.error_code == 0
