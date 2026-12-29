from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from spg.geometry import Station
from spg.passes import find_passes
from spg.tle import load_tle_file
from spg.tracking import Track, doppler_series

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_peak_and_minimum_range_are_distinct():
    times = [START + timedelta(seconds=i) for i in (0, 10, 20)]
    def offset(t):
        return (t - START).total_seconds()
    def elevation(t):
        return 2 - (offset(t) - 11)**2
    p, = find_passes(times, list(map(elevation, times)), evaluator=elevation,
                     range_rate=lambda t: offset(t) - 10)
    assert offset(p.peak_time) == pytest.approx(11, abs=.03)
    assert offset(p.tca) == pytest.approx(10, abs=.02)
    assert p.max_elevation_deg == pytest.approx(2, abs=.001)
    assert p.to_dict()["tca_utc"] != p.to_dict()["peak_elevation_utc"]


def test_clipped_events_and_exact_threshold():
    times = [START + timedelta(seconds=i) for i in range(7)]
    p, q = find_passes(times, [4, 0, -1, np.nan, 1, 2, 3], range_rate=lambda t: 1)
    assert p.clipped_start and p.tca == p.aos == times[0]
    assert p.los == times[1] and not p.clipped_end
    assert q.aos == times[4] and q.clipped_start and q.clipped_end


def test_linear_doppler_rate_and_missing_values():
    shift, drift = doppler_series([-2., 0., 2.], 299792.458, 4.)
    np.testing.assert_allclose(shift, [2., 0., -2.])
    np.testing.assert_allclose(drift, -.5)
    assert np.isnan(doppler_series([1], 1e9, 10)[1][0])
    assert np.isnan(doppler_series([1, np.nan, 3], 1e9, 10)[1]).all()
    with pytest.raises(ValueError):
        doppler_series([1, 2], 0, 10)


def test_short_pass_is_missed_by_coarse_scan(tle_dir):
    records = load_tle_file(str(tle_dir / "iridium.tle"))[:20]
    sat = next(r for r in records if r.name == "IRIDIUM 124")
    epoch = max(r.epoch for r in records)
    times = [epoch + timedelta(seconds=10*i) for i in range(8641)]
    station = Station(22.5, 114., 10.)
    events = Track(sat, times, station).passes(10)
    assert len(events) == 4
    assert min(p.duration_s for p in events) == pytest.approx(53.9, abs=.1)
    assert len(Track(sat, times[::6], station).passes(10)) == 3


@pytest.mark.parametrize("norad, failures, expected", [(48582, 61, 1), (67102, 289, 0)])
def test_invalid_orbits_are_gaps_not_zenith(tle_dir, norad, failures, expected):
    from spg.coverage import coverage_at_points

    sat = next(r for r in load_tle_file(str(tle_dir / "starlink.tle")) if r.norad_id == norad)
    t0 = datetime.fromisoformat("2026-10-26T16:36:21.197664+00:00")
    times = [t0 + timedelta(seconds=i*300) for i in range(289)]
    track = Track(sat, times, Station(22.5, 114, 10))
    assert track.failed.sum() == failures
    for values in (track.look.elevation_deg, track.look.azimuth_deg, track.look.range_rate_km_s):
        assert np.isnan(values[track.failed]).all()
    assert len(track.passes(10)) == expected
    check = coverage_at_points([sat], times, [22.5], [114], 10, alt_m=10)
    np.testing.assert_array_equal(track.look.elevation_deg >= 10, check.counts[0])
