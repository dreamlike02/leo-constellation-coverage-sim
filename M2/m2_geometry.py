# -*- coding: utf-8 -*-
"""M2：坐标变换与站星几何（命令行）。

链路：TLE → SGP4(TEME) → ECEF → 站心 ENU → 仰角/方位角/斜距/径向速度。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import List, Optional, Sequence

_ROOT = Path(__file__).resolve().parent.parent
for _p in (_ROOT, _ROOT / ".pylibs"):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from spg.catalogue import CONSTELLATIONS, CatalogError, load_constellation  # noqa: E402
from spg.geometry import (  # noqa: E402
    DEFAULT_STATION,
    Station,
    doppler_hz,
    ecef_to_geodetic,
    enu_rotation,
    look_angles,
    teme_to_ecef,
)
from spg.propagate import SGP4Propagator  # noqa: E402
from spg.timeutils import parse_utc  # noqa: E402
from spg.tle import TLEError, load_tle_file  # noqa: E402

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_DATA = 3
EXIT_PROPAGATION = 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="m2_geometry.py",
        description="M2：TEME→ECEF→ENU，计算仰角/方位角/斜距/径向速度",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("-c", "--constellation", choices=sorted(CONSTELLATIONS))
    source.add_argument("-f", "--tle-file")
    parser.add_argument(
        "--station", default=",".join(str(x) for x in DEFAULT_STATION),
        help="地面站 lat,lon[,alt_m]（默认 22.5,114.0,10 深圳）",
    )
    parser.add_argument("-t", "--at", default="now", help="UTC 时刻（ISO 8601）")
    parser.add_argument("-n", "--limit", type=int, default=None)
    parser.add_argument("--freq", type=float, default=None,
                        help="载频 [Hz]，给出时额外计算多普勒")
    parser.add_argument("--json", dest="json_path")
    parser.add_argument("--csv", dest="csv_path")
    parser.add_argument("-q", "--quiet", action="store_true")
    return parser


def _load(args) -> List:
    if args.tle_file:
        path = Path(args.tle_file)
        if not path.exists():
            raise CatalogError(f"TLE 文件不存在：{path}")
        return load_tle_file(str(path))
    return load_constellation(args.constellation)


def _table(rows: List[dict]) -> str:
    head = (
        f"{'#':>3}  {'NAME':<20} {'NORAD':>6} {'LAT':>8} {'LON':>9} {'ALT[km]':>8} "
        f"{'ELEV':>8} {'AZ':>8} {'RANGE[km]':>11} {'RR[km/s]':>9} {'DOP[Hz]':>9}"
    )
    lines = [head, "-" * len(head)]
    for i, row in enumerate(rows, 1):
        if row.get("error_code"):
            lines.append(
                f"{i:>3}  {row['name'][:20]:<20} {row['norad_id']:>6} "
                f"SGP4 error {row['error_code']}  {row['error_message']}"
            )
            continue
        dop = f"{row['doppler_hz']:>9.1f}" if row.get("doppler_hz") is not None else f"{'-':>9}"
        lines.append(
            f"{i:>3}  {row['name'][:20]:<20} {row['norad_id']:>6} "
            f"{row['subpoint_lat_deg']:>8.4f} {row['subpoint_lon_deg']:>9.4f} "
            f"{row['alt_km']:>8.3f} {row['elevation_deg']:>8.4f} "
            f"{row['azimuth_deg']:>8.4f} {row['range_km']:>11.3f} "
            f"{row['range_rate_km_s']:>9.4f} {dop}"
        )
    return "\n".join(lines)


def run(args) -> int:
    station = Station.parse(args.station)
    when = parse_utc(args.at)
    records = _load(args)
    if args.limit is not None:
        if args.limit <= 0:
            raise ValueError("--limit 必须为正整数")
        records = records[: args.limit]

    rows = []
    station_xyz = station.ecef_km
    to_enu = enu_rotation(station.lat_deg, station.lon_deg)
    failed = 0
    for record in records:
        state = SGP4Propagator(record).propagate(when)
        if not state.ok:
            failed += 1
            rows.append({
                "name": record.name, "norad_id": record.norad_id,
                "error_code": state.error_code,
                "error_message": state.error_message,
            })
            continue
        r_ecef, v_ecef = teme_to_ecef(state.position_km, state.velocity_km_s, when)
        look = look_angles(r_ecef, v_ecef, station)
        sub = ecef_to_geodetic(r_ecef)
        # Satellite ECEF is geocentric. ENU describes the station-to-satellite vector.
        enu = to_enu @ (r_ecef - station_xyz)
        row = {
            "name": record.name,
            "norad_id": record.norad_id,
            "tle_epoch_utc": record.epoch_iso,
            "ecef_x_km": float(r_ecef[0]),
            "ecef_y_km": float(r_ecef[1]),
            "ecef_z_km": float(r_ecef[2]),
            "enu_east_km": float(enu[0]),
            "enu_north_km": float(enu[1]),
            "enu_up_km": float(enu[2]),
            "latitude_deg": float(sub[0]),
            "longitude_deg": float(sub[1]),
            "alt_km": float(sub[2]),
            "elevation_deg": look.elevation_deg,
            "azimuth_deg": look.azimuth_deg,
            "range_km": look.range_km,
            "range_rate_km_s": look.range_rate_km_s,
            "doppler_hz": (
                doppler_hz(look.range_rate_km_s, args.freq) if args.freq else None
            ),
            "error_code": 0,
        }
        # M4/M5 需要星下点，这里统一字段名
        row["subpoint_lat_deg"] = row["latitude_deg"]
        row["subpoint_lon_deg"] = row["longitude_deg"]
        rows.append(row)

    payload = {
        "module": "M2",
        "frame": {"input": "TEME", "output": ["ECEF", "ENU"]},
        "units": {"position": "km", "angle": "deg", "range_rate": "km/s"},
        "time_utc": when.isoformat().replace("+00:00", "Z"),
        "station": station.to_dict(),
        "count": len(rows),
        "failed": failed,
        "satellites": rows,
    }
    if args.json_path:
        Path(args.json_path).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.csv_path:
        fields = [
            "name", "norad_id", "subpoint_lat_deg", "subpoint_lon_deg", "alt_km",
            "elevation_deg", "azimuth_deg", "range_km", "range_rate_km_s", "doppler_hz",
            "ecef_x_km", "ecef_y_km", "ecef_z_km",
            "enu_east_km", "enu_north_km", "enu_up_km", "error_code", "error_message",
        ]
        with open(args.csv_path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow({
                    k: (f"{row[k]:.6f}" if isinstance(row.get(k), float) else row.get(k))
                    for k in fields
                })
    if not args.quiet:
        print(
            f"# M2  TEME→ECEF→ENU  t={payload['time_utc']}  "
            f"station={station.lat_deg},{station.lon_deg},{station.alt_m}m  n={len(rows)}"
        )
        print(_table(rows))
    if failed:
        print(f"[警告] {failed}/{len(rows)} 颗传播失败", file=sys.stderr)
        if failed == len(rows):
            return EXIT_PROPAGATION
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
