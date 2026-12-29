# Low Earth orbit constellation coverage

[![Tests](https://github.com/dreamlike02/leo-constellation-coverage-sim/actions/workflows/tests.yml/badge.svg)](https://github.com/dreamlike02/leo-constellation-coverage-sim/actions/workflows/tests.yml)

When can a station in Shenzhen track a satellite? How many alternatives clear the local horizon at the same time? This Python simulator predicts individual passes and compares geometric visibility across southern China using a frozen set of public two-line element (TLE) records.

[Inspect the experiments](EVALUATION.md) · [View the numerical results](experiments/results.json) · [See what changed](CHANGELOG.md)

![Dashboard showing the OneWeb map, regional heat map, Shenzhen time series and pass table](docs/figures/dashboard_v3.png)

## Run locally

Run these commands from the repository root in a Python virtual environment. The experiments used Python 3.13 on Windows.

```sh
python -m pip install -r requirements.txt
python -m pytest -q
python M5/m5_web.py
```

Open [the local dashboard](http://127.0.0.1:8050) after the initial calculation. Windows users can also launch `M5\run_m5.cmd`. Use `--check` for a data check without starting the server. The app uses local land outlines and replays a simulated day in Coordinated Universal Time (UTC).

1. Select Iridium, OneWeb or Starlink. All three use their full local catalogues.
2. Move the time slider or press play. The map and Shenzhen count follow the current five-minute frame.
3. Raise the elevation threshold from 0° to 30°. The regional map shows the **24-hour mean**, while the line chart shows counts over time. The pass table tracks the first record in the selected catalogue on a separate ten-second grid.

## Findings from the 26 October 2026 snapshot

A ten-second scan found 64 of 64 Skyfield reference passes for 20 Iridium satellites. A one-minute scan missed a 53.91-second contact. At a 30° elevation threshold, two constellations covered every sampled location and time, but the number of visible satellites differed substantially.

| Constellation | Records | Regional mean count at 30° | Sampled coverage at 30° |
|---|---:|---:|---:|
| Iridium | 80 | 0.38 | 34.28% |
| OneWeb | 651 | 6.02 | 100% |
| Starlink | 10,638 | 29.69 | 100% |

The regional study uses 54 grid points and 289 epochs. Geometric visibility does not guarantee service. The [evaluation](EVALUATION.md) explains the sampling limits, failed propagation records and a discrepancy with the course reference for OneWeb.

## Command-line examples

The shared [library](spg) parses TLEs, predicts orbits with Simplified General Perturbations 4 (SGP4), converts positions and velocities to the station frame, and evaluates contact events and coverage. Times use UTC. The default station is at 22.5°N, 114°E and 10 m ellipsoidal height.

```sh
# M1 and M2. Orbital state, then station angles and range.
python M1/m1_tle_sgp4.py -f data/tle/iss.tle --at 2026-10-27T00:00:00Z
python M2/m2_geometry.py -f data/tle/iss.tle --at 2026-10-27T00:00:00Z --freq 1.621e9

# M3. Single-satellite events, frequency shift (Hz) and rate (Hz/s).
python M3/m3_pass_doppler.py -c iridium --step 10 --min-elev 10 --freq 1.621e9 --json passes.json --series tracking.csv

# M4. Reproduce the common-window Shenzhen and regional comparisons.
python M4/m4_coverage.py -c oneweb --start 2026-10-26T16:36:21.197664Z --hours 24 --step 60
python M4/m4_coverage.py --compare --grid 18,28,105,121,2 --min-elev 30 --step 300 --hours 24 --csv region.csv --json region.json
```

Use `--help` with any module for its options. The [source metadata](data/tle/catalog_meta.json) records the catalogue queries, download times, sizes and epoch ranges. Keep the frozen inputs to reproduce the results above. Newer orbital elements will change the results.

## Reproducibility

- [Geometry, pass and coverage experiments](experiments/validate.py) and [saved numerical results](experiments/results.json)
- [International Space Station comparison](experiments/iss_check.py) and [browser check](experiments/browser_check.cjs)
- [Tests for the short pass and the 648-satellite bounds](integration/tests/test_report_evidence.py)

See [EVALUATION.md](EVALUATION.md) for instructions on running the experiments and installing optional dependencies. Code is available under the [MIT License](LICENSE).
