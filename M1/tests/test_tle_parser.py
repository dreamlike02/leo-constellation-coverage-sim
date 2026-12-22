# -*- coding: utf-8 -*-
"""M1 单元测试：TLE 字段、校验和、历元时间系统。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from spg.tle import (
    TLE,
    TLEError,
    load_tle_file,
    parse_implied_decimal,
    parse_tle_epoch,
    parse_tle_text,
    tle_checksum,
)

UTC = timezone.utc

ISS_L1 = "1 25544U 98067A   26299.20906838  .00006121  00000+0  11890-3 0  9995"
ISS_L2 = "2 25544  51.6337  11.7282 0006920 310.9581  49.0809 15.49059765592065"


def with_checksum(line: str) -> str:
    """把前 68 列重算校验和后拼成完整 69 列。"""
    body = line[:68].ljust(68)
    return body + str(tle_checksum(body))


class TestChecksum:
    def test_valid(self):
        assert tle_checksum(ISS_L1) == 5
        assert tle_checksum(ISS_L2) == 5

    def test_digit_change_breaks_checksum(self):
        broken = ISS_L1[:20] + "8" + ISS_L1[21:]
        assert tle_checksum(broken) != 5

    def test_minus_counts_as_one(self):
        line = "1 00005U 58002B   00179.78495062  .00000023  00000-0  28098-4 0  4753"
        # 手工规则：数字求和 + 每个 '-' 记 1，再模 10
        total = sum(int(c) for c in line[:68] if c.isdigit()) + line[:68].count("-")
        assert tle_checksum(line) == total % 10

    def test_short_line_rejected(self):
        with pytest.raises(TLEError):
            tle_checksum("1 25544")


class TestEpoch:
    def test_iss_epoch(self):
        dt, year, doy = parse_tle_epoch("26299.20906838")
        assert year == 2026
        assert doy == pytest.approx(299.20906838)
        expected = datetime(2026, 10, 26, 5, 1, 3, 508032, tzinfo=UTC)
        assert abs((dt - expected).total_seconds()) < 1e-3

    @pytest.mark.parametrize(
        "yy,expected_year",
        [("57", 1957), ("99", 1999), ("00", 2000), ("56", 2056), ("26", 2026)],
    )
    def test_two_digit_year_pivot(self, yy, expected_year):
        field = f"{yy}001.00000000"
        dt, year, _ = parse_tle_epoch(field)
        assert year == expected_year
        assert dt.year == expected_year
        assert dt.month == 1 and dt.day == 1

    def test_leap_year_day_366(self):
        dt, _, _ = parse_tle_epoch("24366.5")
        assert dt == datetime(2024, 12, 31, 12, 0, 0, tzinfo=UTC)

    def test_invalid_epoch(self):
        with pytest.raises(TLEError):
            parse_tle_epoch("26ABC.1")
        with pytest.raises(TLEError):
            parse_tle_epoch("26000.5")


class TestImpliedDecimal:
    @pytest.mark.parametrize(
        "field,expected",
        [
            (" 28098-4", 2.8098e-5),
            ("-11606-4", -1.1606e-5),
            (" 00000+0", 0.0),
            (" 00000-0", 0.0),
            (" 12345+2", 12.345),
        ],
    )
    def test_values(self, field, expected):
        assert parse_implied_decimal(field) == pytest.approx(expected, rel=1e-12)

    def test_invalid(self):
        with pytest.raises(TLEError):
            parse_implied_decimal("12.3")


class TestRecord:
    def test_iss_fields(self, iss_tle):
        r = iss_tle
        assert isinstance(r, TLE)
        assert r.name == "ISS (ZARYA)"
        assert r.norad_id == 25544
        assert r.classification == "U"
        assert r.intl_designator == "98067A"
        assert r.inclination_deg == pytest.approx(51.6337)
        assert r.raan_deg == pytest.approx(11.7282)
        assert r.eccentricity == pytest.approx(0.0006920)
        assert r.arg_perigee_deg == pytest.approx(310.9581)
        assert r.mean_anomaly_deg == pytest.approx(49.0809)
        assert r.mean_motion_rev_per_day == pytest.approx(15.49059765)
        assert r.bstar == pytest.approx(1.1890e-4)
        assert r.period_minutes == pytest.approx(1440 / 15.49059765)
        assert r.epoch.year == 2026

    def test_period_formula(self, iss_tle):
        assert iss_tle.period_minutes == pytest.approx(
            1440.0 / iss_tle.mean_motion_rev_per_day, rel=1e-12
        )

    def test_dict_roundtrip(self, iss_tle):
        d = iss_tle.to_dict()
        for key in ("norad_id", "epoch_utc", "period_minutes", "inclination_deg"):
            assert key in d
        assert d["epoch_utc"].endswith("Z")


class TestParsingText:
    def test_3le(self):
        records = parse_tle_text(f"ISS (ZARYA)\n{ISS_L1}\n{ISS_L2}\n")
        assert len(records) == 1
        assert records[0].name == "ISS (ZARYA)"

    def test_2le_without_name(self):
        records = parse_tle_text(f"{ISS_L1}\n{ISS_L2}\n")
        assert records[0].name == ""

    def test_crlf_bom_comments(self):
        text = "\ufeff# sample\r\nISS (ZARYA)\r\n" + ISS_L1 + "\r\n" + ISS_L2 + "\r\n\r\n"
        records = parse_tle_text(text)
        assert len(records) == 1
        assert records[0].norad_id == 25544

    def test_multiple_records(self, tle_dir):
        records = load_tle_file(str(tle_dir / "iridium.tle"))
        assert len(records) > 1
        assert len({r.norad_id for r in records}) == len(records)

    def test_missing_second_line(self):
        with pytest.raises(TLEError, match="缺少第 2 行"):
            parse_tle_text(ISS_L1)

    def test_orphan_second_line(self):
        with pytest.raises(TLEError, match="孤立"):
            parse_tle_text(ISS_L2)

    def test_bad_checksum(self):
        broken = ISS_L1[:68] + "0"
        with pytest.raises(TLEError, match="校验和"):
            parse_tle_text(broken + "\n" + ISS_L2)

    def test_mismatched_norad(self):
        other_l1 = with_checksum(ISS_L1[:2] + "25545" + ISS_L1[7:])
        with pytest.raises(TLEError, match="NORAD"):
            parse_tle_text(other_l1 + "\n" + ISS_L2)

    def test_truncated_line(self):
        with pytest.raises(TLEError, match="长度"):
            parse_tle_text(ISS_L1[:60] + "\n" + ISS_L2)

    def test_trailing_name_only(self):
        with pytest.raises(TLEError):
            parse_tle_text("JUST A NAME\n")

    def test_strict_false_skips_checksum(self):
        broken = ISS_L1[:68] + "0"
        records = parse_tle_text(broken + "\n" + ISS_L2, strict=False)
        assert records[0].norad_id == 25544
