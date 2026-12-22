# -*- coding: utf-8 -*-
"""M1 单元测试：星座定义、缓存加载与元数据一致性（不联网）。"""

from __future__ import annotations

import pytest

from spg.catalogue import (
    CONSTELLATIONS,
    CatalogError,
    load_constellation,
    read_meta,
    resolve_constellation,
)


class TestResolve:
    @pytest.mark.parametrize(
        "name,key",
        [
            ("iridium", "iridium"),
            ("IRIDIUM", "iridium"),
            ("iridium-NEXT", "iridium"),
            ("starlink", "starlink"),
            ("StarLink", "starlink"),
            ("oneweb", "oneweb"),
            ("one-web", "oneweb"),
            ("oneweb.tle", "oneweb"),
        ],
    )
    def test_aliases(self, name, key):
        assert resolve_constellation(name).key == key

    def test_unknown(self):
        with pytest.raises(CatalogError, match="未知星座"):
            resolve_constellation("galileo")

    def test_urls(self):
        assert "GROUP=iridium-NEXT" in CONSTELLATIONS["iridium"].url
        assert "GROUP=starlink" in CONSTELLATIONS["starlink"].url
        assert "FORMAT=TLE" in CONSTELLATIONS["oneweb"].url


class TestOfflineLoad:
    @pytest.mark.parametrize("key", ["iridium", "oneweb", "starlink"])
    def test_load_from_cache(self, key, tle_dir):
        records = load_constellation(key, directory=tle_dir, offline=True)
        assert len(records) == read_meta(tle_dir)[key]["count"]

    def test_missing_cache_offline(self, tmp_path):
        with pytest.raises(CatalogError, match="离线"):
            load_constellation("iridium", directory=tmp_path, offline=True)

    def test_meta_fields(self, tle_dir):
        meta = read_meta(tle_dir)
        for key in ("iridium", "oneweb", "starlink"):
            entry = meta[key]
            for field in ("source_url", "fetched_at_utc", "count", "epoch_min_utc"):
                assert field in entry
            assert entry["count"] > 0


def test_rate_limit_message_is_actionable():
    from spg.catalogue import _explain_http_error

    msg = _explain_http_error(
        "GP data has not updated since your last successful download of "
        "GROUP=starlink.\nData is updated once every 2 hours."
    )
    assert "2 小时" in msg
    assert "本地 TLE 缓存" in msg


def test_group_not_found_message():
    from spg.catalogue import _explain_http_error

    msg = _explain_http_error('Invalid query: "GROUP=iridium" (GROUP=iridium not found)')
    assert "分组名可能已变更" in msg
