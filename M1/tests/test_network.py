# -*- coding: utf-8 -*-
"""M1 联网测试（默认跳过）。

运行方式::

    set RUN_NETWORK_TESTS=1
    python -m pytest tests/test_network.py -v

注意：CelesTrak 对同一分组有“2 小时一次”的下载限流，
频繁运行本文件会被服务器拒绝（403），属预期行为。
"""

from __future__ import annotations

import os

import pytest

from spg.catalogue import fetch_constellation, read_meta

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        os.environ.get("RUN_NETWORK_TESTS") != "1",
        reason="联网测试，需显式设置 RUN_NETWORK_TESTS=1",
    ),
]


@pytest.mark.parametrize("key", ["iridium", "oneweb", "starlink"])
def test_live_download_has_at_least_cached_count(key, tle_dir, tmp_path):
    """下载结果应覆盖随项目提交的样本规模（星座只会增加、不会减少）。"""
    records = fetch_constellation(key, directory=tmp_path)
    cached = read_meta(tle_dir)[key]["count"]
    assert len(records) >= int(cached * 0.95)
    assert all(r.period_minutes > 80 for r in records)
