# -*- coding: utf-8 -*-
"""M1 验证：三星座样本的规模与轨道周期（文档判据 <1%）。"""

from __future__ import annotations

import statistics

import pytest

from spg.catalogue import CONSTELLATIONS, read_meta
from spg.tle import load_tle_file

DOC_PERIOD = {
    "iridium": 101.0,   # 文档 3.1 节：Iridium ≈ 101 min
    "oneweb": 109.3,    # 文档 3.1 节：OneWeb ≈ 109 min
    "starlink": 94.0,   # 文档附录 B.4：主力轨道 ≈ 93~95 min
}


@pytest.fixture(scope="module")
def samples(tle_dir):
    return {
        key: load_tle_file(str(tle_dir / f"{key}.tle"))
        for key in ("iridium", "oneweb", "starlink")
    }


class TestCounts:
    def test_counts_match_metadata(self, samples, tle_dir):
        meta = read_meta(tle_dir)
        for key, records in samples.items():
            assert meta[key]["count"] == len(records)
            assert len(records) > 0

    def test_no_duplicate_norad(self, samples):
        for key, records in samples.items():
            ids = [r.norad_id for r in records]
            assert len(ids) == len(set(ids)), f"{key} 存在重复 NORAD 编号"

    def test_names_consistent(self, samples):
        prefixes = {"iridium": "IRIDIUM", "oneweb": "ONEWEB", "starlink": "STARLINK"}
        for key, records in samples.items():
            bad = [r.name for r in records if not r.name.upper().startswith(prefixes[key])]
            assert not bad, f"{key} 有 {len(bad)} 条名称不符：{bad[:3]}"


class TestPeriod:
    @pytest.mark.parametrize("key", ["iridium", "oneweb", "starlink"])
    def test_median_period_within_1pct(self, samples, key):
        periods = [r.period_minutes for r in samples[key]]
        median = statistics.median(periods)
        doc = DOC_PERIOD[key]
        error = abs(median - doc) / doc
        assert error < 0.01, (
            f"{key} 中位周期 {median:.3f} min 与文档 {doc} min 偏差 {error:.2%}"
        )

    @pytest.mark.parametrize("key", ["iridium", "oneweb", "starlink"])
    def test_all_periods_physical(self, samples, key):
        for r in samples[key]:
            assert 80.0 < r.period_minutes < 130.0, f"{r.name} 周期异常"

    def test_period_from_mean_motion_definition(self, samples):
        for records in samples.values():
            for r in records[:20]:
                assert r.period_minutes == pytest.approx(
                    1440.0 / r.mean_motion_rev_per_day
                )


class TestConstellationDefinition:
    def test_iridium_group_is_next(self):
        # CelesTrak 2026-10 起 GROUP=iridium 返回 not found，必须用 iridium-NEXT
        assert CONSTELLATIONS["iridium"].group == "iridium-NEXT"

    def test_epochs_recent(self, samples, tle_dir):
        from datetime import datetime, timezone

        meta = read_meta(tle_dir)
        for key, records in samples.items():
            fetched = datetime.strptime(
                meta[key]["fetched_at_utc"], "%Y-%m-%dT%H:%M:%SZ"
            ).replace(tzinfo=timezone.utc)
            for r in records:
                age = abs((fetched - r.epoch).total_seconds()) / 86400.0
                assert age < 30.0, f"{key} {r.name} 历元偏离下载时间 {age:.1f} 天"
