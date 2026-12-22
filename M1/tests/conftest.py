# -*- coding: utf-8 -*-
"""M1 测试夹具。项目级 sys.path 处理见仓库根目录的 ``conftest.py``。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def project_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def tle_dir(project_root: Path) -> Path:
    return project_root / "data" / "tle"


@pytest.fixture(scope="session")
def iss_tle(tle_dir: Path):
    from spg.tle import load_tle_file

    records = load_tle_file(str(tle_dir / "iss.tle"))
    assert len(records) == 1
    return records[0]
