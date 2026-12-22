# -*- coding: utf-8 -*-
"""SGP4 轨道传播（TEME 惯性系）。

M1 的第二层：输入 M1 解析出的 TLE 与 UTC 时刻，输出 TEME 位置/速度。
TEME 不是地固系：它随春分点一起进动但不随地球自转，因此同一颗卫星
在不同时刻的星下点需要 M2 通过 GMST 转到 ECEF。M1 刻意只做惯性系，
避免把坐标变换的误差混进轨道传播的验证。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Sequence

import numpy as np
from sgp4.api import SGP4_ERRORS, WGS72, Satrec, jday

from .tle import TLE

__all__ = [
    "PropagationError",
    "StateVector",
    "SGP4Propagator",
    "datetime_to_jd_fr",
]

UTC = timezone.utc


class PropagationError(RuntimeError):
    """SGP4 传播失败（错误码非 0 或输入非法）。"""


def datetime_to_jd_fr(when: datetime) -> tuple[float, float]:
    """把带时区的 UTC 时刻拆成 SGP4 需要的 ``(jd, fr)`` 双精度对。

    ``jd`` 取整（.5 结尾），``fr`` 为日内小数，二者相加即儒略日。
    拆开是为了在 2.4e6 量级的儒略日上保住微秒级精度。
    """
    if when.tzinfo is None:
        raise ValueError("时间必须带时区（建议 timezone.utc），避免隐式本地时间")
    when = when.astimezone(UTC)
    second = when.second + when.microsecond / 1e6
    jd, fr = jday(when.year, when.month, when.day, when.hour, when.minute, second)
    # sgp4 返回的 jd 可能带 .5，统一拆成整数日 + 日内小数。
    whole = float(np.floor(jd + 0.5) - 0.5)
    return whole, (jd - whole) + fr


@dataclass(frozen=True)
class StateVector:
    """单个时刻的 TEME 状态矢量。"""

    when: datetime
    position_km: np.ndarray
    velocity_km_s: np.ndarray
    error_code: int = 0
    error_message: str = ""

    @property
    def ok(self) -> bool:
        return self.error_code == 0

    @property
    def radius_km(self) -> float:
        return float(np.linalg.norm(self.position_km))

    @property
    def speed_km_s(self) -> float:
        return float(np.linalg.norm(self.velocity_km_s))

    def to_dict(self) -> dict:
        return {
            "time_utc": self.when.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "position_km": [float(x) for x in self.position_km],
            "velocity_km_s": [float(x) for x in self.velocity_km_s],
            "radius_km": self.radius_km,
            "speed_km_s": self.speed_km_s,
            "error_code": self.error_code,
            "error_message": self.error_message,
        }


class SGP4Propagator:
    """把一条 TLE 封装成可重复调用的 SGP4 传播器。

    引力模型固定 WGS72（与 CelesTrak / Spacetrack Report #3 的标准算例一致）。
    """

    def __init__(self, tle: TLE, *, gravity: int = WGS72) -> None:
        self.tle = tle
        try:
            self._satrec = Satrec.twoline2rv(tle.line1, tle.line2, gravity)
        except Exception as exc:  # pragma: no cover - sgp4 内部错误
            raise PropagationError(
                f"无法为 {tle.name or tle.norad_id} 初始化 SGP4：{exc}"
            ) from exc
        self._gravity = gravity

    @property
    def satrec(self) -> Satrec:
        return self._satrec

    def minutes_since_epoch(self, when: datetime) -> float:
        return (when.astimezone(UTC) - self.tle.epoch).total_seconds() / 60.0

    def propagate(self, when: datetime) -> StateVector:
        """传播到单个 UTC 时刻。传播失败不抛异常，由调用方检查 ``ok``。"""
        jd, fr = datetime_to_jd_fr(when)
        code, position, velocity = self._satrec.sgp4(jd, fr)
        return StateVector(
            when=when.astimezone(UTC),
            position_km=np.asarray(position, dtype=float),
            velocity_km_s=np.asarray(velocity, dtype=float),
            error_code=int(code),
            error_message=SGP4_ERRORS.get(int(code), ""),
        )

    def propagate_many(self, times: Sequence[datetime]) -> List[StateVector]:
        """向量化传播多个时刻（sgp4 的 ``sgp4_array``，避免 Python 循环开销）。"""
        if len(times) == 0:
            return []
        jd_fr = np.array([datetime_to_jd_fr(t) for t in times], dtype=float)
        jd = np.ascontiguousarray(jd_fr[:, 0])
        fr = np.ascontiguousarray(jd_fr[:, 1])
        codes, positions, velocities = self._satrec.sgp4_array(jd, fr)
        return [
            StateVector(
                when=t.astimezone(UTC),
                position_km=np.asarray(positions[i], dtype=float),
                velocity_km_s=np.asarray(velocities[i], dtype=float),
                error_code=int(codes[i]),
                error_message=SGP4_ERRORS.get(int(codes[i]), ""),
            )
            for i, t in enumerate(times)
        ]

    def propagate_strict(self, when: datetime) -> StateVector:
        state = self.propagate(when)
        if not state.ok:
            raise PropagationError(
                f"{self.tle.name or self.tle.norad_id} 在 {when.isoformat()} "
                f"传播失败（错误码 {state.error_code}）：{state.error_message}"
            )
        return state
