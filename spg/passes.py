# -*- coding: utf-8 -*-
"""过境（pass）检测与多普勒（M3 的核心）。

输入一条仰角时间序列，输出每个过境的 AOS/TCA/LOS 与最大仰角。
边界与峰值用二分/黄金分割细化，避免受采样步长限制。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, List, Sequence

import numpy as np

__all__ = ["Pass", "find_passes", "bisect_zero", "doppler_from_range_rate"]


@dataclass(frozen=True)
class Pass:
    """一次过境。"""

    aos: datetime          # 升起（仰角穿越阈值）
    tca: datetime          # 最高仰角时刻
    los: datetime          # 落下
    max_elevation_deg: float
    threshold_deg: float = 0.0

    @property
    def duration_s(self) -> float:
        return (self.los - self.aos).total_seconds()

    def to_dict(self) -> dict:
        return {
            "aos_utc": self.aos.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            "tca_utc": self.tca.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            "los_utc": self.los.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            "max_elevation_deg": round(self.max_elevation_deg, 4),
            "duration_s": round(self.duration_s, 2),
            "threshold_deg": self.threshold_deg,
        }


def _bisect_crossing(
    func: Callable[[datetime], float],
    t_lo: datetime,
    t_hi: datetime,
    f_lo: float,
    tol_s: float = 0.05,
) -> datetime:
    """在 [t_lo, t_hi] 内找 func=0，要求 f(t_lo) 与 f(t_hi) 异号。"""
    while (t_hi - t_lo).total_seconds() > tol_s:
        mid = t_lo + (t_hi - t_lo) / 2
        f_mid = func(mid)
        if (f_lo <= 0) == (f_mid <= 0):
            t_lo, f_lo = mid, f_mid
        else:
            t_hi = mid
    return t_lo + (t_hi - t_lo) / 2


def _golden_max(
    func: Callable[[datetime], float],
    t_lo: datetime,
    t_hi: datetime,
    tol_s: float = 0.05,
) -> tuple[datetime, float]:
    """黄金分割求 [t_lo, t_hi] 内 func 的最大值。"""
    inv_phi = (np.sqrt(5.0) - 1.0) / 2.0
    a, b = t_lo, t_hi
    c = b - timedelta(seconds=inv_phi * (b - a).total_seconds())
    d = a + timedelta(seconds=inv_phi * (b - a).total_seconds())
    fc, fd = func(c), func(d)
    while (b - a).total_seconds() > tol_s:
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - timedelta(seconds=inv_phi * (b - a).total_seconds())
            fc = func(c)
        else:
            a, c, fc = c, d, fd
            d = a + timedelta(seconds=inv_phi * (b - a).total_seconds())
            fd = func(d)
    mid = a + (b - a) / 2
    return mid, func(mid)


def bisect_zero(
    func: Callable[[datetime], float],
    t_lo: datetime,
    t_hi: datetime,
    tol_s: float = 0.02,
) -> datetime:
    """二分求 func=0；要求两端异号。用于以距离变化率定位 TCA。"""
    f_lo = func(t_lo)
    f_hi = func(t_hi)
    if f_lo == 0:
        return t_lo
    if f_hi == 0:
        return t_hi
    if (f_lo > 0) == (f_hi > 0):
        raise ValueError("二分区间两端同号，无法定位零点")
    while (t_hi - t_lo).total_seconds() > tol_s:
        mid = t_lo + (t_hi - t_lo) / 2
        f_mid = func(mid)
        if (f_lo > 0) == (f_mid > 0):
            t_lo, f_lo = mid, f_mid
        else:
            t_hi = mid
    return t_lo + (t_hi - t_lo) / 2


def find_passes(
    times: Sequence[datetime],
    elevations: Sequence[float],
    threshold_deg: float = 0.0,
    evaluator: Callable[[datetime], float] | None = None,
    tol_s: float = 0.05,
) -> List[Pass]:
    """从等间隔仰角序列中提取过境。

    ``evaluator`` 给出时用于细化边界与 TCA（推荐传真实的仰角函数）；
    否则用线性插值近似。
    """
    if len(times) != len(elevations):
        raise ValueError("times 与 elevations 长度不一致")
    if len(times) < 2:
        return []

    elev = np.asarray(elevations, dtype=float)
    above = elev >= threshold_deg

    def value(when: datetime) -> float:
        if evaluator is not None:
            return float(evaluator(when))
        # 线性插值兜底
        t0 = times[0]
        x = (when - t0).total_seconds()
        grid = np.array([(t - t0).total_seconds() for t in times])
        return float(np.interp(x, grid, elev))

    passes: List[Pass] = []
    i = 0
    n = len(times)
    while i < n:
        if not above[i]:
            i += 1
            continue
        start = i
        while i + 1 < n and above[i + 1]:
            i += 1
        end = i
        i += 1

        # AOS：在 [start-1, start] 之间
        if start > 0:
            f_lo = value(times[start - 1]) - threshold_deg
            aos = _bisect_crossing(
                lambda t: value(t) - threshold_deg,
                times[start - 1], times[start], f_lo, tol_s,
            )
        else:
            aos = times[0]

        # LOS：在 [end, end+1] 之间
        if end + 1 < n:
            f_lo = value(times[end]) - threshold_deg
            los = _bisect_crossing(
                lambda t: value(t) - threshold_deg,
                times[end], times[end + 1], f_lo, tol_s,
            )
        else:
            los = times[-1]

        # TCA：黄金分割
        if end > start and los > aos:
            tca, max_elev = _golden_max(value, aos, los, tol_s)
        else:
            k = start + int(np.argmax(elev[start:end + 1]))
            tca, max_elev = times[k], float(elev[k])
        passes.append(Pass(aos, tca, los, max_elev, threshold_deg))
    return passes


def doppler_from_range_rate(range_rate_km_s, freq_hz: float) -> float:
    """单程多普勒：f_d = −f·ṙ/c（接近为正）。"""
    from .geometry import C_KM_S

    return float(-freq_hz * np.asarray(range_rate_km_s) / C_KM_S)
