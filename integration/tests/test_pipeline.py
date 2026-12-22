# -*- coding: utf-8 -*-
"""系统级集成测试：五个模块 CLI 串起来能跑通、结果可复现。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def run(script: str, *args: str, timeout: int = 300):
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / ".pylibs")])
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return subprocess.run(
        [sys.executable, str(ROOT / script), *args],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


class TestModuleSmoke:
    def test_m1(self, tmp_path):
        out = tmp_path / "m1.json"
        r = run("M1/m1_tle_sgp4.py", "-f", "data/tle/iss.tle",
                "--at", "2026-10-27T00:00:00Z", "--json", str(out), "-q")
        assert r.returncode == 0, r.stderr
        assert json.loads(out.read_text(encoding="utf-8"))["count"] == 1

    def test_m2(self, tmp_path):
        out = tmp_path / "m2.json"
        r = run("M2/m2_geometry.py", "-f", "data/tle/iss.tle",
                "--at", "2026-10-27T00:00:00Z", "--json", str(out), "-q")
        assert r.returncode == 0, r.stderr
        assert json.loads(out.read_text(encoding="utf-8"))["module"] == "M2"

    def test_m3(self, tmp_path):
        out = tmp_path / "m3.json"
        r = run("M3/m3_pass_doppler.py", "-f", "data/tle/iss.tle",
                "--hours", "6", "--step", "30", "--json", str(out), "-q")
        assert r.returncode == 0, r.stderr
        assert json.loads(out.read_text(encoding="utf-8"))["module"] == "M3"

    def test_m4(self, tmp_path):
        out = tmp_path / "m4.json"
        r = run("M4/m4_coverage.py", "-c", "oneweb", "--hours", "1",
                "--step", "300", "--json", str(out), "-q")
        assert r.returncode == 0, r.stderr
        assert json.loads(out.read_text(encoding="utf-8"))["module"] == "M4"

    def test_m5_check(self):
        r = run("M5/m5_web.py", "--check")
        assert r.returncode == 0, r.stderr
        payload = json.loads(r.stdout[r.stdout.index("{"):])
        assert payload["points"] == 289
        assert payload["constellations"]["oneweb"]["sats"] == 651


class TestReproducibility:
    def test_m2_twice_identical(self, tmp_path):
        files = []
        for i in range(2):
            out = tmp_path / f"m2_{i}.json"
            r = run("M2/m2_geometry.py", "-f", "data/tle/iridium.tle",
                    "--at", "2026-10-27T00:00:00Z", "--limit", "5",
                    "--json", str(out), "-q")
            assert r.returncode == 0, r.stderr
            files.append(out.read_text(encoding="utf-8"))
        assert files[0] == files[1]

    def test_m1_positions_repeatable(self, tmp_path):
        values = []
        for i in range(2):
            out = tmp_path / f"m1_{i}.json"
            r = run("M1/m1_tle_sgp4.py", "-f", "data/tle/iss.tle",
                    "--at", "2026-10-27T00:00:00Z", "--json", str(out), "-q")
            assert r.returncode == 0, r.stderr
            payload = json.loads(out.read_text(encoding="utf-8"))
            values.append(payload["satellites"][0]["position_km"])
        assert values[0] == pytest.approx(values[1], abs=0)
