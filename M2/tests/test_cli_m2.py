# -*- coding: utf-8 -*-
"""M2 端到端测试：命令行输出、地面站参数、错误码。"""

from __future__ import annotations

import csv
import json
import math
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

    def test_mixed_batch_keeps_errors_and_exports_station_vectors(self, tmp_path):
        path = ROOT / "data/tle/starlink.tle"
        src = path.read_text(encoding="utf-8").splitlines()
        i = next(j for j, line in enumerate(src) if line.startswith("1 48582"))
        mixed = tmp_path / "mixed.tle"
        mixed.write_text("\n".join(src[:3] + src[i-1:i+2]) + "\n", encoding="utf-8")
        out, table = tmp_path / "m2.json", tmp_path / "m2.csv"
        result = run_cli("-f", str(mixed), "--at", "2026-10-27T11:36:21.197664Z",
                         "--json", str(out), "--csv", str(table))
        assert result.returncode == 0, result.stderr
        assert "SGP4 error" in result.stdout and "1/2" in result.stderr
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["failed"] == 1
        good, bad = data["satellites"]
        assert bad["error_code"] and bad["norad_id"] == 48582
        xyz = [good[f"ecef_{k}_km"] for k in ("x", "y", "z")]
        enu = [good[f"enu_{k}_km"] for k in ("east", "north", "up")]
        assert math.dist(xyz, data["station"]["ecef_km"]) == pytest.approx(good["range_km"])
        assert math.hypot(*enu) == pytest.approx(good["range_km"])
        assert math.degrees(math.asin(enu[2] / good["range_km"])) == pytest.approx(good["elevation_deg"])
        assert math.degrees(math.atan2(enu[0], enu[1])) % 360 == pytest.approx(good["azimuth_deg"])
        with table.open(encoding="utf-8", newline="") as fh:
            row, failed = csv.DictReader(fh)
        for key in good:
            if key.startswith(("ecef_", "enu_")):
                assert float(row[key]) == pytest.approx(good[key], abs=1e-6)
                assert failed[key] == ""
        assert int(failed["error_code"]) == bad["error_code"]
        assert failed["error_message"] == bad["error_message"]
