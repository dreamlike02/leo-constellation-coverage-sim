# Evaluation

This document summarizes the quantitative checks used to validate the simulator. All results are reproducible from the frozen TLE snapshot in `data/tle` (downloaded 26 October 2026: 80 Iridium, 651 OneWeb, 10,638 Starlink). The station is Shenzhen (22.5°N, 114.0°E, 10 m).

## 1. Automated Tests

```bash
python -m pytest -q
```

Result: **154 passed, 3 skipped**. The three skipped tests are optional CelesTrak download tests, disabled by default to keep the suite offline.

| Scope | Tests | Focus |
|---|---:|---|
| M1 | 86 | TLE parsing, SGP4, standard vectors, catalogue, CLI |
| M2 | 29 | GMST, ECEF/ENU, station geometry, Skyfield comparison |
| M3 | 12 | pass segmentation, TCA, Doppler sign and symmetry |
| M4 | 13 | coverage definitions, performance, degenerate single-satellite case |
| M5 | 7 | offline layout, callbacks, HTTP endpoints |
| Integration | 7 | five-module pipeline, repeatability, M5 data check |
| **Total** | **154** | |

## 2. Propagation and Geometry

### 2.1 SGP4 standard vectors

Against the published SGP4 verification vectors for NORAD 00005 at four epochs, the maximum position error is **7×10⁻⁶ m** and the velocity error is below **10⁻³ mm/s**.

### 2.2 Geometry against Skyfield

Comparison of 651 OneWeb satellites at 30 min intervals over 24 h: **31,899 samples**.

| Quantity | Mean | P95 | Max |
|---|---:|---:|---:|
| Sub-point error [deg] | 0.000369 | 0.000370 | 0.000370 |
| Elevation error [deg] | 0.000122 | 0.000262 | 0.001960 |
| Azimuth error [deg] | 0.000206 | 0.000618 | 0.014973 |
| Range error [km] | 0.0138 | 0.0336 | 0.0381 |

The sub-point and angle errors are below the 0.01° / 0.1° thresholds. The range residual is consistent with the simplified Earth-orientation model (UT1 ≈ UTC, no polar motion).

## 3. Passes and Doppler

Twenty Iridium satellites, 24 h, 10 s step, 10° elevation threshold.

| Quantity | Result |
|---|---:|
| Total passes | 64 |
| Passes per satellite (mean) | 3.2 |
| Pass-count agreement with Skyfield | 20/20 satellites |
| Duration median / P95 | 522 s / 623 s |
| Maximum elevation median / P95 | 27.8° / 72.3° |
| TCA Doppler residual mean / max | 0.97 Hz / 2.69 Hz |
| Peak Doppler median / max | 29.3 kHz / 35.3 kHz |

Sampling sensitivity: one Iridium satellite gives 3 passes at 5, 10, 30 and 60 s steps; the maximum TCA difference relative to the 5 s reference is **0.008 s**. This indicates that boundary refinement, not the sampling grid, controls event timing.

![Pass statistics](docs/figures/v2_pass_stats.png)

## 4. Coverage

Shenzhen, 24 h, 5 min steps, elevation threshold 0° unless stated.

| Metric | Iridium | OneWeb | Starlink |
|---|---:|---:|---:|
| Mean visible | 3.04 | 37.40 | 378.06 |
| Median visible | 3 | 37 | 369 |
| P5–P95 | 1–5 | 32–44 | 341–435 |
| Coverage at 0° | 100% | 100% | 100% |
| Coverage at 10° | 99.7% | 100% | 100% |
| Coverage at 20° | 61.6% | 100% | 100% |
| Coverage at 30° | 36.3% | 100% | 100% |

![Coverage statistics](docs/figures/v2_coverage_stats.png)

## 5. Performance

Runtime for one station, 24 h, 1 min steps:

| Satellites | Scenario | Runtime |
|---:|---|---:|
| 80 | Iridium | 0.22 s |
| 651 | OneWeb | 1.76 s |
| 2,000 | Starlink subset | 5.38 s |
| 10,638 | Starlink full catalog | 28.7 s |

The runtime grows approximately linearly with satellite count. In the web interface, a callback that recomputes the map, statistics and pass table for a new time step takes 0.054–0.074 s (OneWeb, 289 time frames). The interface limits Starlink to 2,000 satellites for responsiveness; this limit is disclosed in the UI.

![Runtime scaling](docs/figures/v2_performance.png)

## 6. Reproduce

```bash
python -m pip install -r requirements.txt
python -m pytest -q

python M1/m1_tle_sgp4.py -f data/tle/iss.tle --at 2026-10-27T00:00:00Z
python M2/m2_geometry.py -f data/tle/iss.tle --at 2026-10-27T00:00:00Z --freq 1.6e9
python M3/m3_pass_doppler.py -f data/tle/iridium.tle --hours 24 --step 10 --freq 1.621e9
python M4/m4_coverage.py -c oneweb --hours 24 --step 60
python M5/m5_web.py
```

The scripts print tables and can export JSON/CSV for the individual modules. The figures in this repository were generated from the same snapshot.

## 7. Interpretation Notes

- Skyfield uses the same SGP4 core as the `sgp4` package, so the near-zero propagation differences validate time and interface handling, not the propagator itself. The official SGP4 vectors are the independent accuracy reference.
- TLEs age. All results correspond to the 26 October 2026 snapshot; refresh the data before an operational demonstration.
- The coverage statistics are sampled at 5 min intervals in the comparison table; the 1 min figures in the headline table are from the full-resolution run.
