# Reproducing the evaluation

[Main results](experiments/results.json) · [Station verification](experiments/iss.json) · [Browser timings](experiments/browser_results.json)

## Run the analyses

Use the [frozen inputs](data/tle/catalog_meta.json) in this checkout. The following commands leave the archived results in place.

```sh
python -m pip install -r requirements.txt
python -m pytest -q
python -c "from pathlib import Path; Path('.work').mkdir(exist_ok=True)"
python experiments/validate.py --out .work/results.json
```

The local offline run passed **169 tests** and skipped three optional network tests. Set `RUN_NETWORK_TESTS=1` to opt into fresh downloads in temporary directories. Those tests depend on the upstream service and its rate limits.

The experiment includes the full Starlink grid, an Iridium calculation with one-second spacing and three timings per catalogue. Expect a longer run than the tests. The saved output records the Python and package versions. The reference run used Windows, Python 3.13.15, an Intel Core 7 245HX and one OpenBLAS thread. Two runs returned identical geometry, contact, regional and sampling results. Timing depends on machine load.

## Inputs and definitions

The station is at 22.5°N, 114°E and 10 m ellipsoidal height. All windows span 24 hours and include both endpoints. The starts below use Coordinated Universal Time on 26 October 2026. A single-catalogue command defaults to the latest epoch in that catalogue. Use the explicit common start in the [README examples](README.md#command-line-examples) for comparisons.

| Experiment | Start | Samples |
|---|---|---|
| OneWeb viewing geometry | 07:49:49.174176 | 49 per satellite at 30 min |
| First 20 Iridium records, pass search | 06:54:50.835168 | 8,641 per satellite at 10 s |
| All three constellations, station and regional grid | 16:36:21.197664 | 289 per satellite at 300 s |
| Station timings and 648-satellite comparison | 16:36:21.197664 | 1,441 per satellite at 60 s |

- A visible satellite has a valid propagation and an elevation at least as high as the chosen threshold. The horizon comparison also checks the strict inequality. No OneWeb sample fell exactly on the horizon in the common one-minute window.
- Coverage is the fraction of sample times with one or more visible satellites. Mean count includes zeros. Regional summaries give the 54 grid points equal weight. The limits are 18°–28°N and 105°–121°E at 2° spacing, including offshore points.
- A revisit gap is the number of consecutive empty samples between two visible runs times the step. Partial gaps at the window edges are excluded. With fewer than two runs the value is undefined. Histograms count visible satellite-time pairs in ten-degree bins, with 90° included in the last bin.
- The study counts all valid catalogue records. Their operational status, local skyline, beams, scheduling and receiver performance are unknown. Of 3,074,382 Starlink satellite-time pairs on the five-minute grid, 350 failed propagation and contributed no visibility.

## Numerical evidence

| Check | Finding |
|---|---|
| Four published Vanguard position vectors | Maximum difference 6.82 × 10⁻⁶ m |
| International Space Station, 1,441 epochs | Maximum Python to JavaScript difference 1.94 × 10⁻⁷ m |
| Median orbital periods | Iridium 100.40 min, OneWeb 109.46 min |
| 31,899 OneWeb samples against Skyfield | Maximum subpoint coordinate, elevation and azimuth differences of 0.000370°, 0.001960° and 0.014973° |
| 188,139 OneWeb decisions per mask | Zero disagreements with Skyfield at 0°, 10°, 20° and 30° |
| 64 Iridium passes at 10° | All paired at 10 s, one missed at 60 s. Largest rise or set difference 0.165 s |
| Doppler at 1.621 GHz | Peak magnitude 35.27 kHz. Mean absolute difference from a Skyfield range derivative 0.224 Hz over 3,127 samples |
| 1,532 pairs at equal offsets around closest approach | Median normalized asymmetry per pass 0.134% |
| Cached regional counts against direct batch calculation | All 648 point, catalogue and mask combinations agreed within 10⁻¹² satellites |

Skyfield and this simulator share the underlying orbital propagation package. The station geometry and event searches use separate implementations. The published reference vectors and JavaScript check complement those comparisons. None of these checks provides measured orbit or link accuracy.

### OneWeb reference discrepancy

The Shenzhen horizon mean was **37.368** at one-minute resolution for 651 records. The course reference is 33–37 for 648. Mean count is the sum of each satellite's visible fraction. Removing the largest three contributions gives the minimum over all fixed 648-record subsets. Removing the smallest three gives the maximum. Direct runs on both extreme subsets verified the interval **37.147–37.279**. Thus the record count alone cannot account for the discrepancy. We lack the exact reference orbits and start time. The snapshot regression and the reference comparison are separate checks.

The first 648 records gave 37.192 visible satellites on average and took a median 0.254 s over three station runs. Full-catalogue medians were 0.029 s for Iridium, 0.252 s for OneWeb and 4.045 s for Starlink. The timings include propagation and aggregation after catalogue loading. OneWeb had at least one satellite above 10° at every one-minute sample.

## Optional external checks

### International Space Station

The [CelesTrak tutorial](https://celestrak.org/software/tutorials/sgp4-verification.php) supplies a second implementation. Use Node.js with support for `--permission` and `--allow-fs-read`. Save [the tutorial library](https://celestrak.org/software/SGP4/satellite.js) as `.work/satellite.js`. The script checks the pinned file digest in [iss_check.py](experiments/iss_check.py) before running it. The saved [comparison](experiments/iss.json) contains the source URL, digest and errors.

```sh
python experiments/iss_check.py --out .work/iss.json
```

### Dashboard

Start `python M5/m5_web.py` in one terminal and wait until the local server is ready. In another terminal with Node.js and Playwright installed, run `node experiments/browser_check.cjs`. Install Chromium with Playwright or set `CHROME_PATH` to an existing browser executable. The check uses port 8050 unless `DASH_PORT` is set. It blocks external requests and writes `.work/ui.json` and `.work/dashboard.png`.

In local headless Chrome, 15 time slider drags at a 30° mask took 120–239 ms from release to matching map and timestamp labels plus two animation frames. This excludes cold startup and physical display latency. At 16:41 UTC, raising the OneWeb threshold from 0° to 30° changed the count from 44 to 9. The check also exercises switching catalogues, keyboard input and playback.

## Verify two findings against the archived results

Run the two [regression tests](integration/tests/test_report_evidence.py) to check the short Iridium pass and the bounds for 648 OneWeb satellites without rerunning the full experiment.

```sh
python -m pytest -q integration/tests/test_report_evidence.py
```

The first test checks that a ten-second scan detects the 53.91-second pass that a one-minute scan misses. The second recomputes the mean visible satellite count for the two extreme OneWeb subsets and compares both values with [the archived bounds](experiments/results.json).
