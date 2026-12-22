# -*- coding: utf-8 -*-
"""M3：过境检测与多普勒（命令行）。

对单颗卫星扫描时间序列，检测每次过境的 AOS/TCA/LOS、最大仰角、持续时间，
并给出多普勒频移与变化率曲线。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional, Sequence

_ROOT = Path(__file__).resolve().parent.parent
for _p in (_ROOT, _ROOT / ".pylibs"):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import numpy as np  # noqa: E402

from spg.catalogue import CONSTELLATIONS, CatalogError, load_constellation  # noqa: E402
from spg.geometry import (  # noqa: E402
    C_KM_S, DEFAULT_STATION, Station, look_angles, teme_to_ecef,
)
from spg.passes import Pass, bisect_zero, find_passes  # noqa: E402
from spg.propagate import SGP4Propagator  # noqa: E402
from spg.timeutils import parse_utc  # noqa: E402
from spg.tle import TLE, TLEError, load_tle_file  # noqa: E402

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_DATA = 3
EXIT_PROPAGATION = 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="m3_pass_doppler.py",
        description="M3：单星过境检测 + 多普勒曲线",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("-f", "--tle-file")
    source.add_argument("-c", "--constellation", choices=sorted(CONSTELLATIONS))
    parser.add_argument("--sat", type=int, default=None,
                        help="按 NORAD 编号选择卫星（默认取文件第一颗）")
    parser.add_argument("--station", default=",".join(str(x) for x in DEFAULT_STATION))
    parser.add_argument("--start", default=None,
                        help="扫描起点 UTC（默认 TLE 历元）")
    parser.add_argument("--hours", type=float, default=24.0)
    parser.add_argument("--step", type=float, default=10.0, help="步长 [s]")
    parser.add_argument("--min-elev", type=float, default=0.0, help="过境门限 [deg]")
    parser.add_argument("--freq", type=float, default=1.621e9, help="载频 [Hz]")
    parser.add_argument("--json", dest="json_path")
    parser.add_argument("--series", dest="series_path",
                        help="可选：把整段仰角/多普勒序列写成 CSV")
    parser.add_argument("-q", "--quiet", action="store_true")
    return parser


def _load_satellite(args) -> TLE:
    if args.tle_file:
        path = Path(args.tle_file)
        if not path.exists():
            raise CatalogError(f"TLE 文件不存在：{path}")
        records = load_tle_file(str(path))
    else:
        records = load_constellation(args.constellation)
    if not records:
        raise CatalogError("没有可用的 TLE 记录")
    if args.sat is not None:
        for r in records:
            if r.norad_id == args.sat:
                return r
        raise CatalogError(f"在数据中找不到 NORAD {args.sat}")
    return records[0]


def _table(passes: List[dict]) -> str:
    head = (
        f"{'#':>2} {'AOS (UTC)':<20} {'TCA (UTC)':<20} {'LOS (UTC)':<20} "
        f"{'MAXEL':>7} {'DUR[s]':>7} {'AZ@TCA':>7} {'RNG@TCA':>9} "
        f"{'DOP@TCA':>8} {'PEAK DOP':>9}"
    )
    lines = [head, "-" * len(head)]
    for i, p in enumerate(passes, 1):
        lines.append(
            f"{i:>2} {p['aos_utc'][:19]:<20} {p['tca_utc'][:19]:<20} "
            f"{p['los_utc'][:19]:<20} {p['max_elevation_deg']:>7.2f} "
            f"{p['duration_s']:>7.1f} {p['azimuth_tca_deg']:>7.2f} "
            f"{p['range_tca_km']:>9.1f} {p['doppler_tca_hz']:>8.1f} "
            f"{p['peak_abs_doppler_hz']:>9.1f}"
        )
    return "\n".join(lines)


def run(args) -> int:
    if args.step <= 0 or args.hours <= 0:
        raise ValueError("--step 与 --hours 必须为正")
    record = _load_satellite(args)
    station = Station.parse(args.station)
    start = parse_utc(args.start) if args.start else record.epoch
    prop = SGP4Propagator(record)

    n = int(args.hours * 3600.0 / args.step) + 1
    times = [start + timedelta(seconds=args.step * i) for i in range(n)]

    def geometry(when: datetime):
        state = prop.propagate_strict(when)
        r, v = teme_to_ecef(state.position_km, state.velocity_km_s, when)
        return look_angles(r, v, station)

    elevations, azimuths, ranges, rates, doplers = [], [], [], [], []
    failed = 0
    for when in times:
        state = prop.propagate(when)
        if not state.ok:
            failed += 1
            elevations.append(-90.0)
            azimuths.append(0.0)
            ranges.append(np.nan)
            rates.append(np.nan)
            doplers.append(np.nan)
            continue
        r, v = teme_to_ecef(state.position_km, state.velocity_km_s, when)
        look = look_angles(r, v, station)
        elevations.append(look.elevation_deg)
        azimuths.append(look.azimuth_deg)
        ranges.append(look.range_km)
        rates.append(look.range_rate_km_s)
        doplers.append(-args.freq * look.range_rate_km_s / C_KM_S)

    elevations = np.array(elevations)
    passes = find_passes(
        times, elevations, threshold_deg=args.min_elev,
        evaluator=lambda t: geometry(t).elevation_deg, tol_s=0.05,
    )
    # 用“距离变化率过零”重定位 TCA：比直接找仰角极大值更稳健
    # （高仰角过境的仰角曲线顶部很平，黄金分割容易提前收敛）。
    refined = []
    for p in passes:
        try:
            rr_aos = geometry(p.aos).range_rate_km_s
            rr_los = geometry(p.los).range_rate_km_s
            if rr_aos < 0.0 < rr_los:
                tca = bisect_zero(
                    lambda t: geometry(t).range_rate_km_s, p.aos, p.los
                )
                refined.append(Pass(p.aos, tca, p.los,
                                    geometry(tca).elevation_deg, p.threshold_deg))
                continue
        except ValueError:
            pass
        refined.append(p)
    passes = refined

    rows = []
    for p in passes:
        look_tca = geometry(p.tca)
        look_aos = geometry(p.aos)
        look_los = geometry(p.los)
        mask = np.array([p.aos <= t <= p.los for t in times])
        seg = np.abs(np.array(doplers)[mask])
        peak = float(np.nanmax(seg)) if seg.size and np.isfinite(seg).any() else float("nan")
        row = p.to_dict()
        row.update({
            "azimuth_aos_deg": round(look_aos.azimuth_deg, 3),
            "azimuth_tca_deg": round(look_tca.azimuth_deg, 3),
            "azimuth_los_deg": round(look_los.azimuth_deg, 3),
            "range_tca_km": round(look_tca.range_km, 3),
            "range_rate_tca_km_s": round(look_tca.range_rate_km_s, 6),
            "doppler_tca_hz": round(-args.freq * look_tca.range_rate_km_s / C_KM_S, 2),
            "peak_abs_doppler_hz": round(peak, 1),
        })
        rows.append(row)

    payload = {
        "module": "M3",
        "satellite": {
            "name": record.name, "norad_id": record.norad_id,
            "tle_epoch_utc": record.epoch_iso, "period_minutes": record.period_minutes,
        },
        "station": station.to_dict(),
        "window": {
            "start_utc": start.isoformat().replace("+00:00", "Z"),
            "hours": args.hours, "step_s": args.step,
            "min_elevation_deg": args.min_elev,
        },
        "freq_hz": args.freq,
        "pass_count": len(rows),
        "failed_samples": failed,
        "passes": rows,
    }
    if args.json_path:
        Path(args.json_path).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.series_path:
        with open(args.series_path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["time_utc", "elevation_deg", "azimuth_deg",
                             "range_km", "range_rate_km_s", "doppler_hz"])
            for t, el, az, rng, rr, dop in zip(
                times, elevations, azimuths, ranges, rates, doplers
            ):
                writer.writerow([
                    t.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                    f"{el:.6f}", f"{az:.6f}", f"{rng:.6f}", f"{rr:.9f}", f"{dop:.3f}",
                ])
    if not args.quiet:
        print(
            f"# M3  {record.name} (NORAD {record.norad_id})  "
            f"{args.hours:g} h / {args.step:g} s  "
            f"f={args.freq/1e9:.3f} GHz  passes={len(rows)}"
        )
        if rows:
            print(_table(rows))
        else:
            print("（该时段内没有仰角超过门限的过境）")
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except ValueError as exc:
        print(f"[参数错误] {exc}", file=sys.stderr)
        return EXIT_USAGE
    except CatalogError as exc:
        print(f"[数据错误] {exc}", file=sys.stderr)
        return EXIT_DATA
    except TLEError as exc:
        print(f"[TLE 格式错误] {exc}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as exc:  # pragma: no cover
        print(f"[传播失败] {exc}", file=sys.stderr)
        return EXIT_PROPAGATION


if __name__ == "__main__":
    sys.exit(main())
