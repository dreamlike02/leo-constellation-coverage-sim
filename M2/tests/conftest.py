# -*- coding: utf-8 -*-
"""M2 测试夹具。"""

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

    return load_tle_file(str(tle_dir / "iss.tle"))[0]


@pytest.fixture(scope="session")
def station():
    from spg.geometry import Station

    return Station(22.5, 114.0, 10.0, name="Shenzhen")
