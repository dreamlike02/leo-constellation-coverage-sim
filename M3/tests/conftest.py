# -*- coding: utf-8 -*-
"""M3 测试夹具。"""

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
