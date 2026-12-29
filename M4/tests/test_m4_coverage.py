# -*- coding: utf-8 -*-
"""M4 验证：性能、OneWeb 覆盖量级、>10° 覆盖率、单星退化一致性。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest

from spg.coverage import coverage_at_points
from spg.passes import find_passes
from spg.tle import load_tle_file

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "M4" / "m4_coverage.py"


@pytest.fixture(scope="module")
def oneweb_records(tle_dir):
    return load_tle_file(str(tle_dir / "oneweb.tle"))


@pytest.fixture(scope="module")
def oneweb_times(oneweb_records):
    start = max(r.epoch for r in oneweb_records)
    return [start + timedelta(seconds=60 * i) for i in range(1441)]


class TestOneWeb:
    def test_performance_and_mean_visible(self, oneweb_records, oneweb_times):
        started = time.perf_counter()
        result = coverage_at_points(
            oneweb_records, oneweb_times, [22.5], [114.0], 0.0
        )
        elapsed = time.perf_counter() - started
        # 文档判据：648 颗、24 h、1 min 步长，耗时 < 30 s
        assert elapsed < 30.0, f"耗时 {elapsed:.1f}s"
        mean = float(result.mean_visible[0])
        # Snapshot regression only. The course reference range is assessed separately.
        assert mean == pytest.approx(37.303, abs=0.001)
        assert float(result.coverage_fraction[0]) == pytest.approx(1.0)

    def test_above_10deg_coverage_near_100pct(self, oneweb_records, oneweb_times):
        result = coverage_at_points(
            oneweb_records, oneweb_times, [22.5], [114.0], 10.0
        )
        assert float(result.coverage_fraction[0]) > 0.99

    def test_peak_visibility(self, oneweb_records, oneweb_times):
        result = coverage_at_points(
            oneweb_records, oneweb_times, [22.5], [114.0], 0.0
        )
        assert 40 <= int(result.max_visible[0]) <= 60


class TestDegenerateSingleSatellite:
    def test_m4_matches_m3_pass_count(self, tmp_path, tle_dir):
        iss = load_tle_file(str(tle_dir / "iss.tle"))[0]
        step = 10.0
        times = [iss.epoch + timedelta(seconds=step * i) for i in range(8641)]
        result = coverage_at_points([iss], times, [22.5], [114.0], 0.0, alt_m=10)
        visible = result.counts[0] > 0
        passes = find_passes(times, visible.astype(float), 0.5)
        assert len(passes) == 5

        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / ".pylibs")])
        out = tmp_path / "m3.json"
        subprocess.run(
            [sys.executable, str(ROOT / "M3" / "m3_pass_doppler.py"),
             "-f", str(tle_dir / "iss.tle"), "--hours", "24", "--step", "10",
             "--json", str(out), "-q"],
            cwd=str(ROOT), env=env, check=True, capture_output=True, text=True,
            timeout=300,
        )
        m3 = json.loads(out.read_text(encoding="utf-8"))
        assert len(passes) == m3["pass_count"]
        from spg.geometry import Station
        from spg.tracking import Track
        independent = Track(iss, times, Station(22.5, 114.0, 10)).look.elevation_deg
        assert (visible == (independent >= 0)).all()


class TestCliM4:
    def test_point_json(self, tmp_path):
        out = tmp_path / "m4.json"
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / ".pylibs")])
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "-c", "oneweb", "--hours", "2",
             "--step", "120", "--json", str(out), "-q"],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=300,
        )
        assert result.returncode == 0, result.stderr
        payload = json.loads(out.read_text(encoding="utf-8"))
        assert payload["module"] == "M4"
        assert payload["satellite_count"] == 651
        assert payload["points"][0]["mean_visible"] > 0

    def test_grid_mode(self, tmp_path):
        out = tmp_path / "grid.json"
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / ".pylibs")])
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "-c", "iridium", "--hours", "1",
             "--step", "300", "--grid", "22,23,113,114,1",
             "--json", str(out), "-q"],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=300,
        )
        assert result.returncode == 0, result.stderr
        payload = json.loads(out.read_text(encoding="utf-8"))
        assert payload["mode"] == "grid"
        assert len(payload["points"]) == 4


def test_station_height_near_cutoff(oneweb_records):
    from datetime import datetime
    t = datetime.fromisoformat("2026-10-27T10:41:21.197664+00:00")
    r = coverage_at_points(oneweb_records, [t], [22.5,22.5], [114,114], 10,
                           alt_m=[0,10])
    assert r.counts[:, 0].tolist() == [20,19]
    assert r.elevation_histogram.sum(axis=1).tolist() == [20,19]


def test_non_quiet_cli_and_comparison_csv(tmp_path):
    import csv
    import numpy as np
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT), str(ROOT / ".pylibs")]),
               PYTHONIOENCODING="utf-8")
    def command(*args):
        return subprocess.check_output([sys.executable, str(SCRIPT), "--limit", "5",
                                        "--hours", "1", *args], cwd=ROOT, env=env, encoding="utf-8")
    assert "最大仰角" in command("-c", "oneweb")
    assert "starlink" in command("--compare")
    dest = tmp_path / "region.csv"
    command("--compare", "--grid", "20,22,108,110,2", "--csv", str(dest))
    with dest.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 12
    assert {row["constellation"] for row in rows} == {"iridium","oneweb","starlink"}
    assert np.allclose([float(row["alt_m"]) for row in rows], 10.0)
