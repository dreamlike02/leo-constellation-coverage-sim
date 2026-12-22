# LEO Constellation Coverage Simulation

[![Tests](https://github.com/dreamlike02/leo-constellation-coverage-sim/actions/workflows/tests.yml/badge.svg)](https://github.com/dreamlike02/leo-constellation-coverage-sim/actions/workflows/tests.yml)

A Python framework for low Earth orbit (LEO) constellation coverage analysis. It reads public two-line element (TLE) sets, propagates them with SGP4, computes station geometry and pass/Doppler information, performs constellation-scale coverage statistics, and presents the results in an offline Dash web interface.

The project is organized as a reproducible simulation pipeline rather than a collection of scripts: the physics lives in one shared library, every module has automated tests, and all reported numbers come from a fixed TLE snapshot.

![Offline web interface](docs/figures/m5_web_ui.png)

## What It Does

- **Orbit propagation**: TLE parsing, checksum/epoch handling and SGP4 propagation in the True Equator Mean Equinox (TEME) frame.
- **Station geometry**: TEME → Earth-Centered Earth-Fixed (ECEF) → local east-north-up (ENU), including the Earth-rotation velocity term; elevation, azimuth, slant range, range rate and sub-satellite point.
- **Pass and Doppler analysis**: threshold-crossing detection, bisection-refined acquisition/loss times, and time of closest approach (TCA) located from the range-rate zero crossing.
- **Constellation coverage**: vectorized visibility counts, time coverage, mean visible satellites, revisit statistics and regional grids.
- **Interactive simulation**: offline Dash interface with a sub-satellite map, regional heat map, pass table, visible-count chart and time/elevation controls.

## Key Results

All numbers below are from the frozen 26 October 2026 TLE snapshot (80 Iridium, 651 OneWeb, 10,638 Starlink satellites) and the same code base.

| Check | Result |
|---|---:|
| Official SGP4 verification vectors (position) | 7×10⁻⁶ m |
| Sub-satellite point vs. Skyfield | 0.00037° max |
| Elevation / azimuth vs. Skyfield | 0.00196° / 0.01497° max |
| Pass count, 20 Iridium satellites | 20/20 match Skyfield |
| TCA Doppler residual (64 passes) | 0.97 Hz mean, 2.69 Hz max |
| Peak L-band Doppler (1.621 GHz) | 35.3 kHz max |
| OneWeb mean visible (Shenzhen, 24 h) | 37.4 (P5–P95: 32–44) |
| OneWeb coverage above 30° elevation | 100% |
| OneWeb 651 satellites, 24 h, 1 min | 1.76 s |
| Automated tests | 154 passed, 3 network tests skipped |

A more detailed evaluation is in [`EVALUATION.md`](EVALUATION.md).

## Quick Start

Python 3.10+ (tested with 3.13).

```bash
python -m pip install -r requirements.txt

# Run the full test suite
python -m pytest -q

# M1: TLE -> TEME state
python M1/m1_tle_sgp4.py -f data/tle/iss.tle --at 2026-10-27T00:00:00Z

# M2: station geometry (Shenzhen 22.5N, 114.0E, 10 m)
python M2/m2_geometry.py -f data/tle/iss.tle --at 2026-10-27T00:00:00Z --freq 1.6e9

# M3: one satellite, 24 h of passes and Doppler
python M3/m3_pass_doppler.py -f data/tle/iridium.tle --hours 24 --step 10 --freq 1.621e9

# M4: OneWeb coverage at Shenzhen
python M4/m4_coverage.py -c oneweb --hours 24 --step 60

# M5: offline web interface (open http://127.0.0.1:8050)
python M5/m5_web.py
```

On Windows, `Mx\run_mx.cmd` wrappers are provided. On Linux/macOS, use the Python commands above.

## Architecture

```
TLE ──► M1 TLE parsing + SGP4 ──► TEME state
                                   │
                                   ▼
        M2 TEME → ECEF → ENU ──► elevation / azimuth / range / range rate
                                   │
                                   ▼
        M3 passes + Doppler ──► AOS / TCA / LOS, Doppler curve
                                   │
                                   ▼
        M4 constellation coverage ──► visible count / coverage / revisit / grids
                                   │
                                   ▼
        M5 offline Dash interface ──► map / heat map / pass table / statistics
```

Shared physics library `spg`:

| File | Responsibility |
|---|---|
| `spg/tle.py` | TLE fields, checksum, epoch |
| `spg/propagate.py` | SGP4 propagation |
| `spg/geometry.py` | GMST, ECEF/ENU, station geometry, Doppler |
| `spg/passes.py` | pass segmentation and boundary refinement |
| `spg/coverage.py` | batch coverage statistics |
| `spg/catalogue.py` | CelesTrak download and cache |
| `spg/timeutils.py` | UTC parsing |

## Repository Layout

```
M1/ … M5/              module code, tests and Windows launchers
spg/                   shared library
integration/tests/     end-to-end and reproducibility tests
data/tle/              frozen TLE samples and metadata
docs/figures/          result figures and interface screenshot
EVALUATION.md          compact evaluation and evidence
CHANGELOG.md           project history
.github/workflows/     continuous integration
```

## Data and Reproducibility

The TLE snapshot is stored in `data/tle` and was downloaded from CelesTrak on 26 October 2026. `data/tle/catalog_meta.json` records the source URLs, download time, counts and epoch ranges. Tests run offline from this snapshot; `RUN_NETWORK_TESTS=1` enables the optional CelesTrak download tests.

The numerical results in this repository were produced from this snapshot and are reproducible with the commands in [`EVALUATION.md`](EVALUATION.md). TLEs age: a final demonstration should refresh the snapshot, while the frozen files are what make the results reproducible.

## Limitations

- The GMST model uses UT1 ≈ UTC and neglects polar motion, which leaves a slant-range residual of tens of metres.
- Skyfield and the `sgp4` package share the same propagation core; their agreement validates time handling and interfaces, while the official SGP4 verification vectors carry the propagator accuracy claim.
- The web interface shows the first 2,000 Starlink satellites for responsiveness; the coverage CLI uses the full catalog.
- The map uses a bundled land outline (equirectangular projection), not online tiles.

## License

MIT License. See [`LICENSE`](LICENSE).
