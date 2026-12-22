# -*- coding: utf-8 -*-
"""M1 验证：与 Skyfield（独立时间/坐标实现，底层同为官方 SGP4）交叉对比。

文档判据：同一时刻 TEME 位置差异 < 100 m。
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest

from spg.propagate import SGP4Propagator, datetime_to_jd_fr
from spg.tle import load_tle_file

skyfield = pytest.importorskip("skyfield", reason="需要 skyfield 做交叉验证")
from skyfield.api import EarthSatellite, load  # noqa: E402


@pytest.fixture(scope="module")
def ts():
    return load.timescale()


def _skyfield_teme(ts, tle, when):
    satellite = EarthSatellite(tle.line1, tle.line2, ts=ts)
    t = ts.utc(
        when.year, when.month, when.day,
        when.hour, when.minute, when.second + when.microsecond / 1e6,
    )
    position, velocity, message = satellite._position_and_velocity_TEME_km(t)
    assert message is None, message
    return np.asarray(position, dtype=float)


class TestSkyfieldCrossCheck:
    def test_iss_six_epochs(self, ts, iss_tle):
        prop = SGP4Propagator(iss_tle)
        for minutes in (0, 10, 30, 60, 120, 360):
            when = iss_tle.epoch + timedelta(minutes=minutes)
            ours = prop.propagate_strict(when).position_km
            theirs = _skyfield_teme(ts, iss_tle, when)
            diff_km = float(np.linalg.norm(ours - theirs))
            assert diff_km < 0.1, f"t+{minutes} min 与 Skyfield 相差 {diff_km * 1000:.3f} m"

    def test_iridium_one_satellite(self, ts, tle_dir):
        record = load_tle_file(str(tle_dir / "iridium.tle"))[0]
        prop = SGP4Propagator(record)
        for minutes in (0, 45, 90):
            when = record.epoch + timedelta(minutes=minutes)
            ours = prop.propagate_strict(when).position_km
            theirs = _skyfield_teme(ts, record, when)
            assert np.linalg.norm(ours - theirs) < 0.1

    def test_jd_split_matches_reference(self):
        from datetime import datetime, timezone

        # 2026-10-27T00:00:00Z 的儒略日
        jd, fr = datetime_to_jd_fr(datetime(2026, 10, 27, tzinfo=timezone.utc))
        assert jd + fr == pytest.approx(2461340.5, abs=1e-9)
        assert fr == pytest.approx(0.0, abs=1e-9)
