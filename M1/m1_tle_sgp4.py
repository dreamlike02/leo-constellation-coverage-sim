# -*- coding: utf-8 -*-
"""主题一 M1：TLE 解析与 SGP4 轨道传播（命令行入口）。

用法示例::

    python m1_tle_sgp4.py --constellation iridium --at 2026-10-27T00:00:00Z --limit 5
    python m1_tle_sgp4.py --tle-file data/tle/iss.tle --at 2026-10-27T00:00:00Z
    python m1_tle_sgp4.py --constellation oneweb --summary
    python m1_tle_sgp4.py --constellation starlink --at now --json out.json --csv out.csv

输出：卫星列表（NORAD ID、名称、历元、根数）+ TEME 位置 [km]、速度 [km/s]。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

# 本模块位于 M1/，项目根目录在上一层；把根目录与 .pylibs 加入 sys.path，
# 这样既可以从任意目录运行，也可以复用共享的 spg 包。
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
_LIBS = _ROOT / ".pylibs"
if _LIBS.exists() and str(_LIBS) not in sys.path:
    sys.path.insert(0, str(_LIBS))

from spg.catalogue import (  # noqa: E402
    CONSTELLATIONS,
    CatalogError,
    load_constellation,
    resolve_constellation,
)
from spg.propagate import SGP4Propagator, StateVector  # noqa: E402
from spg.tle import TLE, TLEError, load_tle_file  # noqa: E402

UTC = timezone.utc

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_DATA = 3
EXIT_PROPAGATION = 4

#: 超过这个天数就提示 TLE 可能过期（SGP4 沿迹误差随时间增长）。
_STALE_DAYS = 7.0


def parse_time(text: str) -> datetime:
    """解析 ISO 8601 时刻；无时区时按 UTC 解释（项目统一使用 UTC）。"""
    value = text.strip()
    if value.lower() in ("now", "当前"):
        return datetime.now(UTC).replace(microsecond=0)
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"无法解析时间 {text!r}，请用 ISO 8601，例如 2026-10-27T00:00:00Z"
        ) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="m1_tle_sgp4.py",
        description="M1：TLE 解析 + SGP4 传播，输出 TEME 位置/速度",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "-c", "--constellation",
        choices=sorted(CONSTELLATIONS),
        help="星座名（iridium / starlink / oneweb）",
    )
    source.add_argument("-f", "--tle-file", help="本地 TLE 文件（2LE 或 3LE）")
    parser.add_argument(
        "-t", "--at", default="now",
        help="UTC 时刻，ISO 8601（默认 now，例：2026-10-27T00:00:00Z）",
    )
    parser.add_argument("-n", "--limit", type=int, default=None,
                        help="只输出前 N 颗卫星（按文件顺序）")
    parser.add_argument("--json", dest="json_path", help="结果写入 JSON 文件")
    parser.add_argument("--csv", dest="csv_path", help="结果写入 CSV 文件")
    parser.add_argument("--summary", action="store_true",
                        help="只打印星数与历元/周期统计，不传播")
    parser.add_argument("--refresh", action="store_true",
                        help="强制重新下载 TLE（忽略本地缓存）")
    parser.add_argument("--offline", action="store_true",
                        help="只用本地缓存，不联网")
    parser.add_argument("-q", "--quiet", action="store_true", help="不打印表格")
    return parser


def _load_records(args: argparse.Namespace) -> tuple[List[TLE], str]:
    """返回 (TLE 列表, 数据来源描述)。"""
    if args.tle_file:
        path = Path(args.tle_file)
        if not path.exists():
            raise CatalogError(f"TLE 文件不存在：{path}")
        records = load_tle_file(str(path))
        if not records:
            raise CatalogError(f"TLE 文件中没有记录：{path}")
        return records, f"file:{path}"
    records = load_constellation(
        args.constellation, refresh=args.refresh, offline=args.offline
    )
    key = resolve_constellation(args.constellation).key
    return records, f"constellation:{key}"


def _warn_if_stale(records: Iterable[TLE], when: datetime) -> None:
    ages = [(when - r.epoch).total_seconds() / 86400.0 for r in records]
    if not ages:
        return
    worst = max(ages, key=abs)
    if abs(worst) > _STALE_DAYS:
        direction = "过期" if worst > 0 else "超前"
        print(
            f"[警告] TLE 相对请求时刻{direction} {abs(worst):.1f} 天，"
            f"SGP4 沿迹误差会明显增大；建议 --refresh 获取最新根数。",
            file=sys.stderr,
        )


def _summary(records: List[TLE], source: str) -> dict:
    epochs = sorted(r.epoch for r in records)
    periods = sorted(r.period_minutes for r in records)
    median = periods[len(periods) // 2]
    return {
        "source": source,
        "count": len(records),
        "epoch_min_utc": epochs[0].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "epoch_max_utc": epochs[-1].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "period_min_minutes": round(periods[0], 3),
        "period_median_minutes": round(median, 3),
        "period_max_minutes": round(periods[-1], 3),
    }


def _format_table(rows: List[dict]) -> str:
    header = (
        f"{'#':>3}  {'NAME':<22} {'NORAD':>6} {'EPOCH(UTC)':<20} "
        f"{'INC':>7} {'ECC':>8} {'T[min]':>8} "
        f"{'X[km]':>11} {'Y[km]':>11} {'Z[km]':>11} "
        f"{'VX':>8} {'VY':>8} {'VZ':>8}"
    )
    lines = [header, "-" * len(header)]
    for i, row in enumerate(rows, 1):
        p = row["position_km"]
        v = row["velocity_km_s"]
        lines.append(
            f"{i:>3}  {row['name'][:22]:<22} {row['norad_id']:>6} "
            f"{row['tle_epoch_utc'][:19]:<20} "
            f"{row['inclination_deg']:>7.3f} {row['eccentricity']:>8.6f} "
            f"{row['period_minutes']:>8.2f} "
            f"{p[0]:>11.3f} {p[1]:>11.3f} {p[2]:>11.3f} "
            f"{v[0]:>8.4f} {v[1]:>8.4f} {v[2]:>8.4f}"
        )
    return "\n".join(lines)


def _write_json(path: str, payload: dict) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _write_csv(path: str, rows: List[dict]) -> None:
    fields = [
        "name", "norad_id", "tle_epoch_utc", "inclination_deg", "eccentricity",
        "period_minutes", "x_km", "y_km", "z_km",
        "vx_km_s", "vy_km_s", "vz_km_s", "error_code",
    ]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            p, v = row["position_km"], row["velocity_km_s"]
            writer.writerow({
                "name": row["name"],
                "norad_id": row["norad_id"],
                "tle_epoch_utc": row["tle_epoch_utc"],
                "inclination_deg": f"{row['inclination_deg']:.6f}",
                "eccentricity": f"{row['eccentricity']:.8f}",
                "period_minutes": f"{row['period_minutes']:.6f}",
                "x_km": f"{p[0]:.6f}", "y_km": f"{p[1]:.6f}", "z_km": f"{p[2]:.6f}",
                "vx_km_s": f"{v[0]:.9f}", "vy_km_s": f"{v[1]:.9f}", "vz_km_s": f"{v[2]:.9f}",
                "error_code": row["error_code"],
            })


def run(args: argparse.Namespace) -> int:
    records, source = _load_records(args)
    if args.summary:
        summary = _summary(records, source)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return EXIT_OK

    when = parse_time(args.at)
    if args.limit is not None:
        if args.limit <= 0:
            raise ValueError("--limit 必须为正整数")
        records = records[: args.limit]
    _warn_if_stale(records, when)

    rows: List[dict] = []
    failed = 0
    for record in records:
        propagator = SGP4Propagator(record)
        state: StateVector = propagator.propagate(when)
        row = record.to_dict()
        row.update(state.to_dict())
        row["tle_epoch_utc"] = record.epoch_iso
        rows.append(row)
        if not state.ok:
            failed += 1

    payload = {
        "module": "M1",
        "frame": "TEME",
        "units": {"position": "km", "velocity": "km/s", "angle": "deg"},
        "requested_time_utc": when.isoformat().replace("+00:00", "Z"),
        "source": source,
        "count": len(rows),
        "failed": failed,
        "satellites": rows,
    }
    if args.json_path:
        _write_json(args.json_path, payload)
    if args.csv_path:
        _write_csv(args.csv_path, rows)
    if not args.quiet:
        print(
            f"# M1 SGP4  TEME  t={payload['requested_time_utc']}  "
            f"source={source}  n={len(rows)}  failed={failed}"
        )
        print(_format_table(rows))

    if failed:
        level = "错误" if failed == len(rows) else "警告"
        print(
            f"[{level}] {failed}/{len(rows)} 颗卫星传播失败（错误码见 JSON/CSV），"
            f"其余结果仍有效。",
            file=sys.stderr,
        )
        if failed == len(rows):
            return EXIT_PROPAGATION
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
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
    except KeyboardInterrupt:  # pragma: no cover
        print("已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
