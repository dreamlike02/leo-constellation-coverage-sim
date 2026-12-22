# -*- coding: utf-8 -*-
"""星座批量可见性与覆盖统计（M4 的核心）。

以“卫星组 × 时间 × 地面点”的向量化计算为核心：一次传播一个卫星块，
再对每个地面点求仰角，累计可见颗数与覆盖时间。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, List, Sequence

import numpy as np

from .geometry import (
    WGS84_A_KM,
    WGS84_E2,
    ecef_to_geodetic,
    geodetic_to_ecef,
    gmst_rad_many,
)
from .propagate import SGP4Propagator
from .tle import TLE

__all__ = [
    "CoverageSummary",
    "coverage_at_points",
    "satellite_ecef_positions",
    "elevation_deg",
    "grid_points",
    "revisit_statistics",
]


@dataclass
class CoverageSummary:
    """单点/网格点的覆盖统计。"""

    lat_deg: np.ndarray
    lon_deg: np.ndarray
    coverage_fraction: np.ndarray
    mean_visible: np.ndarray
    max_visible: np.ndarray
    mean_revisit_s: np.ndarray
    max_gap_s: np.ndarray
    maxelevation_deg: np.ndarray
    counts: np.ndarray | None = field(default=None, repr=False)

    def to_dicts(self) -> List[dict]:
        rows = []
        for i in range(len(np.atleast_1d(self.lat_deg))):
            rows.append({
                "lat_deg": round(float(self.lat_deg[i]), 4),
                "lon_deg": round(float(self.lon_deg[i]), 4),
                "coverage_fraction": round(float(self.coverage_fraction[i]), 6),
                "mean_visible": round(float(self.mean_visible[i]), 3),
                "max_visible": int(self.max_visible[i]),
                "mean_revisit_s": (
                    None if np.isnan(self.mean_revisit_s[i])
                    else round(float(self.mean_revisit_s[i]), 1)
                ),
                "max_gap_s": (
                    None if np.isnan(self.max_gap_s[i])
                    else round(float(self.max_gap_s[i]), 1)
                ),
                "maxelevation_deg": round(float(self.maxelevation_deg[i]), 3),
            })
        return rows


def grid_points(
    lat0: float, lat1: float, lon0: float, lon1: float, step: float
) -> tuple[np.ndarray, np.ndarray]:
    """生成规则经纬网格（含端点），返回扁平的 lat/lon 数组。"""
    if step <= 0:
        raise ValueError("网格步长必须为正")
    lats = np.arange(min(lat0, lat1), max(lat0, lat1) + 1e-9, step)
    lons = np.arange(min(lon0, lon1), max(lon0, lon1) + 1e-9, step)
    lon_grid, lat_grid = np.meshgrid(lons, lats)
    return lat_grid.ravel(), lon_grid.ravel()


def elevation_deg(sat_ecef, station_ecef, up) -> np.ndarray:
    """(n, T, 3) 卫星 ECEF 对单点的仰角，返回 (n, T)。"""
    d = sat_ecef - station_ecef
    rng = np.linalg.norm(d, axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = np.einsum("...k,k->...", d, up) / rng
    elev = np.degrees(np.arcsin(np.clip(ratio, -1.0, 1.0)))
    # 传播失败的卫星位置为 NaN：按“不可见”处理，避免污染最大值统计
    return np.where(np.isfinite(elev), elev, -90.0)


def satellite_ecef_positions(records: Sequence[TLE], times: Sequence[datetime]) -> np.ndarray:
    """一个卫星块的 ECEF 位置，形状 (n, T, 3)。"""
    theta = gmst_rad_many(times)
    c, s = np.cos(theta), np.sin(theta)
    out = np.empty((len(records), len(times), 3), dtype=float)
    for i, record in enumerate(records):
        states = SGP4Propagator(record).propagate_many(times)
        pos = np.array([st.position_km for st in states], dtype=float)
        out[i, :, 0] = c * pos[:, 0] + s * pos[:, 1]
        out[i, :, 1] = -s * pos[:, 0] + c * pos[:, 1]
        out[i, :, 2] = pos[:, 2]
    return out


def coverage_at_points(
    records: Sequence[TLE],
    times: Sequence[datetime],
    lats: Sequence[float],
    lons: Sequence[float],
    elev_min_deg: float = 0.0,
    chunk_size: int = 512,
    keep_counts: bool = True,
) -> CoverageSummary:
    """计算一组地面点的可见颗数与覆盖指标。

    ``times`` 等间隔；返回的统计以 ``times`` 的采样为时间分辨率。
    """
    times = list(times)
    if not times:
        raise ValueError("时间序列为空")
    lats_arr = np.atleast_1d(np.asarray(lats, dtype=float))
    lons_arr = np.atleast_1d(np.asarray(lons, dtype=float))
    if lats_arr.shape != lons_arr.shape:
        raise ValueError("lat 与 lon 长度不一致")
    n_points = len(lats_arr)
    n_times = len(times)
    step_s = (times[1] - times[0]).total_seconds() if n_times > 1 else 60.0

    counts = np.zeros((n_points, n_times), dtype=np.int32)
    max_elev = np.full((n_points, n_times), -90.0)

    indices = list(range(len(records)))
    for start in range(0, len(records), chunk_size):
        chunk = [records[i] for i in indices[start:start + chunk_size]]
        pos = satellite_ecef_positions(chunk, times)
        for g in range(n_points):
            station = geodetic_to_ecef(lats_arr[g], lons_arr[g], 0.0)
            lat_r, lon_r = np.radians(lats_arr[g]), np.radians(lons_arr[g])
            up = np.array([
                np.cos(lat_r) * np.cos(lon_r),
                np.cos(lat_r) * np.sin(lon_r),
                np.sin(lat_r),
            ])
            elev = elevation_deg(pos, station, up)
            counts[g] += np.sum(elev >= elev_min_deg, axis=0)
            max_elev[g] = np.maximum(max_elev[g], elev.max(axis=0))

    coverage_fraction = np.zeros(n_points)
    mean_visible = counts.mean(axis=1)
    max_visible = counts.max(axis=1)
    mean_revisit = np.full(n_points, np.nan)
    max_gap = np.full(n_points, np.nan)
    for g in range(n_points):
        visible_any = counts[g] > 0
        coverage_fraction[g] = visible_any.mean()
        mr, mg = revisit_statistics(visible_any, step_s)
        mean_revisit[g] = mr
        max_gap[g] = mg

    return CoverageSummary(
        lat_deg=lats_arr,
        lon_deg=lons_arr,
        coverage_fraction=coverage_fraction,
        mean_visible=mean_visible,
        max_visible=max_visible,
        mean_revisit_s=mean_revisit,
        max_gap_s=max_gap,
        maxelevation_deg=max_elev.max(axis=1),
        counts=counts if keep_counts else None,
    )


def revisit_statistics(visible_any: np.ndarray, step_s: float) -> tuple[float, float]:
    """由“是否至少可见一颗”的布尔序列计算平均/最大重访间隔。

    重访间隔定义为：上一次可见结束到下一次可见开始之间的时间。
    完全没有可见时段时返回 (nan, nan)；只有一个可见段时返回 (nan, nan)。
    """
    visible = np.asarray(visible_any, dtype=bool)
    if not visible.any():
        return float("nan"), float("nan")
    edges = np.diff(np.concatenate(([0], visible.astype(np.int8), [0])))
    starts = np.flatnonzero(edges == 1)
    ends = np.flatnonzero(edges == -1) - 1
    if len(starts) < 2:
        return float("nan"), float("nan")
    gaps = (starts[1:] - ends[:-1]) * step_s
    return float(gaps.mean()), float(gaps.max())
