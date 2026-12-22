# -*- coding: utf-8 -*-
"""M2 端到端测试：命令行输出、地面站参数、错误码。"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "M2" / "m2_geometry.py"


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    paths = [str(ROOT), str(ROOT / ".pylibs")]
    if env.get("PYTHONPATH"):
        paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
    )


class TestM2Cli:
    def test_iss_json(self, tmp_path):
        out = tmp_path / "m2.json"
        result = run_cli(
            "-f", str(ROOT / "data/tle/iss.tle"),
            "--at", "2026-10-27T00:00:00Z",
            "--station", "22.5,114.0,10",
            "--freq", "1.6e9",
            "--json", str(out),
        )
        assert result.returncode == 0, result.stderr
        payload = json.loads(out.read_text(encoding="utf-8"))
        assert payload["module"] == "M2"
        assert payload["station"]["lat_deg"] == pytest.approx(22.5)
        sat = payload["satellites"][0]
        assert sat["norad_id"] == 25544
        assert -90 <= sat["elevation_deg"] <= 90
        assert 0 <= sat["azimuth_deg"] < 360
        assert sat["range_km"] > 400
        assert sat["doppler_hz"] is not None

    def test_csv(self, tmp_path):
        out = tmp_path / "m2.csv"
        result = run_cli(
            "-f", str(ROOT / "data/tle/iss.tle"), "--at", "now",
            "--csv", str(out), "-q",
        )
        assert result.returncode == 0, result.stderr
        with open(out, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert len(rows) == 1
        assert float(rows[0]["range_km"]) > 0

    def test_limit(self, tmp_path):
        out = tmp_path / "m2.json"
        result = run_cli(
            "-c", "iridium", "--at", "2026-10-27T00:00:00Z",
            "--limit", "3", "--json", str(out), "-q",
        )
        assert result.returncode == 0, result.stderr
        assert json.loads(out.read_text(encoding="utf-8"))["count"] == 3

    def test_bad_station(self):
        result = run_cli("-f", "data/tle/iss.tle", "--station", "200,0")
        assert result.returncode == 2
        assert "纬度" in result.stderr or "参数" in result.stderr

    def test_missing_file(self):
        result = run_cli("-f", "no_such.tle")
        assert result.returncode == 3

    def test_requires_source(self):
        assert run_cli().returncode == 2
