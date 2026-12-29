"""Run the frozen-catalogue validation used in the conference report. Offline only."""
import argparse
import json
import platform
import sys
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

import numpy as np
import sgp4
from skyfield.api import EarthSatellite, load, wgs84

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from spg.coverage import (coverage_at_points, grid_points, regional_means,
                          satellite_ecef_positions, station_elevations)
from spg.geometry import C_KM_S, Station, ecef_to_geodetic
from spg.propagate import SGP4Propagator
from spg.tle import TLE, load_tle_file
from spg.tracking import Track, doppler_series

SITE = Station(22.5, 114.0, 10.0)
REFERENCE = wgs84.latlon(SITE.lat_deg, SITE.lon_deg, elevation_m=SITE.alt_m)
TS = load.timescale(builtin=True)
CUTS = (0, 10, 20, 30)
FREQ = 1.621e9
CATALOGS = ("iridium", "oneweb", "starlink")


def grid(start, step):
    return [start + timedelta(seconds=i*step) for i in range(86400//step + 1)]


def stats(x):
    x = np.asarray(x, float)
    if not np.isfinite(x).all() or not x.size:
        raise ValueError("Missing or nonfinite observations")
    return dict(n=x.size, mean=x.mean(), median=np.median(x), p95=np.percentile(x, 95),
                maximum=x.max(), minimum=x.min())


def reference_case():
    """First four published Vanguard test vectors distributed with python-sgp4."""
    folder = Path(sgp4.__file__).parent
    lines = (folder / "SGP4-VER.TLE").read_text(encoding="ascii").splitlines()
    i = next(i for i, line in enumerate(lines) if line.startswith("1 00005"))
    tle = TLE.from_lines("Vanguard", lines[i][:69], lines[i+1][:69])
    ref = (folder / "tcppver.out").read_text(encoding="ascii").splitlines()
    offset = next(i for i, line in enumerate(ref) if line.strip() == "5 xx")
    prop = SGP4Propagator(tle)
    err = []
    for line in ref[offset+1:offset+5]:
        row = np.array(line.split()[:7], float)
        s = prop.propagate_strict(tle.epoch + timedelta(minutes=float(row[0])))
        err.append(float(np.linalg.norm(s.position_km - row[1:4]) * 1000))
    return err


def geometry(records, common):
    start = max(r.epoch for r in records)
    times = grid(start, 1800)
    epochs = TS.from_datetimes(times)
    checks = grid(common, 300)
    test_t = TS.from_datetimes(checks)
    local = station_elevations(satellite_ecef_positions(records, checks),
                               SITE.lat_deg, SITE.lon_deg, SITE.alt_m)
    errors, visible, az_cases = [], [], []
    sf_elev = []
    for i, r in enumerate(records):
        sat = EarthSatellite(r.line1, r.line2, ts=TS)
        la = Track(r, times, SITE).look
        pos = satellite_ecef_positions([r], times)[0]
        lat, lon, _ = ecef_to_geodetic(pos)
        sp = sat.at(epochs).subpoint()
        el, az, distance = (sat - REFERENCE).at(epochs).altaz()
        sub = np.maximum(abs(lat - sp.latitude.degrees), abs((lon - sp.longitude.degrees + 180)%360-180))
        daz = abs((la.azimuth_deg - az.degrees + 180)%360-180)
        ix = np.argmax(daz)
        az_cases.append((float(daz[ix]), r.name, float(el.degrees[ix]), times[ix].isoformat()))
        errors.append(np.stack([sub, abs(la.elevation_deg-el.degrees), daz,
                                1000*abs(la.range_km-distance.km)], axis=1))
        visible.extend(el.degrees >= 0.)
        sf_elev.append((sat - REFERENCE).at(test_t).altaz()[0].degrees)
    sf_elev = np.array(sf_elev)
    if not np.isfinite(sf_elev).all():
        raise ValueError("Reference propagation failure")
    errors = np.concatenate(errors)
    def table(x):
        return {name:stats(col) for name,col in zip(
            ("subpoint_deg","elevation_deg","azimuth_deg","range_m"), x.T)}
    return dict(start=start.isoformat(), all=table(errors), above_horizon=table(errors[visible]),
                worst_azimuth=max(az_cases), pairs=local.size,
                disagreements={h:int(np.sum((local >= h) != (sf_elev >= h))) for h in CUTS})


def events(records):
    records = records[:20]
    start = max(r.epoch for r in records)
    times = grid(start, 10)
    rows, per_sat, shifts = [], [], []
    for r in records:
        sat = EarthSatellite(r.line1, r.line2, ts=TS)
        st, codes = sat.find_events(REFERENCE, TS.from_datetime(start),
                                  TS.from_datetime(times[-1]), altitude_degrees=10.)
        ref = st.utc_datetime()
        # Require complete, ordered triplets before pairing. Never merge partial events.
        if list(codes) != [0,1,2] * (len(ref)//3):
            raise ValueError(f"Review clipped/compound events for {r.name}")
        tr = Track(r, times, SITE)
        found = tr.passes(10)
        if len(found)*3 != len(ref):
            raise ValueError(f"Unmatched events for {r.name}")
        counts = {s:len(Track(r, grid(start, s), SITE).passes(10)) for s in (5,30,60)}
        counts[10] = len(found)
        per_sat.append(dict(name=r.name, skyfield=len(ref)//3, detected=counts))
        shift, rate = doppler_series(tr.look.range_rate_km_s, FREQ, 10)
        visible = tr.look.elevation_deg >= 10
        # Independent numerical derivative of Skyfield slant range over one second.
        vt = [t for t,ok in zip(times,visible) if ok]
        if vt:
            before, after = [(sat-REFERENCE).at(TS.from_datetimes(
                [t+timedelta(seconds=s) for t in vt])).distance().km for s in (-.5,.5)]
            shifts.extend(abs(shift[visible] + (after-before)*FREQ/C_KM_S))
        for i, p in enumerate(found):
            a, m, b = ref[i*3:i*3+3]
            if p.clipped_start or p.clipped_end or abs((m-p.peak_time).total_seconds()) > 5:
                raise ValueError(f"Unpaired pass for {r.name}")
            mask = np.array([p.aos <= t <= p.los for t in times])
            def fd(t):
                return -tr.at(t).range_rate_km_s*FREQ/C_KM_S
            # Pair samples at equal offsets inside both halves of the pass.
            half = min((p.tca-p.aos).total_seconds(), (p.los-p.tca).total_seconds())
            offsets = [timedelta(seconds=j) for j in range(10, int(half)+1, 10)]
            if not offsets:
                raise ValueError(f"No symmetric sample pair for {r.name}")
            left = np.array([fd(p.tca-d) for d in offsets])
            right = np.array([fd(p.tca+d) for d in offsets])
            asymmetry = np.sum(abs(left+right)) / np.sum(abs(left)+abs(right))
            rows.append(dict(satellite=r.name, **p.to_dict(),
                symmetry_pairs=len(offsets), asymmetry=float(asymmetry),
                rise_s=abs((p.aos-a).total_seconds()), set_s=abs((p.los-b).total_seconds()),
                culmination_s=abs((p.peak_time-m).total_seconds()),
                peak_tca_s=abs((p.peak_time-p.tca).total_seconds()),
                tca_hz=abs(fd(p.tca)), peak_elevation_hz=abs(fd(p.peak_time)),
                peak_khz=float(np.max(abs(shift[mask]))/1000),
                peak_hz_s=float(np.max(abs(rate[mask])))))
    keys = ("duration_s","max_elevation_deg","rise_s","set_s","culmination_s","peak_tca_s",
            "tca_hz","peak_elevation_hz","peak_khz","peak_hz_s","asymmetry")
    return dict(start=start.isoformat(), frequency_hz=FREQ, per_satellite=per_sat,
                shift_difference_hz=stats(shifts), records=rows,
                totals={s:sum(r["detected"][s] for r in per_sat) for s in (5,10,30,60)},
                summary={k:stats([r[k] for r in rows]) for k in keys})


def point(records, times):
    return coverage_at_points(records, times, [SITE.lat_deg], [SITE.lon_deg], alt_m=SITE.alt_m)


def coverage(data, start):
    lat, lon = grid_points(18, 28, 105, 122, 2)
    times = grid(start, 300)
    result = {}
    for key, records in data.items():
        print("Region:", key, flush=True)
        pos = satellite_ecef_positions(records, times)
        quick = regional_means(pos, lat, lon, SITE.alt_m)
        elev = station_elevations(pos, SITE.lat_deg, SITE.lon_deg, SITE.alt_m)
        region = {}
        for h in CUTS:
            # Compare fast dashboard aggregation to M4 at every grid point.
            m4 = coverage_at_points(records, times, lat, lon, h, alt_m=SITE.alt_m)
            np.testing.assert_allclose(quick[h], m4.mean_visible, atol=1e-12, rtol=0)
            counts = (elev >= h).sum(axis=0)
            region[h] = dict(mean=float(m4.mean_visible.mean()),
                             fraction=float(m4.coverage_fraction.mean()),
                             spatial_min=float(m4.mean_visible.min()), spatial_max=float(m4.mean_visible.max()),
                             grid_mean=m4.mean_visible.tolist(), grid_fraction=m4.coverage_fraction.tolist(),
                             station_mean=float(counts.mean()), station_fraction=float((counts>0).mean()),
                             station_min=int(counts.min()))
        result[key] = dict(n=len(records), failed=m4.failed_samples, thresholds=region)
    return dict(start=start.isoformat(), grid_lat=lat.tolist(), grid_lon=lon.tolist(), catalogs=result)


def sensitivity(records, start):
    # Reuse one fine grid so all coarser grids share the same phase.
    times = grid(start, 1)
    counts = np.zeros((len(CUTS),len(times)),dtype=int)
    for i in range(0,len(records),4):
        pos = satellite_ecef_positions(records[i:i+4], times)
        el = station_elevations(pos, SITE.lat_deg, SITE.lon_deg, SITE.alt_m)
        for j,h in enumerate(CUTS):
            counts[j] += np.sum(el>=h, axis=0)
    return {h:{s:float((x[::s]>0).mean()) for s in (1,10,60,300)}
            for h,x in zip(CUTS,counts)}


def subset_check(records, start, size=648):
    """Bound the mean over every fixed subset of a given size in this snapshot."""
    if not 0 < size <= len(records):
        raise ValueError("Invalid subset size")
    times = grid(start, 60)
    pos = satellite_ecef_positions(records, times)
    el = station_elevations(pos, SITE.lat_deg, SITE.lon_deg, SITE.alt_m)
    if not np.isfinite(el).all():
        raise ValueError("Invalid station angle in subset check")
    # Mean simultaneous count is additive in per-satellite visibility fractions.
    # Sorting once gives exact extrema without enumerating millions of subsets.
    weights = (el > 0).mean(axis=1)
    ordered = np.sort(weights)
    durations = []
    for _ in range(3):
        t0 = perf_counter()
        eval_run = point(records[:size], times)
        durations.append(perf_counter()-t0)
    np.testing.assert_allclose(eval_run.mean_visible[0], weights[:size].sum(), rtol=0, atol=1e-12)
    return dict(size=size, n=len(records), step_s=60, n_times=len(times),
                exact_horizon_hits=int((el == 0).sum()), full_mean=float(weights.sum()),
                min_mean=float(ordered[:size].sum()), max_mean=float(ordered[-size:].sum()),
                expected_mean=float(weights.mean()*size),
                file_order_mean=float(weights[:size].sum()), seconds=durations,
                median_s=float(np.median(durations)), time_fractions=weights.tolist(),
                above_10_fraction=float(np.any(el>10, axis=0).mean()))


def timing(data, start):
    times = grid(start,60)
    # Warm up the numerical code without contaminating the recorded timings.
    point(data["iridium"][:5], times)
    result = {}
    for k in CATALOGS:
        results = []
        for _ in range(3):
            t = perf_counter()
            m4 = point(data[k], times)
            results.append(perf_counter()-t)
        print(k,results,flush=True)
        result[k] = dict(seconds=results, median_s=float(np.median(results)),
                         mean=float(m4.mean_visible[0]), failed=m4.failed_samples)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("results.json"))
    args = parser.parse_args()
    data = {k:load_tle_file(str(ROOT/"data"/"tle"/f"{k}.tle")) for k in CATALOGS}
    start = max(r.epoch for recs in data.values() for r in recs)
    result = dict(station=SITE.to_dict(), python=platform.python_version(), os=platform.system(),
                  packages={k:version(k) for k in ("numpy","sgp4","skyfield","dash","plotly")},
                  period_median_min={k:float(np.median([r.period_minutes for r in rr])) for k,rr in data.items()})
    print("Reference vectors and geometry",flush=True)
    result["reference_error_m"] = reference_case()
    result["geometry"] = geometry(data["oneweb"], start)
    print("Events and range derivatives",flush=True)
    result["events"] = events(data["iridium"])
    result["coverage"] = coverage(data,start)
    print("Coverage resolution",flush=True)
    result["sensitivity"] = sensitivity(data["iridium"],start)
    result["subset"] = subset_check(data["oneweb"], start)
    result["runtime"] = timing(data,start)
    args.out.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)+"\n",encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
