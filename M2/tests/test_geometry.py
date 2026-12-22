# -*- coding: utf-8 -*-
"""M2 单元测试：坐标变换、GMST、站心几何、多普勒符号。"""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pytest

from spg.geometry import (
    C_KM_S,
    Station,
    doppler_hz,
    ecef_to_geodetic,
    enu_rotation,
    geodetic_to_ecef,
    gmst_rad,
    look_angles,
    teme_to_ecef,
)

UTC = timezone.utc


class TestGeodetic:
    @pytest.mark.parametrize(
        "lat,lon,alt",
        [
            (22.5, 114.0, 10.0),
            (0.0, 0.0, 0.0),
            (51.6, -0.1, 120.0),
            (-33.9, 151.2, 58.0),
            (89.9, 179.9, 0.0),
            (-89.9, -179.9, 3000.0),
        ],
    )
    def test_roundtrip(self, lat, lon, alt):
        xyz = geodetic_to_ecef(lat, lon, alt)
        rlat, rlon, ralt = ecef_to_geodetic(xyz)
        assert float(rlat) == pytest.approx(lat, abs=1e-9)
        assert float(rlon) == pytest.approx(lon, abs=1e-9)
        assert float(ralt) * 1000 == pytest.approx(alt, abs=1e-6)

    def test_pole(self):
        xyz = geodetic_to_ecef(90.0, 0.0, 0.0)
        lat, lon, alt = ecef_to_geodetic(xyz)
        assert float(lat) == pytest.approx(90.0, abs=1e-9)
        assert float(alt) == pytest.approx(0.0, abs=1e-6)

    def test_station_ecef_magnitude(self, station):
        r = station.ecef_km
        # 22.5°N 处地心距约 6376 km（WGS84 扁率使极半径小于赤道半径）
        assert 6300.0 < np.linalg.norm(r) < 6400.0


class TestGMST:
    def test_j2000_value(self):
        # J2000.0 (2000-01-01 12:00 UTC) GMST = 280.4606184 deg
        deg = np.degrees(gmst_rad(datetime(2000, 1, 1, 12, tzinfo=UTC)))
        assert deg == pytest.approx(280.4606184, abs=1e-4)

    def test_range(self):
        for hour in range(24):
            value = gmst_rad(datetime(2026, 10, 27, hour, tzinfo=UTC))
            assert 0.0 <= value < 2 * np.pi

    def test_advances_about_360_per_sidereal_day(self):
        a = gmst_rad(datetime(2026, 10, 27, 0, tzinfo=UTC))
        b = gmst_rad(datetime(2026, 10, 28, 0, tzinfo=UTC))
        delta = (b - a) % (2 * np.pi)
        assert np.degrees(delta) == pytest.approx(0.9856, abs=0.01)  # 360/365.25


class TestENU:
    def test_station_maps_to_zero(self, station):
        rot = enu_rotation(station.lat_deg, station.lon_deg)
        enu = rot @ np.zeros(3)
        assert np.allclose(enu, 0.0)

    def test_zenith_and_horizon(self, station):
        rot = enu_rotation(station.lat_deg, station.lon_deg)
        up = rot.T @ np.array([0.0, 0.0, 1.0])
        east = rot.T @ np.array([1.0, 0.0, 0.0])

        zenith = look_angles(station.ecef_km + up * 500.0, None, station)
        assert zenith.elevation_deg == pytest.approx(90.0, abs=1e-6)
        assert zenith.range_km == pytest.approx(500.0, abs=1e-9)

        horizon = look_angles(station.ecef_km + east * 500.0, None, station)
        assert horizon.elevation_deg == pytest.approx(0.0, abs=1e-6)
        assert horizon.azimuth_deg == pytest.approx(90.0, abs=1e-6)

    def test_azimuth_quadrants(self, station):
        rot = enu_rotation(station.lat_deg, station.lon_deg)
        cases = {
            (0, 1): 0.0,    # north
            (1, 0): 90.0,   # east
            (0, -1): 180.0, # south
            (-1, 0): 270.0, # west
        }
        for (e, n), expected in cases.items():
            d = rot.T @ np.array([e * 1000.0, n * 1000.0, 0.0], dtype=float)
            look = look_angles(station.ecef_km + d, None, station)
            assert look.azimuth_deg == pytest.approx(expected, abs=1e-9)


class TestDoppler:
    def test_sign_convention(self):
        # 接近（径向速度为负）→ 正频移
        assert doppler_hz(-1.0, 1.6e9) > 0
        assert doppler_hz(+1.0, 1.6e9) < 0

    def test_magnitude(self):
        # 1 km/s 在 1.6 GHz 上约 5.336 kHz
        assert doppler_hz(-1.0, 1.6e9) == pytest.approx(1.6e9 / C_KM_S, rel=1e-12)

    def test_zero(self):
        assert doppler_hz(0.0, 12e9) == 0.0


class TestTEME2ECEF:
    def test_rotation_preserves_radius(self, iss_tle):
        from spg.propagate import SGP4Propagator

        state = SGP4Propagator(iss_tle).propagate(
            datetime(2026, 10, 27, tzinfo=UTC)
        )
        r_ecef, v_ecef = teme_to_ecef(
            state.position_km, state.velocity_km_s,
            datetime(2026, 10, 27, tzinfo=UTC),
        )
        assert np.linalg.norm(r_ecef) == pytest.approx(state.radius_km, rel=1e-12)
        assert np.linalg.norm(v_ecef) < np.linalg.norm(state.velocity_km_s)

    def test_station_parse(self):
        s = Station.parse("22.5,114.0,10")
        assert (s.lat_deg, s.lon_deg, s.alt_m) == (22.5, 114.0, 10.0)
        with pytest.raises(ValueError):
            Station.parse("200,0")
        with pytest.raises(ValueError):
            Station.parse("bad")
