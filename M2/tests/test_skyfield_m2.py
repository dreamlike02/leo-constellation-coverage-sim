# -*- coding: utf-8 -*-
"""M2 验证：与 Skyfield 对比星下点、仰角/方位角、斜距。

判据（文档 M2）：
- 星下点与 Skyfield subpoint() 误差 < 0.01°
- 仰角/方位角与 Skyfield altaz() 误差 < 0.1°
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest

from spg.geometry import Station, ecef_to_geodetic, look_angles, teme_to_ecef
from spg.propagate import SGP4Propagator
from spg.tle import load_tle_file

skyfield = pytest.importorskip("skyfield")
from skyfield.api import EarthSatellite, load, wgs84  # noqa: E402


@pytest.fixture(scope="module")
def ts():
    return load.timescale()


@pytest.fixture(scope="module")
def site():
    return wgs84.latlon(22.5, 114.0, elevation_m=10.0)


def _compare(record, ts, site, station, minutes_list):
    sat = EarthSatellite(record.line1, record.line2, ts=ts)
    prop = SGP4Propagator(record)
    out = []
    for minutes in minutes_list:
        when = record.epoch + timedelta(minutes=minutes)
        state = prop.propagate_strict(when)
        r_ecef, v_ecef = teme_to_ecef(state.position_km, state.velocity_km_s, when)
        look = look_angles(r_ecef, v_ecef, station)
        lat, lon, _alt = ecef_to_geodetic(r_ecef)
        t = ts.utc(
            when.year, when.month, when.day, when.hour, when.minute,
            when.second + when.microsecond / 1e6,
        )
        sub = sat.at(t).subpoint()
        alt, az, dist = (sat - site).at(t).altaz()
        dlon = abs((float(lon) - sub.longitude.degrees + 180.0) % 360.0 - 180.0)
        out.append({
            "minutes": minutes,
            "sub_deg": max(abs(float(lat) - sub.latitude.degrees), dlon),
            "alt_deg": abs(look.elevation_deg - alt.degrees),
            "az_deg": abs(look.azimuth_deg - az.degrees),
            "range_km": abs(look.range_km - dist.km),
        })
    return out


class TestSkyfieldM2:
    def test_iss_subpoint(self, ts, site, iss_tle, station):
        for row in _compare(iss_tle, ts, site, station, (0, 10, 30, 60, 120, 360)):
            assert row["sub_deg"] < 0.01, row

    def test_iss_altaz(self, ts, site, iss_tle, station):
        for row in _compare(iss_tle, ts, site, station, (0, 10, 30, 60, 120, 360)):
            assert row["alt_deg"] < 0.1, row
            assert row["az_deg"] < 0.1, row

    def test_iridium_subpoint_and_altaz(self, ts, site, tle_dir, station):
        record = load_tle_file(str(tle_dir / "iridium.tle"))[0]
        for row in _compare(record, ts, site, station, (0, 45, 90)):
            assert row["sub_deg"] < 0.01, row
            assert row["alt_deg"] < 0.1, row
            assert row["az_deg"] < 0.1, row

    def test_range_agrees_within_100m(self, ts, site, iss_tle, station):
        for row in _compare(iss_tle, ts, site, station, (0, 30, 60)):
            assert row["range_km"] < 0.1, row
