# -*- coding: utf-8 -*-
"""星座批量可见性与覆盖统计（M4 的核心）。

以“卫星组 × 时间 × 地面点”的向量化计算为核心：一次传播一个卫星块，
再对每个地面点求仰角，累计可见颗数与覆盖时间。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Sequence

import numpy as np

from .geometry import (
    enu_rotation,
    geodetic_to_ecef,
    gmst_rad_many,
)
from .propagate import SGP4Propagator, datetime_to_jd_fr
from .tle import TLE

__all__ = [
    "CoverageSummary",
    "coverage_at_points",
    "satellite_ecef_positions",
    "elevation_deg",
    "grid_points",
    "regional_means",
    "station_elevations",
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

    alt_m: np.ndarray | None = None
    elevation_histogram: np.ndarray | None = field(default=None, repr=False)
    failed_samples: int = 0

    def to_dicts(self) -> List[dict]:
        rows = []
        for i in range(len(np.atleast_1d(self.lat_deg))):
            rows.append({
                "lat_deg": round(float(self.lat_deg[i]), 4),
                "lon_deg": round(float(self.lon_deg[i]), 4),
                "alt_m": float(self.alt_m[i]) if self.alt_m is not None else 0.0,
                "visible_elevation_bins_10deg": self.elevation_histogram[i].tolist()
                if self.elevation_histogram is not None else None,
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
    if not np.all(np.isfinite([lat0, lat1, lon0, lon1, step])):
        raise ValueError("网格参数必须是有限值")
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
    jd, fr = np.array([datetime_to_jd_fr(t) for t in times]).T.copy()
    for i, record in enumerate(records):
        errors, pos, _ = SGP4Propagator(record).satrec.sgp4_array(jd, fr)
        pos[errors != 0] = np.nan
        out[i, :, 0] = c * pos[:, 0] + s * pos[:, 1]
        out[i, :, 1] = -s * pos[:, 0] + c * pos[:, 1]
        out[i, :, 2] = pos[:, 2]
    return out


def station_elevations(positions, lat, lon, alt_m):
    """Elevation at a WGS84 station for an entire satellite block."""
    return elevation_deg(positions, geodetic_to_ecef(lat, lon, alt_m),
                         enu_rotation(lat, lon)[2])


def regional_means(positions, lats, lons, alt_m=0.0, max_threshold=30):
    """Average counts by integer cutoff and point. Storage is independent of grid x time."""
    # A satellite cannot rise above the local horizon outside its geometric cap.
    # Cull with a dot product before computing distances and angles.
    result = np.zeros((max_threshold + 1, len(lats)))
    flat = positions.reshape(-1, 3)
    for i, (lat, lon) in enumerate(zip(lats, lons)):
        xyz = geodetic_to_ecef(lat, lon, alt_m)
        up = enu_rotation(lat, lon)[2]
        projected = np.einsum("ij,j->i", flat, up)
        candidates = flat[projected >= xyz @ up - 1e-9]
        el = elevation_deg(candidates, xyz, up)
        bins = np.minimum(el[el >= 0], max_threshold).astype(int)
        hist = np.bincount(bins, minlength=max_threshold + 1)
        result[:, i] = hist[::-1].cumsum()[::-1] / positions.shape[1]
    return result


def coverage_at_points(
    records: Sequence[TLE],
    times: Sequence[datetime],
    lats: Sequence[float],
    lons: Sequence[float],
    elev_min_deg: float = 0.0,
    chunk_size: int = 512,
    keep_counts: bool = True,
    *, alt_m=0.0,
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
    heights = np.broadcast_to(np.asarray(alt_m, dtype=float), lats_arr.shape)
    if lats_arr.ndim != 1 or not lats_arr.size or not np.all(np.isfinite(heights)):
        raise ValueError("Expected at least one ground point and finite heights")
    if not (np.all(np.abs(lats_arr) <= 90) and np.all(np.abs(lons_arr) <= 180)):
        raise ValueError("Ground coordinates out of range")
    if not 0 <= elev_min_deg <= 90 or chunk_size <= 0:
        raise ValueError("Require elevation in [0,90] and a positive chunk size")
    n_points = len(lats_arr)
    n_times = len(times)
    step_s = (times[1] - times[0]).total_seconds() if n_times > 1 else 60.0

    if step_s <= 0 or any(abs((b - a).total_seconds() - step_s) > 1e-6
                          for a, b in zip(times, times[1:])):
        raise ValueError("Time grid must be increasing and uniform")
    hist = np.zeros((n_points, 9), dtype=np.int64)
    failed = 0
    counts = np.zeros((n_points, n_times), dtype=np.int32)
    max_elev = np.full((n_points, n_times), -90.0)

    for start in range(0, len(records), chunk_size):
        pos = satellite_ecef_positions(records[start:start + chunk_size], times)
        failed += int(np.count_nonzero(~np.isfinite(pos[..., 0])))
        for g in range(n_points):
            elev = station_elevations(pos, lats_arr[g], lons_arr[g], heights[g])
            visible = elev >= elev_min_deg
            counts[g] += np.sum(visible, axis=0)
            # [0,10), ... [80,90] among visible satellite-epoch pairs.
            hist[g] += np.bincount(np.minimum(elev[visible].astype(int) // 10, 8), minlength=9)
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
        alt_m=heights,
        elevation_histogram=hist,
        failed_samples=failed,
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
    # Half-step boundaries: two consecutive absent samples represent two steps.
    gaps = (starts[1:] - ends[:-1] - 1) * step_s
    return float(gaps.mean()), float(gaps.max())
