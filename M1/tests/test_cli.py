# -*- coding: utf-8 -*-
"""M1 端到端测试：命令行入口、JSON/CSV 输出、错误码。"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "M1" / "m1_tle_sgp4.py"


def run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    paths = [str(ROOT)]
    libs = ROOT / ".pylibs"
    if libs.exists():
        paths.append(str(libs))
    if env.get("PYTHONPATH"):
        paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(cwd or ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


class TestCliHappyPath:
    def test_iss_json(self, tmp_path, iss_tle):
        out = tmp_path / "iss.json"
        result = run_cli(
            "--tle-file", str(ROOT / "data/tle/iss.tle"),
            "--at", "2026-10-27T00:00:00Z",
            "--json", str(out),
        )
        assert result.returncode == 0, result.stderr
        payload = json.loads(out.read_text(encoding="utf-8"))
        assert payload["module"] == "M1"
        assert payload["frame"] == "TEME"
        assert payload["units"]["position"] == "km"
        assert payload["count"] == 1
        sat = payload["satellites"][0]
        assert sat["norad_id"] == 25544
        assert len(sat["position_km"]) == 3
        assert len(sat["velocity_km_s"]) == 3
        assert sat["error_code"] == 0

        # 与库函数直接计算一致
        from datetime import datetime, timezone
        from spg.propagate import SGP4Propagator

        state = SGP4Propagator(iss_tle).propagate(
            datetime(2026, 10, 27, tzinfo=timezone.utc)
        )
        for got, expected in zip(sat["position_km"], state.position_km):
            assert got == pytest.approx(float(expected), abs=1e-9)

    def test_iss_csv(self, tmp_path):
        out = tmp_path / "iss.csv"
        result = run_cli(
            "--tle-file", str(ROOT / "data/tle/iss.tle"),
            "--at", "2026-10-27T00:00:00Z",
            "--csv", str(out),
        )
        assert result.returncode == 0, result.stderr
        with open(out, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert len(rows) == 1
        assert rows[0]["norad_id"] == "25544"
        assert float(rows[0]["z_km"]) != 0.0

    def test_summary_oneweb(self):
        result = run_cli("--constellation", "oneweb", "--summary")
        assert result.returncode == 0, result.stderr
        summary = json.loads(result.stdout)
        assert summary["count"] == 651
        assert summary["period_median_minutes"] == pytest.approx(109.46, abs=0.1)

    def test_limit(self, tmp_path):
        out = tmp_path / "iridium3.json"
        result = run_cli(
            "--constellation", "iridium", "--at", "2026-10-27T00:00:00Z",
            "--limit", "3", "--json", str(out), "-q",
        )
        assert result.returncode == 0, result.stderr
        payload = json.loads(out.read_text(encoding="utf-8"))
        assert payload["count"] == 3

    def test_table_contains_frame_header(self):
        result = run_cli(
            "--tle-file", str(ROOT / "data/tle/iss.tle"),
            "--at", "2026-10-27T00:00:00Z",
        )
        assert result.returncode == 0
        assert "TEME" in result.stdout
        assert "ISS (ZARYA)" in result.stdout


class TestCliErrors:
    def test_invalid_time(self):
        result = run_cli("--tle-file", "data/tle/iss.tle", "--at", "not-a-time")
        assert result.returncode == 2
        assert "参数错误" in result.stderr

    def test_missing_file(self):
        result = run_cli("--tle-file", "no_such_file.tle")
        assert result.returncode == 3
        assert "不存在" in result.stderr

    def test_bad_tle_content(self, tmp_path):
        bad = tmp_path / "bad.tle"
        bad.write_text("not a tle\n", encoding="utf-8")
        result = run_cli("--tle-file", str(bad))
        assert result.returncode in (2, 3)

    def test_requires_source(self):
        result = run_cli()
        assert result.returncode == 2

    def test_unknown_constellation(self):
        result = run_cli("--constellation", "galileo")
        assert result.returncode == 2

    def test_mutually_exclusive_sources(self):
        result = run_cli(
            "--constellation", "oneweb", "--tle-file", "data/tle/iss.tle"
        )
        assert result.returncode == 2
