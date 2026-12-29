# -*- coding: utf-8 -*-
"""坐标变换与站星几何（M2 的核心）。

链路：TEME（M1 输出）→ ECEF → 站心 ENU → 仰角/方位角/斜距/径向速度。
所有输入输出单位：位置 km、速度 km/s、角度 deg、时间 UTC。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Tuple

import numpy as np

from .propagate import datetime_to_jd_fr

__all__ = [
    "WGS84_A_KM",
    "WGS84_F",
    "WGS84_E2",
    "OMEGA_EARTH",
    "C_KM_S",
    "Station",
    "Geodetic",
    "LookAngles",
    "geodetic_to_ecef",
    "ecef_to_geodetic",
    "gmst_rad",
    "gmst_rad_many",
    "teme_to_ecef",
    "enu_rotation",
    "look_angles",
    "subpoint",
    "doppler_hz",
]

UTC = timezone.utc

WGS84_A_KM = 6378.137
WGS84_F = 1.0 / 298.257223563
WGS84_E2 = WGS84_F * (2.0 - WGS84_F)
OMEGA_EARTH = 7.2921150e-5       # rad/s，地球自转角速度
C_KM_S = 299792.458

#: Default ground station: Shenzhen 22.5N, 114.0E, 10 m
DEFAULT_STATION = (22.5, 114.0, 10.0)


@dataclass(frozen=True)
class Station:
    """地面站（WGS84 大地坐标）。"""

    lat_deg: float
    lon_deg: float
    alt_m: float = 0.0
    name: str = "station"

    @classmethod
    def parse(cls, text: str, name: str = "station") -> "Station":
        """解析 ``lat,lon[,alt_m]``；东经/北纬为正。"""
        parts = [p.strip() for p in text.split(",")]
        if len(parts) < 2:
            raise ValueError(f"地面站格式应为 lat,lon[,alt_m]：{text!r}")
        lat, lon = float(parts[0]), float(parts[1])
        alt = float(parts[2]) if len(parts) > 2 else 0.0
        if not np.isfinite(alt):
            raise ValueError("站高必须是有限值")
        if not -90.0 <= lat <= 90.0:
            raise ValueError(f"纬度超出范围：{lat}")
        if not -180.0 <= lon <= 180.0:
            raise ValueError(f"经度超出范围：{lon}")
        return cls(lat, lon, alt, name)

    @property
    def ecef_km(self) -> np.ndarray:
        return geodetic_to_ecef(self.lat_deg, self.lon_deg, self.alt_m)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "lat_deg": self.lat_deg,
            "lon_deg": self.lon_deg,
            "alt_m": self.alt_m,
            "ecef_km": [float(x) for x in self.ecef_km],
        }


@dataclass(frozen=True)
class Geodetic:
    lat_deg: float
    lon_deg: float
    alt_km: float

    def to_dict(self) -> dict:
        return {
            "lat_deg": self.lat_deg,
            "lon_deg": self.lon_deg,
            "alt_km": self.alt_km,
        }


@dataclass(frozen=True)
class LookAngles:
    elevation_deg: float
    azimuth_deg: float
    range_km: float
    range_rate_km_s: float

    def to_dict(self) -> dict:
        return {
            "elevation_deg": self.elevation_deg,
            "azimuth_deg": self.azimuth_deg,
            "range_km": self.range_km,
            "range_rate_km_s": self.range_rate_km_s,
        }


def geodetic_to_ecef(lat_deg, lon_deg, alt_m=0.0) -> np.ndarray:
    """WGS84 大地坐标 → ECEF [km]。支持标量与数组。"""
    lat = np.radians(np.asarray(lat_deg, dtype=float))
    lon = np.radians(np.asarray(lon_deg, dtype=float))
    h = np.asarray(alt_m, dtype=float) / 1000.0
    sin_lat, cos_lat = np.sin(lat), np.cos(lat)
    n = WGS84_A_KM / np.sqrt(1.0 - WGS84_E2 * sin_lat ** 2)
    x = (n + h) * cos_lat * np.cos(lon)
    y = (n + h) * cos_lat * np.sin(lon)
    z = (n * (1.0 - WGS84_E2) + h) * sin_lat
    return np.stack(np.broadcast_arrays(x, y, z), axis=-1)


def ecef_to_geodetic(xyz_km) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """ECEF [km] → (lat_deg, lon_deg, alt_km)，迭代法，极点也可用。"""
    xyz = np.asarray(xyz_km, dtype=float)
    x, y, z = xyz[..., 0], xyz[..., 1], xyz[..., 2]
    lon = np.arctan2(y, x)
    p = np.hypot(x, y)
    lat = np.arctan2(z, p * (1.0 - WGS84_E2))
    alt = np.zeros_like(lat)
    for _ in range(8):
        sin_lat = np.sin(lat)
        n = WGS84_A_KM / np.sqrt(1.0 - WGS84_E2 * sin_lat ** 2)
        # 极点附近 cos(lat)≈0，改用 z 方向公式
        cos_lat = np.cos(lat)
        with np.errstate(divide="ignore", invalid="ignore"):
            alt = np.where(
                np.abs(cos_lat) > 1e-10,
                p / cos_lat - n,
                z / np.where(sin_lat == 0, 1.0, sin_lat) - n * (1.0 - WGS84_E2),
            )
        lat = np.arctan2(z, p * (1.0 - WGS84_E2 * n / (n + alt)))
    return np.degrees(lat), np.degrees(lon), alt


def _gmst_rad_from_jd(jd_ut1: np.ndarray) -> np.ndarray:
    t = (np.asarray(jd_ut1, dtype=float) - 2451545.0) / 36525.0
    sec = (
        67310.54841
        + (876600.0 * 3600.0 + 8640184.812866) * t
        + 0.093104 * t ** 2
        - 6.2e-6 * t ** 3
    )
    deg = np.mod(sec / 240.0, 360.0)
    return np.radians(deg)


def gmst_rad(when: datetime) -> float:
    """格林尼治平恒星时（IAU-82 表达式），输入 UTC 时刻，返回 [0, 2π)。"""
    if when.tzinfo is None:
        raise ValueError("时间必须带时区")
    jd, fr = datetime_to_jd_fr(when.astimezone(UTC))
    return float(_gmst_rad_from_jd(jd + fr))


def gmst_rad_many(times) -> np.ndarray:
    """批量 GMST，输入 datetime 序列，返回弧度数组。"""
    times = list(times)
    if not times:
        return np.array([])
    jd = np.array([sum(datetime_to_jd_fr(t.astimezone(UTC))) for t in times])
    return _gmst_rad_from_jd(jd)


def teme_to_ecef(r_teme_km, v_teme_km_s, when):
    """TEME → ECEF，同时把速度从惯性系转到地固系。

    v_ecef = R3(θ)·v_teme − ω×r_ecef，其中 ω×r = (−ω·y, ω·x, 0)。
    """
    # Accept both a scalar epoch and one epoch per row of a state array.
    theta = gmst_rad(when) if isinstance(when, datetime) else gmst_rad_many(when)
    c, s = np.cos(theta), np.sin(theta)
    r = np.asarray(r_teme_km, dtype=float)
    x = c * r[..., 0] + s * r[..., 1]
    y = -s * r[..., 0] + c * r[..., 1]
    z = r[..., 2]
    r_ecef = np.stack(np.broadcast_arrays(x, y, z), axis=-1)
    if v_teme_km_s is None:
        return r_ecef
    v = np.asarray(v_teme_km_s, dtype=float)
    vx = c * v[..., 0] + s * v[..., 1]
    vy = -s * v[..., 0] + c * v[..., 1]
    vz = v[..., 2]
    v_ecef = np.stack(
        np.broadcast_arrays(
            vx + OMEGA_EARTH * y,
            vy - OMEGA_EARTH * x,
            vz,
        ),
        axis=-1,
    )
    return r_ecef, v_ecef


def enu_rotation(lat_deg, lon_deg) -> np.ndarray:
    """ECEF→ENU 旋转矩阵（行向量为东、北、天）。"""
    lat = np.radians(np.asarray(lat_deg, dtype=float))
    lon = np.radians(np.asarray(lon_deg, dtype=float))
    sl, cl = np.sin(lat), np.cos(lat)
    so, co = np.sin(lon), np.cos(lon)
    return np.stack(
        [
            np.stack([-so, co, np.zeros_like(so)], axis=-1),
            np.stack([-sl * co, -sl * so, cl], axis=-1),
            np.stack([cl * co, cl * so, sl], axis=-1),
        ],
        axis=-2,
    )


def look_angles(
    r_sat_ecef_km,
    v_sat_ecef_km_s,
    station: Station,
) -> LookAngles:
    """站心仰角/方位角/斜距/径向速度（支持批量）。"""
    d = np.asarray(r_sat_ecef_km, dtype=float) - station.ecef_km
    distance = np.linalg.norm(d, axis=-1)
    rot = enu_rotation(station.lat_deg, station.lon_deg)
    enu = np.einsum("...ij,...j->...i", rot, d)
    east, north, up = enu[..., 0], enu[..., 1], enu[..., 2]
    safe = distance > 0.0
    ratio = np.divide(up, distance, out=np.zeros_like(up), where=safe)
    elevation = np.where(safe, np.degrees(np.arcsin(np.clip(ratio, -1.0, 1.0))), 90.0)
    azimuth = np.mod(np.degrees(np.arctan2(east, north)), 360.0)
    azimuth = np.where(np.isclose(azimuth, 360.0, atol=1e-9, rtol=0.0), 0.0, azimuth)
    if v_sat_ecef_km_s is None:
        range_rate = np.zeros_like(distance)
    else:
        v = np.asarray(v_sat_ecef_km_s, dtype=float)
        dot = np.sum(d * v, axis=-1)
        range_rate = np.divide(dot, distance, out=np.zeros_like(dot), where=safe)
    # A missing orbit has no direction or radial velocity. Keep it separate
    # from the finite zero-distance convention used at the station itself.
    valid = np.isfinite(distance)
    elevation = np.where(valid, elevation, np.nan)
    azimuth = np.where(valid, azimuth, np.nan)
    range_rate = np.where(valid, range_rate, np.nan)
    if np.ndim(elevation) == 0:
        return LookAngles(
            float(elevation), float(azimuth), float(distance), float(range_rate)
        )
    return LookAngles(elevation, azimuth, distance, range_rate)


def subpoint(r_ecef_km) -> Geodetic:
    """星下点（WGS84 大地坐标）。"""
    lat, lon, alt = ecef_to_geodetic(r_ecef_km)
    if np.ndim(lat) == 0:
        return Geodetic(float(lat), float(lon), float(alt))
    return Geodetic(lat, lon, alt)


def doppler_hz(range_rate_km_s, freq_hz: float) -> float:
    """单程多普勒频移：f_d = −f·(ṙ/c)。

    ṙ<0（接近）时为正频移，符合“接近时频率变高”的物理直觉。
    """
    return float(-freq_hz * np.asarray(range_rate_km_s) / C_KM_S)
