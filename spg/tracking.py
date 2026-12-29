"""Shared single-satellite observation path for the CLI, dashboard and experiments."""

from datetime import datetime

import numpy as np

from .geometry import C_KM_S, Station, look_angles, teme_to_ecef
from .passes import find_passes
from .propagate import SGP4Propagator, datetime_to_jd_fr
from .tle import TLE


def doppler_series(range_rates, freq_hz, step_s):
    """One-way shift in Hz and finite-difference rate in Hz/s on a uniform grid."""
    if not np.isfinite(freq_hz) or freq_hz <= 0 or not np.isfinite(step_s) or step_s <= 0:
        raise ValueError("Frequency and sample interval must be finite and positive")
    shift = -freq_hz * np.asarray(range_rates, dtype=float) / C_KM_S
    rate = np.full_like(shift, np.nan)
    if shift.size > 1:
        rate = np.gradient(shift, step_s)
        rate[~np.isfinite(shift)] = np.nan
    return shift, rate


class Track:
    """Evaluate a fixed satellite and station on a grid, then refine events off-grid."""

    def __init__(self, record: TLE, times: list[datetime], station: Station):
        if not len(times):
            raise ValueError("Empty tracking window")
        self.times = times
        self.station = station
        self.prop = SGP4Propagator(record)
        jd, fr = np.array([datetime_to_jd_fr(t) for t in times]).T.copy()
        errors, r, v = self.prop.satrec.sgp4_array(jd, fr)
        self.failed = errors != 0
        # Some SGP4 errors still return finite vectors. Never interpolate across a failure.
        r[self.failed] = np.nan
        v[self.failed] = np.nan
        self.look = look_angles(*teme_to_ecef(r, v, times), station)

    def at(self, when):
        state = self.prop.propagate_strict(when)
        return look_angles(*teme_to_ecef(state.position_km, state.velocity_km_s, when),
                           self.station)

    def passes(self, threshold_deg=0.0):
        if not -90 <= threshold_deg <= 90:
            raise ValueError("Elevation threshold outside [-90, 90]")
        return find_passes(
            self.times, self.look.elevation_deg, threshold_deg,
            evaluator=lambda t: self.at(t).elevation_deg,
            range_rate=lambda t: self.at(t).range_rate_km_s,
        )
