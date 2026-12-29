# -*- coding: utf-8 -*-
"""M5：低轨星座覆盖可视化与 Web 交互（离线版）。

设计要点：
- **完全离线**：不加载任何在线地图瓦片/字体/CDN；世界陆地轮廓来自随项目
  提交的 Natural Earth 110m GeoJSON，用 Plotly 多边形绘制；
- 卫星位置、仰角、可见颗数全部由本地 M1–M4 代码实时计算；
- 三个星座均使用完整目录。

运行：
    python M5\\m5_web.py            # http://127.0.0.1:8050
    python M5\\m5_web.py --check    # 只做数据自检，不启动服务
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parent.parent
for _p in (_ROOT, _ROOT / ".pylibs"):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from dash import Dash, Input, Output, State, dash_table, dcc, html  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from spg.catalogue import load_constellation  # noqa: E402
from spg.coverage import (  # noqa: E402
    regional_means, station_elevations, grid_points, satellite_ecef_positions,
)
from spg.geometry import (  # noqa: E402
    DEFAULT_STATION, Station, ecef_to_geodetic,
)
from spg.tracking import Track  # noqa: E402

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
GEOJSON = ASSETS / "ne_110m_land.geojson"

STATION = Station(*DEFAULT_STATION, name="Shenzhen")
HOURS = 24.0
STEP_S = 300.0
N_TIMES = int(HOURS * 3600 / STEP_S) + 1

COLORS = {"iridium": "#2460ae", "oneweb": "#008671", "starlink": "#c86011"}


def _load_land():
    """把 GeoJSON 转成 Plotly 多边形 trace 列表（离线底图）。"""
    with open(GEOJSON, "r", encoding="utf-8") as fh:
        geo = json.load(fh)
    traces = []
    for feature in geo.get("features", []):
        geom = feature.get("geometry", {})
        coords = geom.get("coordinates", [])
        if geom.get("type") == "Polygon":
            polygons = [coords]
        elif geom.get("type") == "MultiPolygon":
            polygons = coords
        else:
            continue
        for polygon in polygons:
            for ring in polygon[:1]:
                if len(ring) < 4:
                    continue
                xs = [p[0] for p in ring]
                ys = [p[1] for p in ring]
                traces.append(go.Scatter(
                    x=xs, y=ys, mode="lines", fill="toself",
                    fillcolor="rgba(210,210,210,0.55)",
                    line=dict(color="rgba(120,120,120,0.5)", width=0.5),
                    hoverinfo="skip", showlegend=False,
                ))
    return traces


LAND_TRACES = _load_land()


GRID_LATS, GRID_LONS = grid_points(18.0, 28.0, 105.0, 122.0, 2.0)


class ConstellationData:
    """One full catalogue, sampled every five minutes. Events use a separate 10 s grid."""

    def __init__(self, key, times, records):
        self.key = key
        self.records = records
        self.positions = satellite_ecef_positions(records, times)
        self.elev = station_elevations(self.positions, *DEFAULT_STATION)
        self.names = [r.name for r in records]
        self.region = regional_means(self.positions, GRID_LATS, GRID_LONS, STATION.alt_m)
        fine = [times[0] + timedelta(seconds=i * 10) for i in range(8641)]
        self.track = Track(records[0], fine, STATION)

    @lru_cache(maxsize=93)
    def pass_table(self, threshold):
        return [{
            "AOS (UTC)": p.aos.strftime("%d %H:%M:%S"),
            "TCA (UTC)": p.tca.strftime("%d %H:%M:%S"),
            "LOS (UTC)": p.los.strftime("%d %H:%M:%S"),
            "最大仰角": f"{p.max_elevation_deg:.1f}°",
            "时长": f"{p.duration_s/60:.1f} min",
        } for p in self.track.passes(threshold)]

    @property
    def passes(self):
        return self.pass_table(0)

    def visible_mask(self, index, threshold):
        return self.elev[:, index] >= threshold

    def count_series(self, threshold):
        return np.sum(self.elev >= threshold, axis=0)


def build_data():
    raw = {k: load_constellation(k, offline=True) for k in COLORS}
    start = max(r.epoch for records in raw.values() for r in records)
    times = [start + timedelta(seconds=STEP_S * i) for i in range(N_TIMES)]
    data = {k: ConstellationData(k, times, records) for k, records in raw.items()}
    return start, times, data, raw


print("M5: 预计算三星座 24 h 数据…", flush=True)
START, TIMES, DATA, RAW = build_data()
NAMES = {"iridium": "Iridium", "oneweb": "OneWeb", "starlink": "Starlink"}
print(f"M5: 数据就绪，起点 {START.isoformat()}", flush=True)
app = Dash(__name__, title="低轨星座覆盖分析 | 深圳", update_title=None)
server = app.server


def graph(name, height):
    return dcc.Graph(id=name, style={"height": f"{height}px"},
                     config={"displayModeBar": False, "responsive": True})


app.layout = html.Div([
    html.Header([
        html.Div([html.Small("ORBIT ANALYSIS   /   SHENZHEN"),
                  html.H1("低轨卫星星座实时覆盖仿真系统")]),
        html.Div(["离线视图 · 轨道快照回放", html.Br(),
                  f"深圳站　22.5° N　114.0° E　10 m　·　{START:%Y-%m-%d}"], className="meta"),
    ]),
    html.Section([
        html.Div([html.Label("星座 · 全量目录"), dcc.Dropdown(
            id="const", value="oneweb", clearable=False, searchable=False,
            options=[{"label": f"{NAMES[k]}  ({len(v.records):,})", "value": k}
                     for k, v in DATA.items()])]),
        html.Div([html.Label("最低仰角"), dcc.Slider(
            id="elev", min=0, max=30, step=1, value=0, marks={i: f"{i}°" for i in range(0,31,10)},
            tooltip={"placement": "bottom"})]),
        html.Div([html.Label("仿真时间 · UTC"), dcc.Slider(
            id="time", min=0, max=N_TIMES-1, step=1, value=0,
            marks={i: TIMES[i].strftime("%H:%M") for i in range(0, N_TIMES, 48)})]),
        html.Button("▶ 播放", id="play", n_clicks=0),
        dcc.Interval(id="tick", interval=1200, disabled=True),
    ], className="controls"),
    html.Div(id="time-label", className="status"),
    html.Section(id="kpi", className="cards"),
    html.Section([
        html.Div([graph("map", 377), graph("series", 191)], className="panel"),
        html.Div([graph("heat", 300),
                  html.H3(id="pass-label"),
                  dash_table.DataTable(id="pass-table",
                    columns=[{"name": c, "id": c} for c in
                             ["AOS (UTC)", "TCA (UTC)", "LOS (UTC)", "最大仰角", "时长"]],
                    data=[], style_cell={"fontSize": 12, "padding": "7px 3px",
                        "fontFamily": "inherit", "border": "0", "textAlign": "center"},
                    style_header={"fontWeight": "bold", "backgroundColor": "#edf4f6"},
                    style_data_conditional=[{"if":{"row_index":"odd"},"backgroundColor":"#f6f9fb"}],
                    style_table={"maxHeight": "177px", "overflowY": "auto"}),
                  html.P("表中时间为日和时分秒。AOS 为升起，TCA 为最近接近，LOS 为落下。"),
                 ], className="panel"),
    ], className="plots"),
    html.Footer("地图与曲线每帧 5 分钟 · 区域图统计 54 个网格点的全天均值 · 过境搜索步长 10 秒 · 仅计算几何可见性")
], className="dashboard")


def _card(title, value, sub):
    return html.Div([html.Label(title), html.Strong(value), html.Small(sub)])


def _layout(fig, title, **kwargs):
    fig.update_layout(title=dict(text=title, x=0.035, font=dict(size=15)),
                      margin=dict(l=45, r=25, t=50, b=38), showlegend=False,
                      font=dict(family="Segoe UI, Microsoft YaHei, sans-serif", color="#24435c", size=11),
                      paper_bgcolor="white", plot_bgcolor="#f5f9fb", **kwargs)
    return fig


def update_view(const, index, threshold):
    index, threshold = int(index), int(threshold)
    data, when, name = DATA[const], TIMES[index], NAMES[const]
    visible = data.visible_mask(index, threshold)
    pos = data.positions[:, index]
    lat, lon, _ = ecef_to_geodetic(pos)
    valid = np.isfinite(lat) & np.isfinite(lon)
    world = go.Figure(data=LAND_TRACES)
    world.add_trace(go.Scattergl(x=lon[valid & ~visible], y=lat[valid & ~visible],
                    mode="markers", marker=dict(size=3, color="rgba(81,107,128,0.32)"),
                    hoverinfo="skip"))
    world.add_trace(go.Scattergl(x=lon[visible], y=lat[visible], mode="markers",
                    text=[data.names[i] for i in np.flatnonzero(visible)], hoverinfo="text",
                    marker=dict(size=6, color=COLORS[const])))
    world.add_trace(go.Scatter(x=[STATION.lon_deg], y=[STATION.lat_deg], mode="markers+text",
                    marker=dict(symbol="star", size=13, color="#c02049"), text=["深圳"],
                    textposition="top center", hoverinfo="text"))
    _layout(world, f"{name} 星下点　·　彩色为可见卫星　·　{when:%m-%d %H:%M} UTC",
            xaxis=dict(range=[-180,180], dtick=60, ticksuffix="°", constrain="domain"),
            yaxis=dict(range=[-90,90], dtick=30, ticksuffix="°", scaleanchor="x", constrain="domain"),
            uirevision="earth")

    heat = go.Figure(go.Heatmap(x=np.unique(GRID_LONS), y=np.unique(GRID_LATS),
        z=data.region[threshold].reshape(len(np.unique(GRID_LATS)), -1),
        colorscale="Viridis", colorbar=dict(thickness=12, tickformat=".2f"),
        hovertemplate="%{y}°N, %{x}°E<br>平均 %{z:.2f} 颗<extra></extra>"))
    _layout(heat, f"{name} 南方区域平均可见数　·　≥ {threshold}°",
            xaxis=dict(ticksuffix="°E", dtick=4, tick0=105),
            yaxis=dict(ticksuffix="°N", dtick=2))

    series = data.count_series(threshold)
    chart = go.Figure(go.Scatter(x=TIMES, y=series, mode="lines", fill="tozeroy",
        line=dict(color=COLORS[const], width=1.6),
        hovertemplate="%{x|%m-%d %H:%M} UTC · %{y} 颗<extra></extra>"))
    chart.add_vline(x=when, line_dash="dot", line_color="#c02049")
    _layout(chart, f"深圳站可见数　·　≥ {threshold}°　·　UTC",
            xaxis=dict(tickformat="%H:%M"), yaxis=dict(rangemode="tozero"))
    count = int(visible.sum())
    best, nearest, best_name, near_name = "—", "—", "无可见卫星", "无可见卫星"
    if count:
        idx = int(np.argmax(data.elev[:, index]))
        best, best_name = f"{data.elev[idx, index]:.1f}°", data.names[idx]
        ranges = np.linalg.norm(pos - STATION.ecef_km, axis=1)
        near = int(np.argmin(np.where(visible, ranges, np.inf)))
        nearest, near_name = f"{ranges[near]:,.0f} km", data.names[near]
    cards = [
        _card("当前可见卫星", str(count), f"{name} · 仰角 ≥ {threshold}°"),
        _card("最高仰角", best, best_name),
        _card("最近可见卫星", nearest, near_name),
        _card("24 h 采样覆盖率", f"{np.mean(series > 0):.2%}", f"平均可见 {series.mean():.2f} 颗"),
    ]
    label = (f"{when:%Y-%m-%d %H:%M:%S} UTC　 /　{index + 1} of {N_TIMES}　"
             f"·　窗口 {START:%m-%d %H:%M} 至 {TIMES[-1]:%m-%d %H:%M} UTC")
    return world, heat, chart, cards, data.pass_table(threshold), label


@app.callback(
    Output("map", "figure"), Output("heat", "figure"), Output("series", "figure"),
    Output("kpi", "children"), Output("pass-table", "data"), Output("time-label", "children"),
    Output("pass-label", "children"),
    Input("const", "value"), Input("time", "value"), Input("elev", "value"),
)
def render(const, index, threshold):
    out = update_view(const, index, threshold)
    label = f"{DATA[const].names[0]} 过境 · ≥ {threshold}° · {len(out[4])} 次"
    return (*out, label)


@app.callback(
    Output("tick", "disabled"),
    Output("play", "children"),
    Input("play", "n_clicks"),
    State("tick", "disabled"),
)
def toggle_play(n_clicks, disabled):
    if not n_clicks:
        return True, "▶ 播放"
    if disabled:
        return False, "⏸ 暂停"
    return True, "▶ 播放"


@app.callback(
    Output("time", "value"),
    Input("tick", "n_intervals"),
    State("time", "value"),
    prevent_initial_call=True,
)
def advance(_n, index):
    return (int(index or 0) + 1) % N_TIMES


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="M5 离线 Web 可视化")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8050)
    parser.add_argument("--check", action="store_true", help="只做数据自检")
    args = parser.parse_args(argv)

    if args.check:
        summary = {
            "start_utc": START.isoformat(),
            "points": N_TIMES,
            "constellations": {
                k: {"sats": len(v.records), "passes": len(v.passes)}
                for k, v in DATA.items()
            },
            "oneweb_visible_at_t0": int(
                DATA["oneweb"].visible_mask(0, 0.0).sum()
            ),
            "oneweb_region_points": len(GRID_LATS),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print(f"M5 Web: http://{args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
