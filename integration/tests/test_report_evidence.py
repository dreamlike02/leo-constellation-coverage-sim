"""Cross-check two V3 findings against fresh calculations from the frozen inputs."""
from datetime import datetime, timedelta
import json
from pathlib import Path

import numpy as np
import pytest

from spg.coverage import coverage_at_points
from spg.geometry import Station
from spg.tle import load_tle_file
from spg.tracking import Track


ROOT = Path(__file__).resolve().parents[2]
RESULTS = json.loads((ROOT / "experiments" / "results.json").read_text(encoding="utf-8"))
SITE = Station(22.5, 114, 10)


def test_short_pass_between_minute_samples():
    events = RESULTS["events"]
    records = load_tle_file(str(ROOT / "data" / "tle" / "iridium.tle"))
    sat = next(r for r in records if r.name == "IRIDIUM 124")
    origin = datetime.fromisoformat(events["start"])
    event = min(events["records"], key=lambda p: p["duration_s"])
    assert event["satellite"] == sat.name
    rise = datetime.fromisoformat(event["aos_utc"].replace("Z", "+00:00"))
    start = origin + ((rise - origin) // timedelta(minutes=1)) * timedelta(minutes=1)
    times = [start + timedelta(seconds=i) for i in range(0, 61, 10)]
    assert not Track(sat, times[::6], SITE).passes(10)
    detected, = Track(sat, times, SITE).passes(10)
    assert not detected.clipped_start and not detected.clipped_end
    assert (detected.los - detected.aos).total_seconds() == pytest.approx(
        event["duration_s"], abs=0.01
    )
    assert 10 < detected.max_elevation_deg < 10.11


def test_extreme_subsets_match_direct_station_counts():
    subset = RESULTS["subset"]
    start = datetime.fromisoformat(RESULTS["coverage"]["start"])
    times = [start + timedelta(minutes=i) for i in range(1441)]
    records = load_tle_file(str(ROOT / "data" / "tle" / "oneweb.tle"))
    ranked = np.argsort(subset["time_fractions"])
    assert len(ranked) == len(records) == 651
    for indices, bound in [(ranked[:648], "min_mean"), (ranked[-648:], "max_mean")]:
        result = coverage_at_points([records[i] for i in indices], times,
                                    [SITE.lat_deg], [SITE.lon_deg], alt_m=SITE.alt_m)
        assert result.failed_samples == 0
        assert result.mean_visible[0] == pytest.approx(subset[bound], abs=1e-12)
