# -*- coding: utf-8 -*-
"""M3 验证：过境次数与 Skyfield 一致、TCA 多普勒≈0、峰值量级、奇对称。"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "M3" / "m3_pass_doppler.py"
skyfield = pytest.importorskip("skyfield")
from skyfield.api import EarthSatellite, load, wgs84  # noqa: E402


@pytest.fixture(scope="module")
def ts():
    return load.timescale()


@pytest.fixture(scope="module")
def site():
    return wgs84.latlon(22.5, 114.0, elevation_m=10.0)


def run_m3(tle_name, tmp_path, hours=24.0, step=10.0, freq=1.6e9):
    out = tmp_path / f"{tle_name}.json"
    series = tmp_path / f"{tle_name}.csv"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / ".pylibs")])
    env.setdefault("PYTHONIOENCODING", "utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "-f", str(ROOT / "data/tle" / f"{tle_name}.tle"),
         "--hours", str(hours), "--step", str(step), "--freq", str(freq),
         "--json", str(out), "--series", str(series), "-q"],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=300,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(out.read_text(encoding="utf-8")), series


def skyfield_rises(record, ts, site, hours=24.0):
    sat = EarthSatellite(record.line1, record.line2, ts=ts)
    start = record.epoch
    t0 = ts.utc(start.year, start.month, start.day, start.hour, start.minute,
                start.second + start.microsecond / 1e6)
    end = start + timedelta(hours=hours)
    t1 = ts.utc(end.year, end.month, end.day, end.hour, end.minute,
                end.second + end.microsecond / 1e6)
    times, events = sat.find_events(site, t0, t1, altitude_degrees=0.0)
    return times, events, t0, t1


class TestPassCount:
    def test_iss_matches_skyfield(self, tmp_path, ts, site, tle_dir):
        from spg.tle import load_tle_file

        record = load_tle_file(str(tle_dir / "iss.tle"))[0]
        payload, _ = run_m3("iss", tmp_path, step=10.0)
        _, events, _, _ = skyfield_rises(record, ts, site)
        assert payload["pass_count"] == int((events == 0).sum())

    def test_iridium_matches_skyfield(self, tmp_path, ts, site, tle_dir):
        from spg.tle import load_tle_file

        record = load_tle_file(str(tle_dir / "iridium.tle"))[0]
        payload, _ = run_m3("iridium", tmp_path, step=10.0, freq=1.621e9)
        _, events, _, _ = skyfield_rises(record, ts, site)
        assert payload["pass_count"] == int((events == 0).sum())


class TestDoppler:
    def test_tca_doppler_near_zero(self, tmp_path):
        payload, _ = run_m3("iss", tmp_path, step=10.0)
        for p in payload["passes"]:
            assert abs(p["doppler_tca_hz"]) < 50.0, p

    def test_peak_doppler_lband(self, tmp_path):
        payload, _ = run_m3("iridium", tmp_path, step=10.0, freq=1.621e9)
        best = max(payload["passes"], key=lambda p: p["max_elevation_deg"])
        assert 30e3 <= best["peak_abs_doppler_hz"] <= 42e3, best

    def test_doppler_sign_and_symmetry(self, tmp_path):
        payload, series = run_m3("iridium", tmp_path, step=5.0, freq=1.621e9)
        best = max(payload["passes"], key=lambda p: p["max_elevation_deg"])
        rows = list(csv.DictReader(open(series, encoding="utf-8")))
        assert "doppler_rate_hz_s" in rows[0]
        assert best["peak_abs_doppler_rate_hz_s"] > 0
        assert best["peak_elevation_utc"] != best["tca_utc"]
        times = np.array([
            np.datetime64(r["time_utc"].replace("Z", "")) for r in rows
        ])
        dop = np.array([float(r["doppler_hz"]) for r in rows])
        tca = np.datetime64(best["tca_utc"].replace("Z", ""))
        idx = int(np.argmin(np.abs(times - tca)))
        # 接近段（AOS 附近）为正、远离段（LOS 附近）为负
        aos_idx = int(np.argmin(np.abs(times - np.datetime64(
            best["aos_utc"].replace("Z", "")))))
        los_idx = int(np.argmin(np.abs(times - np.datetime64(
            best["los_utc"].replace("Z", "")))))
        assert dop[aos_idx] > 0 > dop[los_idx]
        # 关于 TCA 奇对称：d(tca+60)+d(tca-60) 相对峰值 < 5%
        peak = max(abs(dop[idx - 100]), abs(dop[idx + 100]))
        left = dop[idx - 12]   # 5 s 采样，±60 s
        right = dop[idx + 12]
        assert abs(left + right) / peak < 0.05, (left, right, peak)
        # TCA 处接近 0
        assert abs(dop[idx]) < 200.0
