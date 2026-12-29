# Changelog

## Unreleased

- Separated peak elevation from closest approach and added Doppler rate, clipped-pass flags and shared tracking code.
- Batched station geometry and coverage, handled propagation errors and station height, and added elevation histograms and multi-constellation grid export.
- Replaced the Starlink display limit with full-catalogue playback and synchronized the dashboard controls.
- Added reproducible reference checks, a short-pass example, exact OneWeb subset bounds and browser timings.

## 2026-12-22 — Public repository cleanup

- Exported the simulator into a standalone public repository.
- Removed local caches, weekly submission copies, snapshots and local report drafts.
- Added `README.md`, `EVALUATION.md`, `CHANGELOG.md`, CI workflow and a clean dependency list.
- Added the offline interface screenshot and the statistical result figures to `docs/figures/`.

## 2026-12-21 — IEEE-style report v2

- Rewrote the overall report around the core technical skeleton: scenario, problem, challenges, methodology, three core components, numerical results and conclusion.
- Added statistical validation over 31,899 geometry samples and 64 passes.
- Added coverage statistics at multiple elevation thresholds and runtime scaling measurements.
- Moved engineering details to the appendix.

## 2026-10-29 — M2–M5 and integration

- Completed frame transformation and station geometry (M2).
- Completed pass detection, TCA refinement and Doppler analysis (M3).
- Completed vectorized constellation coverage statistics (M4).
- Completed the offline Dash interface (M5).
- Added end-to-end and reproducibility tests; reached 154 passing tests.

## 2026-10-27 — M1

- Implemented TLE parsing, checksum/epoch handling and SGP4 propagation.
- Added SGP4 standard-vector validation and catalogue/download tests.
- Established the shared `spg` library and the module test layout.
