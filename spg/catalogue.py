# -*- coding: utf-8 -*-
"""星座目录：CelesTrak 分组定义、下载、本地缓存与元数据。

M1 的“数据入口”。设计上把“取数据”和“算轨道”分开：
- 下载失败时给出可操作的原因（CelesTrak 改名、限流、无网络）；
- 本地缓存保证离线可复现（data/tle/*.tle 已随项目提交）。
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .tle import TLE, TLEError, load_tle_file, parse_tle_text

__all__ = [
    "CatalogError",
    "Constellation",
    "CONSTELLATIONS",
    "resolve_constellation",
    "fetch_constellation",
    "load_constellation",
    "read_meta",
    "data_dir",
]

UTC = timezone.utc
BASE_URL = "https://celestrak.org/NORAD/elements/gp.php"
USER_AGENT = "spg-m1-tle-sgp4/1.0 (course project; +python-urllib)"

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data" / "tle"


def data_dir() -> Path:
    """返回默认 TLE 数据目录（随项目提交）。"""
    return DEFAULT_DATA_DIR


@dataclass(frozen=True)
class Constellation:
    key: str
    display_name: str
    group: str                 # CelesTrak GROUP 参数
    aliases: tuple = ()
    doc_period_min: float = 0.0     # Reference period used for validation
    doc_count: Optional[int] = None  # 文档成文时的卫星数，仅用于对照

    @property
    def url(self) -> str:
        return f"{BASE_URL}?GROUP={self.group}&FORMAT=TLE"


CONSTELLATIONS: Dict[str, Constellation] = {
    "iridium": Constellation(
        key="iridium",
        display_name="Iridium",
        # 2026-10 起 CelesTrak 的 GROUP=iridium 已返回 "not found"，
        # 现行分组名为 iridium-NEXT（见 reports/M1 异常记录 A1）。
        group="iridium-NEXT",
        aliases=("iridium-next", "iridiumnext", "iridium_next"),
        doc_period_min=101.0,
        doc_count=None,
    ),
    "starlink": Constellation(
        key="starlink",
        display_name="Starlink",
        group="starlink",
        doc_period_min=94.0,
        doc_count=None,
    ),
    "oneweb": Constellation(
        key="oneweb",
        display_name="OneWeb",
        group="oneweb",
        aliases=("one-web",),
        doc_period_min=109.3,
        doc_count=648,
    ),
}

_ALIAS_MAP = {}
for _c in CONSTELLATIONS.values():
    _ALIAS_MAP[_c.key] = _c.key
    for _a in _c.aliases:
        _ALIAS_MAP[_a] = _c.key


class CatalogError(RuntimeError):
    """TLE 目录不可用（下载失败、限流、内容非法、本地缺失）。"""


def resolve_constellation(name: str) -> Constellation:
    """把用户输入（含别名、大小写）解析成星座定义。"""
    key = (name or "").strip().lower()
    if key.endswith(".tle"):
        key = key[:-4]
    canon = _ALIAS_MAP.get(key)
    if canon is None:
        valid = ", ".join(sorted(CONSTELLATIONS))
        raise CatalogError(f"未知星座 {name!r}，可选：{valid}")
    return CONSTELLATIONS[canon]


def _fetch_text(url: str, timeout: float = 60.0) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:  # pragma: no cover
            pass
        hint = _explain_http_error(body)
        raise CatalogError(f"下载 {url} 失败：HTTP {exc.code}。{hint}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CatalogError(
            f"下载 {url} 失败：{exc}。请检查网络，或使用 --offline 读取本地缓存。"
        ) from exc
    text = payload.decode("utf-8", "replace")
    if not text.strip():
        raise CatalogError(f"下载 {url} 返回空内容")
    return text


def _explain_http_error(body: str) -> str:
    """把 CelesTrak 的纯文本错误翻译成可操作提示。"""
    body = (body or "").strip()
    if "not updated since" in body or "once every 2 hours" in body:
        return (
            "CelesTrak 对该分组做了 2 小时一次的限流（原文：" + body.replace("\n", " ") + "）。"
            "请稍后重试，或直接使用随项目提交的本地 TLE 缓存。"
        )
    if "not found" in body:
        return f"CelesTrak 分组名可能已变更（原文：{body}）。"
    if body:
        return f"服务器返回：{body[:200]}"
    return ""


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with open(part, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(part, path)


def _meta_path(directory: Path) -> Path:
    return directory / "catalog_meta.json"


def read_meta(directory: Optional[Path] = None) -> dict:
    """读取下载元数据；不存在时返回空字典。"""
    directory = Path(directory) if directory else DEFAULT_DATA_DIR
    path = _meta_path(directory)
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        return {}


def _update_meta(directory: Path, constellation: Constellation,
                 count: int, records: List[TLE], source_url: str) -> None:
    meta = read_meta(directory)
    epochs = sorted(r.epoch for r in records)
    meta[constellation.key] = {
        "display_name": constellation.display_name,
        "source_url": source_url,
        "group": constellation.group,
        "fetched_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": count,
        "epoch_min_utc": epochs[0].strftime("%Y-%m-%dT%H:%M:%SZ") if epochs else None,
        "epoch_max_utc": epochs[-1].strftime("%Y-%m-%dT%H:%M:%SZ") if epochs else None,
    }
    _atomic_write(_meta_path(directory), json.dumps(meta, ensure_ascii=False, indent=2))


def fetch_constellation(
    name: str,
    directory: Optional[Path] = None,
    *,
    timeout: float = 90.0,
) -> List[TLE]:
    """从 CelesTrak 下载一个星座的 TLE，写入缓存并更新元数据。

    成功后返回解析后的记录；失败抛 :class:`CatalogError`（含原因）。
    """
    directory = Path(directory) if directory else DEFAULT_DATA_DIR
    constellation = resolve_constellation(name)
    text = _fetch_text(constellation.url, timeout=timeout)
    if not text.lstrip().startswith(("1 ", "2 ")) and "Invalid query" in text:
        raise CatalogError(
            f"CelesTrak 拒绝查询 {constellation.group!r}：{text.strip()[:200]}"
        )
    try:
        records = parse_tle_text(text)
    except TLEError as exc:
        raise CatalogError(
            f"{constellation.display_name} TLE 内容解析失败：{exc}"
        ) from exc
    if not records:
        raise CatalogError(
            f"{constellation.display_name} 下载内容中没有 TLE 记录：{text[:200]!r}"
        )
    # 统一换行，便于 diff 与复现。
    normalized = "\n".join(
        line for rec in records for line in (rec.name, rec.line1, rec.line2)
        if line
    ) + "\n"
    _atomic_write(directory / f"{constellation.key}.tle", normalized)
    _update_meta(directory, constellation, len(records), records, constellation.url)
    return records


def load_constellation(
    name: str,
    directory: Optional[Path] = None,
    *,
    refresh: bool = False,
    offline: bool = False,
    timeout: float = 90.0,
) -> List[TLE]:
    """加载星座 TLE：优先本地缓存，``refresh`` 时重新下载。

    ``offline=True`` 时绝不联网，缓存缺失直接报错。
    """
    directory = Path(directory) if directory else DEFAULT_DATA_DIR
    constellation = resolve_constellation(name)
    path = directory / f"{constellation.key}.tle"
    if refresh and not offline:
        return fetch_constellation(name, directory, timeout=timeout)
    if path.exists() and path.stat().st_size > 0:
        try:
            records = load_tle_file(str(path))
        except (TLEError, OSError) as exc:
            if offline:
                raise CatalogError(f"本地 TLE 缓存损坏：{path}（{exc}）") from exc
            records = []
        if records:
            return records
    if offline:
        raise CatalogError(
            f"离线模式下找不到可用缓存：{path}。请先联网执行一次 `--refresh`。"
        )
    return fetch_constellation(name, directory, timeout=timeout)


def filter_by_name(records: List[TLE], pattern: str) -> List[TLE]:
    """按名称正则筛选（供测试/调试使用）。"""
    rx = re.compile(pattern, re.IGNORECASE)
    return [r for r in records if rx.search(r.name)]
