# -*- coding: utf-8 -*-
"""M4：星座批量可见性与覆盖统计（命令行）。

支持：
- 单点（默认深圳）覆盖统计；
- 规则经纬网格的区域覆盖（--grid）；
- 三星座对比（--compare）。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

import numpy as np

_ROOT = Path(__file__).resolve().parent.parent
for _p in (_ROOT, _ROOT / ".pylibs"):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from spg.catalogue import CONSTELLATIONS, CatalogError, load_constellation  # noqa: E402
from spg.coverage import coverage_at_points, grid_points  # noqa: E402
from spg.geometry import DEFAULT_STATION, Station  # noqa: E402
from spg.timeutils import parse_utc  # noqa: E402
from spg.tle import TLE, TLEError, load_tle_file  # noqa: E402

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_DATA = 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="m4_coverage.py",
        description="M4：星座批量可见性与覆盖统计",
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("-c", "--constellation", choices=sorted(CONSTELLATIONS))
    source.add_argument("-f", "--tle-file")
    parser.add_argument("--station", default=",".join(str(x) for x in DEFAULT_STATION))
    parser.add_argument("--start", default=None, help="UTC 起点（默认取最新 TLE 历元）")
    parser.add_argument("--hours", type=float, default=24.0)
    parser.add_argument("--step", type=float, default=60.0, help="时间步长 [s]")
    parser.add_argument("--min-elev", type=float, default=0.0)
    parser.add_argument("--grid", default=None,
                        help="区域网格 lat0,lat1,lon0,lon1,step（度）")
    parser.add_argument("--compare", action="store_true", help="三星座单点或网格对比")
    parser.add_argument("--limit", type=int, default=None, help="每星座最多使用 N 颗")
    parser.add_argument("--json", dest="json_path")
    parser.add_argument("--csv", dest="csv_path")
    parser.add_argument("-q", "--quiet", action="store_true")
    return parser


def _load(path=None, constellation=None) -> List[TLE]:
    if path:
        p = Path(path)
        if not p.exists():
            raise CatalogError(f"TLE 文件不存在：{p}")
        return load_tle_file(str(p))
    return load_constellation(constellation)


def _times(start: datetime, hours: float, step: float) -> List[datetime]:
    if step <= 0 or hours <= 0:
        raise ValueError("--step 与 --hours 必须为正")
    n = int(hours * 3600.0 / step) + 1
    return [start + timedelta(seconds=step * i) for i in range(n)]


def _run_one(records, times, lats, lons, elev_min, limit, alt_m):
    if limit is not None:
        records = records[:limit]
    return coverage_at_points(records, times, lats, lons, elev_min, alt_m=alt_m)


def _summary_line(name: str, sats: int, rows: List[dict]) -> str:
    r = rows[0]
    revisit = "—" if r["mean_revisit_s"] is None else f"{r['mean_revisit_s']:.0f}"
    return (
        f"{name:<10} {sats:>6} {r['mean_visible']:>12.2f} {r['max_visible']:>7} "
        f"{r['coverage_fraction']*100:>10.2f}% {revisit:>12} "
        f"{r['maxelevation_deg']:>10.2f}"
    )


def run(args) -> int:
    station = Station.parse(args.station)
    grid = None
    if args.grid:
        parts = [float(x) for x in args.grid.split(",")]
        if len(parts) != 5:
            raise ValueError("--grid 需要 5 个数：lat0,lat1,lon0,lon1,step")
        grid = grid_points(*parts)

    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit 必须为正")
    lats, lons = grid if grid is not None else ([station.lat_deg], [station.lon_deg])
    if args.compare:
        if args.tle_file:
            raise ValueError("--compare 只用于内置三星座")
        all_records = {k: load_constellation(k) for k in ("iridium", "oneweb", "starlink")}
        start = parse_utc(args.start) if args.start else max(
            r.epoch for recs in all_records.values() for r in recs
        )
        times = _times(start, args.hours, args.step)
        results = {}
        for key, recs in all_records.items():
            summary = _run_one(recs, times, lats, lons, args.min_elev, args.limit, station.alt_m)
            rows = summary.to_dicts()
            results[key] = {
                "sats": len(recs[: args.limit] if args.limit else recs),
                "failed_satellite_epochs": summary.failed_samples,
                "summary": rows,
            }
        payload = {
            "module": "M4", "mode": "compare",
            "station": station.to_dict() if grid is None else None,
            "grid": args.grid,
            "window": {
                "start_utc": start.isoformat().replace("+00:00", "Z"),
                "hours": args.hours, "step_s": args.step,
                "min_elevation_deg": args.min_elev,
            },
            "results": results,
        }
        if args.json_path:
            Path(args.json_path).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        if args.csv_path:
            with open(args.csv_path, "w", encoding="utf-8", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=["constellation", *rows[0]])
                writer.writeheader()
                for key, res in results.items():
                    for row in res["summary"]:
                        writer.writerow({"constellation": key, **row})
        if grid is not None:
            if not args.quiet:
                print(f"# M4 区域对比 {len(lats)} points | step={args.step:g}s | ≥{args.min_elev:g}°")
                for key, res in results.items():
                    avg = np.mean([row["mean_visible"] for row in res["summary"]])
                    cov = np.mean([row["coverage_fraction"] for row in res["summary"]])
                    print(f"{key:<10} mean={avg:.3f} coverage={cov:.3%}")
            return EXIT_OK
        if not args.quiet:
            print(f"# M4 三星座对比  {station.lat_deg}N {station.lon_deg}E  "
                  f"{args.hours:g}h/{args.step:g}s  elev>={args.min_elev:g}°")
            print(f"{'星座':<10} {'卫星数':>6} {'平均可见':>12} {'峰值':>7} "
                  f"{'时间覆盖':>11} {'重访[s]':>12} {'最大仰角':>10}")
            for key, res in results.items():
                print(_summary_line(key, res["sats"], res["summary"]))
        return EXIT_OK

    if not (args.constellation or args.tle_file):
        raise ValueError("请指定 -c/--constellation 或 -f/--tle-file，或使用 --compare")
    records = _load(args.tle_file, args.constellation)
    start = parse_utc(args.start) if args.start else max(r.epoch for r in records)
    times = _times(start, args.hours, args.step)

    summary = _run_one(records, times, lats, lons, args.min_elev, args.limit, station.alt_m)
    rows = summary.to_dicts()
    source_name = args.tle_file or args.constellation

    payload = {
        "module": "M4",
        "mode": "grid" if grid is not None else "point",
        "source": source_name,
        "satellite_count": len(records[: args.limit] if args.limit else records),
        "station": station.to_dict() if grid is None else None,
        "window": {
            "start_utc": start.isoformat().replace("+00:00", "Z"),
            "hours": args.hours, "step_s": args.step,
            "min_elevation_deg": args.min_elev,
        },
        "failed_satellite_epochs": summary.failed_samples,
        "points": rows,
    }
    if args.json_path:
        Path(args.json_path).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.csv_path:
        with open(args.csv_path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    if not args.quiet:
        if grid is None:
            r = rows[0]
            print(f"# M4 {source_name}  {r['lat_deg']}N {r['lon_deg']}E  "
                  f"{args.hours:g}h/{args.step:g}s  elev>={args.min_elev:g}°  "
                  f"sats={payload['satellite_count']}")
            print(f"  平均可见 {r['mean_visible']:.2f} 颗 | 峰值 {r['max_visible']} 颗 | "
                  f"时间覆盖 {r['coverage_fraction']*100:.2f}% | "
                  f"最大仰角 {r['maxelevation_deg']:.2f}°")
            if r["mean_revisit_s"] is not None:
                print(f"  平均重访 {r['mean_revisit_s']:.0f} s，最大间隔 {r['max_gap_s']:.0f} s")
        else:
            print(f"# M4 区域覆盖 {args.grid}  points={len(rows)}  "
                  f"{args.hours:g}h/{args.step:g}s  elev>={args.min_elev:g}°")
            print(f"  时间覆盖均值 {np.mean([x['coverage_fraction'] for x in rows])*100:.2f}%")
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


if __name__ == "__main__":
    sys.exit(main())
