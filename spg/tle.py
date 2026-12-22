# -*- coding: utf-8 -*-
"""TLE（Two-Line Element）解析。

M1 的第一层：把 CelesTrak 下发的两行根数变成带单位、带时间系统的结构化数据。
本模块不依赖 sgp4 库，便于单独测试与复用（M3/M4 也会读取 TLE）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List

__all__ = [
    "TLEError",
    "TLE",
    "tle_checksum",
    "parse_tle_epoch",
    "parse_implied_decimal",
    "parse_tle_text",
    "load_tle_file",
]

UTC = timezone.utc

#: TLE 行固定 69 列，最后一位是模 10 校验和。
TLE_LINE_LENGTH = 69

#: SGP4 惯例：两位年份 57–99 → 1957–1999，00–56 → 2000–2056。
_YEAR_PIVOT = 57


class TLEError(ValueError):
    """TLE 格式、校验和或字段解析错误。"""


def tle_checksum(line: str) -> int:
    """计算 TLE 行前 68 列的模 10 校验和。

    规则：数字按其值累加，负号按 1 累加，字母、空格、小数点、正号按 0 计。
    """
    if len(line) < TLE_LINE_LENGTH - 1:
        raise TLEError(
            f"TLE 行长度不足：{len(line)} < {TLE_LINE_LENGTH - 1}（列）"
        )
    total = 0
    for ch in line[: TLE_LINE_LENGTH - 1]:
        if ch.isdigit():
            total += int(ch)
        elif ch == "-":
            total += 1
    return total % 10


def parse_tle_epoch(field: str) -> tuple[datetime, int, float]:
    """解析 TLE 历元字段 ``YYDDD.DDDDDDDD``。

    返回 ``(UTC datetime, 完整年份, 年内小数日)``。
    DDD 为 1 月 1 日起算的日内序号（1.0 = 1 月 1 日 00:00 UTC）。
    时间系统：TLE 历元使用 UTC（无闰秒），精度约 1e-8 天 ≈ 0.86 ms。
    """
    field = field.strip()
    if len(field) < 5 or not field[:2].isdigit():
        raise TLEError(f"历元字段非法：{field!r}")
    yy = int(field[:2])
    try:
        day_of_year = float(field[2:])
    except ValueError as exc:
        raise TLEError(f"历元字段非法：{field!r}") from exc
    year = 2000 + yy if yy < _YEAR_PIVOT else 1900 + yy
    if not (1.0 <= day_of_year < 367.0):
        raise TLEError(f"历元年内日超出范围：{day_of_year!r}")
    # 用 1 月 1 日 + (DDD - 1) 天，避免自己处理闰年。
    base = datetime(year, 1, 1, tzinfo=UTC)
    return base + timedelta(days=day_of_year - 1.0), year, day_of_year


def parse_implied_decimal(field: str) -> float:
    """解析 TLE 的“隐含小数点 + 尾数指数”字段（如 `` 28098-4``）。

    表示 ``0.28098e-4``；空字段或全零返回 0.0。
    """
    text = field.strip()
    if not text:
        return 0.0
    import re

    m = re.fullmatch(r"([+-]?)(\d+)([+-]\d+)", text)
    if not m:
        raise TLEError(f"隐含小数数字段非法：{field!r}")
    sign, digits, exponent = m.groups()
    value = float(f"0.{digits}") * (10.0 ** int(exponent))
    return -value if sign == "-" else value


def _parse_float(field: str, name: str) -> float:
    try:
        return float(field)
    except ValueError as exc:
        raise TLEError(f"{name} 字段非法：{field!r}") from exc


def _parse_int(field: str, name: str) -> int:
    try:
        return int(field)
    except ValueError as exc:
        raise TLEError(f"{name} 字段非法：{field!r}") from exc


@dataclass(frozen=True)
class TLE:
    """一条两行根数及其解析结果（长度 km、角度 deg、时间 UTC）。"""

    name: str
    norad_id: int
    classification: str
    intl_designator: str
    epoch: datetime
    epoch_year: int
    epoch_day: float
    mean_motion_dot: float          # rev/day^2（TLE 中已除以 2）
    mean_motion_ddot: float         # rev/day^3（隐含小数点）
    bstar: float                    # 1/earth radii
    ephemeris_type: int
    element_set_number: int
    inclination_deg: float
    raan_deg: float
    eccentricity: float             # 无量纲，0–1
    arg_perigee_deg: float
    mean_anomaly_deg: float
    mean_motion_rev_per_day: float
    rev_number: int
    line1: str
    line2: str

    # ---- 派生量 -------------------------------------------------------
    @property
    def period_minutes(self) -> float:
        """由平运动推算的轨道周期 [min]：``1440 / n``。

        注意：这是 TLE 的 Kozai 平运动对应的周期，与 SGP4 积分出的
        瞬时周期相差约 0.1% 量级，M1 的 <1% 判据即以此为基准。
        """
        if self.mean_motion_rev_per_day <= 0:
            raise TLEError("平运动必须为正，无法推算周期")
        return 1440.0 / self.mean_motion_rev_per_day

    @property
    def epoch_iso(self) -> str:
        return self.epoch.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    @classmethod
    def from_lines(
        cls, name: str, line1: str, line2: str, *, strict: bool = True
    ) -> "TLE":
        """从两行文本构造 TLE；``strict=True`` 时校验长度与校验和。"""
        line1 = line1.rstrip("\r\n")
        line2 = line2.rstrip("\r\n")
        if strict:
            for label, line in (("第 1 行", line1), ("第 2 行", line2)):
                if len(line) != TLE_LINE_LENGTH:
                    raise TLEError(
                        f"{label}长度应为 {TLE_LINE_LENGTH} 列，实际 {len(line)} 列：{line!r}"
                    )
                expected = tle_checksum(line)
                actual = _parse_int(line[68], f"{label}校验和")
                if expected != actual:
                    raise TLEError(
                        f"{label}校验和错误：应为 {expected}，实际 {actual}：{line!r}"
                    )
        if not line1.startswith("1 ") or not line2.startswith("2 "):
            raise TLEError("TLE 行必须以 '1 ' 和 '2 ' 开头")
        if line1[2:7] != line2[2:7]:
            raise TLEError(
                f"两行 NORAD 编号不一致：{line1[2:7]!r} vs {line2[2:7]!r}"
            )

        epoch, year, day = parse_tle_epoch(line1[18:32])
        return cls(
            name=name.strip(),
            norad_id=_parse_int(line1[2:7], "NORAD 编号"),
            classification=line1[7].strip() or "U",
            intl_designator=line1[9:17].strip(),
            epoch=epoch,
            epoch_year=year,
            epoch_day=day,
            mean_motion_dot=_parse_float(line1[33:43], "平运动一阶导数"),
            mean_motion_ddot=parse_implied_decimal(line1[44:52]),
            bstar=parse_implied_decimal(line1[53:61]),
            ephemeris_type=_parse_int(line1[62], "星历类型"),
            element_set_number=_parse_int(line1[64:68], "根数序号"),
            inclination_deg=_parse_float(line2[8:16], "倾角"),
            raan_deg=_parse_float(line2[17:25], "升交点赤经"),
            eccentricity=float(f"0.{line2[26:33].strip()}"),
            arg_perigee_deg=_parse_float(line2[34:42], "近地点幅角"),
            mean_anomaly_deg=_parse_float(line2[43:51], "平近点角"),
            mean_motion_rev_per_day=_parse_float(line2[52:63], "平运动"),
            rev_number=_parse_int(line2[63:68], "圈次"),
            line1=line1,
            line2=line2,
        )

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "norad_id": self.norad_id,
            "classification": self.classification,
            "intl_designator": self.intl_designator,
            "epoch_utc": self.epoch_iso,
            "epoch_year": self.epoch_year,
            "epoch_day": self.epoch_day,
            "inclination_deg": self.inclination_deg,
            "raan_deg": self.raan_deg,
            "eccentricity": self.eccentricity,
            "arg_perigee_deg": self.arg_perigee_deg,
            "mean_anomaly_deg": self.mean_anomaly_deg,
            "mean_motion_rev_per_day": self.mean_motion_rev_per_day,
            "period_minutes": self.period_minutes,
            "bstar": self.bstar,
            "mean_motion_dot": self.mean_motion_dot,
            "mean_motion_ddot": self.mean_motion_ddot,
            "element_set_number": self.element_set_number,
            "rev_number": self.rev_number,
        }


def parse_tle_text(text: str, *, strict: bool = True) -> List[TLE]:
    """解析 2LE / 3LE 文本（支持空行、``#`` 注释、CRLF、BOM）。

    3LE 的命名行可省略；若缺少命名行，``name`` 为空字符串。
    """
    if not isinstance(text, str):
        raise TypeError("parse_tle_text 只接受 str")
    text = text.lstrip("\ufeff")
    raw_lines = [ln.rstrip("\r") for ln in text.splitlines()]
    lines = [
        ln for ln in raw_lines if ln.strip() and not ln.lstrip().startswith("#")
    ]
    records: List[TLE] = []
    pending_name: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("1 "):
            if i + 1 >= len(lines) or not lines[i + 1].startswith("2 "):
                raise TLEError(
                    f"第 {len(records) + 1} 条记录缺少第 2 行（1 行后不是 2 行）"
                )
            records.append(
                TLE.from_lines(pending_name or "", line, lines[i + 1], strict=strict)
            )
            pending_name = None
            i += 2
        elif line.startswith("2 "):
            raise TLEError(f"第 {len(records) + 1} 条记录出现孤立的第 2 行")
        else:
            pending_name = line
            i += 1
    if pending_name is not None and strict:
        raise TLEError(f"末尾命名行 {pending_name!r} 后没有对应的 TLE 数据行")
    return records


def load_tle_file(path: str, *, strict: bool = True) -> List[TLE]:
    """读取 TLE 文件（UTF-8/ASCII）。"""
    with open(path, "r", encoding="utf-8-sig", errors="strict") as fh:
        return parse_tle_text(fh.read(), strict=strict)
