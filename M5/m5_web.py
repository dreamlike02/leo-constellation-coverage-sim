# -*- coding: utf-8 -*-
"""M5：低轨星座覆盖可视化与 Web 交互（离线版）。

设计要点：
- **完全离线**：不加载任何在线地图瓦片/字体/CDN；世界陆地轮廓来自随项目
  提交的 Natural Earth 110m GeoJSON，用 Plotly 多边形绘制；
- 卫星位置、仰角、可见颗数全部由本地 M1–M4 代码实时计算；
- Starlink 为交互流畅只取前 2000 颗（界面与报告均注明）。

运行：
    python M5\\m5_web.py            # http://127.0.0.1:8050
    python M5\\m5_web.py --check    # 只做数据自检，不启动服务
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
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
    coverage_at_points, elevation_deg, grid_points, satellite_ecef_positions,
)
from spg.geometry import (  # noqa: E402
    DEFAULT_STATION, Station, ecef_to_geodetic, geodetic_to_ecef,
)
from spg.passes import find_passes  # noqa: E402
from spg.propagate import SGP4Propagator  # noqa: E402

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
GEOJSON = ASSETS / "ne_110m_land.geojson"

STATION = Station(*DEFAULT_STATION, name="Shenzhen")
HOURS = 24.0
STEP_S = 300.0
N_TIMES = int(HOURS * 3600 / STEP_S) + 1

#: 为交互流畅，Starlink 只取前 N 颗；Iridium/OneWeb 全量。
SAT_LIMIT = {"iridium": None, "oneweb": None, "starlink": 2000}

COLORS = {"iridium": "#1f77b4", "oneweb": "#2ca02c", "starlink": "#ff7f0e"}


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


class ConstellationData:
    """一个星座在 24 h / 5 min 网格上的预计算数据。"""

    def __init__(self, key: str, times, records=None):
        self.key = key
        self.times = times
        records = records if records is not None else load_constellation(key)
        limit = SAT_LIMIT.get(key)
        self.records = records[:limit] if limit else records
        self.positions = satellite_ecef_positions(self.records, times)  # (N,T,3)
        lat, lon, alt = ecef_to_geodetic(self.positions)
        self.lat, self.lon, self.alt = lat, lon, alt
        station_ecef = STATION.ecef_km
        lat_r, lon_r = np.radians(STATION.lat_deg), np.radians(STATION.lon_deg)
        up = np.array([
            np.cos(lat_r) * np.cos(lon_r),
            np.cos(lat_r) * np.sin(lon_r),
            np.sin(lat_r),
        ])
        self.elev = elevation_deg(self.positions, station_ecef, up)  # (N,T)
        self.names = [r.name for r in self.records]
        self.norad = [r.norad_id for r in self.records]
        self.passes = self._pass_table()

    def _pass_table(self):
        """用第一颗卫星单独做一次 60 s 精细扫描，生成过境表。"""
        record = self.records[0]
        prop = SGP4Propagator(record)
        start = self.times[0]
        fine = [start + timedelta(seconds=60 * i) for i in range(1441)]
        elevs = []
        for when in fine:
            state = prop.propagate(when)
            if not state.ok:
                elevs.append(-90.0)
                continue
            # 复用单点几何
            from spg.geometry import look_angles, teme_to_ecef
            r, v = teme_to_ecef(state.position_km, state.velocity_km_s, when)
            elevs.append(look_angles(r, v, STATION).elevation_deg)
        passes = find_passes(fine, elevs, threshold_deg=0.0,
                             evaluator=None, tol_s=1.0)
        rows = []
        for p in passes:
            rows.append({
                "AOS (UTC)": p.aos.strftime("%m-%d %H:%M:%S"),
                "TCA (UTC)": p.tca.strftime("%m-%d %H:%M:%S"),
                "LOS (UTC)": p.los.strftime("%m-%d %H:%M:%S"),
                "最大仰角": f"{p.max_elevation_deg:.1f}°",
                "时长": f"{p.duration_s/60:.1f} min",
            })
        return rows

    def visible_mask(self, index: int, threshold: float) -> np.ndarray:
        return self.elev[:, index] >= threshold

    def count_series(self, threshold: float) -> np.ndarray:
        return np.sum(self.elev >= threshold, axis=0)


def _times(start):
    return [start + timedelta(seconds=STEP_S * i) for i in range(N_TIMES)]


def build_data():
    keys = ["iridium", "oneweb", "starlink"]
    raw = {k: load_constellation(k) for k in keys}
    start = max(r.epoch for recs in raw.values() for r in recs)
    times = _times(start)
    data = {k: ConstellationData(k, times, raw[k]) for k in keys}
    return start, times, data, raw


print("M5: 预计算三星座 24h 数据（首次启动约需数秒）...", flush=True)
START, TIMES, DATA, RAW = build_data()
print(f"M5: 数据就绪，起点 {START.isoformat()}", flush=True)

# 区域覆盖（OneWeb，2° 网格，5 min 步长）
GRID_LATS, GRID_LONS = grid_points(18.0, 28.0, 105.0, 122.0, 2.0)
REGION = coverage_at_points(RAW["oneweb"], TIMES, GRID_LATS, GRID_LONS, 0.0)

app = Dash(__name__, title="低轨星座覆盖仿真 M5", update_title=None)
server = app.server

CARD_STYLE = {
    "display": "inline-block", "width": "23%", "margin": "0 1% 0 0",
    "padding": "10px 14px", "background": "#ffffff", "borderRadius": "10px",
    "boxShadow": "0 1px 4px rgba(0,0,0,0.12)", "verticalAlign": "top",
}

app.layout = html.Div(
    style={"fontFamily": "Segoe UI, Microsoft YaHei, sans-serif",
           "background": "#f4f6f9", "padding": "18px 22px", "color": "#1c2733"},
    children=[
        html.H1("低轨卫星星座实时覆盖仿真系统", style={"margin": "0 0 4px 0"}),
        html.Div(
            "主题一 M5 · 离线视图（不加载在线地图瓦片） · 数据快照 "
            f"{START.strftime('%Y-%m-%d')} · 深圳 22.5°N, 114.0°E",
            style={"color": "#5b6b7c", "marginBottom": "14px"},
        ),
        html.Div(
            style={"display": "flex", "gap": "18px", "alignItems": "flex-end",
                   "flexWrap": "wrap", "marginBottom": "12px"},
            children=[
                html.Div([
                    html.Label("星座"),
                    dcc.Dropdown(
                        id="const", value="oneweb", clearable=False,
                        options=[
                            {"label": "Iridium（80）", "value": "iridium"},
                            {"label": "OneWeb（651）", "value": "oneweb"},
                            {"label": "Starlink（前 2000）", "value": "starlink"},
                        ],
                        style={"width": "210px"},
                    ),
                ]),
                html.Div([
                    html.Label("仰角门限：0°"),
                    dcc.Slider(id="elev", min=0, max=30, step=1, value=0,
                               marks={0: "0°", 10: "10°", 20: "20°", 30: "30°"},
                               tooltip={"placement": "bottom"}),
                ], style={"width": "320px"}),
                html.Div([
                    html.Label("时间（UTC）"),
                    dcc.Slider(
                        id="time", min=0, max=N_TIMES - 1, step=1, value=0,
                        marks={i: f"{i//12:02d}:00" for i in range(0, N_TIMES, 24)},
                        tooltip={"placement": "bottom"},
                    ),
                ], style={"flex": "1", "minWidth": "360px"}),
                html.Button("▶ 播放", id="play", n_clicks=0,
                            style={"padding": "8px 14px", "cursor": "pointer"}),
                dcc.Interval(id="tick", interval=1200, disabled=True),
            ],
        ),
        html.Div(id="kpi", style={"marginBottom": "12px"}),
        html.Div(
            style={"display": "flex", "gap": "14px", "flexWrap": "wrap"},
            children=[
                html.Div(dcc.Graph(id="map", style={"height": "520px"}),
                         style={"flex": "2 1 620px", "background": "#fff",
                                "borderRadius": "10px", "padding": "6px"}),
                html.Div([
                    dcc.Graph(id="heat", style={"height": "330px"}),
                    dash_table.DataTable(
                        id="pass-table",
                        columns=[{"name": c, "id": c} for c in
                                 ["AOS (UTC)", "TCA (UTC)", "LOS (UTC)", "最大仰角", "时长"]],
                        data=[],
                        style_cell={"fontSize": 11, "padding": "3px 5px",
                                    "textAlign": "center"},
                        style_header={"fontWeight": "bold", "fontSize": 11},
                        style_table={"maxHeight": "170px", "overflowY": "auto"},
                    ),
                ], style={"flex": "1 1 360px", "background": "#fff",
                          "borderRadius": "10px", "padding": "8px"}),
            ],
        ),
        html.Div(dcc.Graph(id="series", style={"height": "260px"}),
                 style={"marginTop": "14px", "background": "#fff",
                        "borderRadius": "10px", "padding": "6px"}),
        html.Div(id="time-label", style={"marginTop": "8px", "color": "#5b6b7c"}),
    ],
)


def _base_map(title: str, extra_traces):
    fig = go.Figure(data=LAND_TRACES + extra_traces)
    fig.update_layout(
        title=title,
        margin=dict(l=10, r=10, t=40, b=10),
        xaxis=dict(range=[-180, 180], showgrid=True, zeroline=False,
                   title="Longitude [deg]"),
        yaxis=dict(range=[-90, 90], showgrid=True, zeroline=False,
                   title="Latitude [deg]", scaleanchor="x", scaleratio=1),
        showlegend=False,
        paper_bgcolor="white",
        plot_bgcolor="white",
    )
    return fig


@app.callback(
    Output("map", "figure"),
    Output("heat", "figure"),
    Output("series", "figure"),
    Output("kpi", "children"),
    Output("pass-table", "data"),
    Output("time-label", "children"),
    Input("const", "value"),
    Input("time", "value"),
    Input("elev", "value"),
)
def update_view(const, index, threshold):
    data = DATA[const]
    when = TIMES[int(index)]
    visible = data.visible_mask(int(index), threshold)

    # ---- 地图 ----
    sat_trace = go.Scattergl(
        x=data.lon[:, index], y=data.lat[:, index], mode="markers",
        marker=dict(
            size=np.where(visible, 5, 3),
            color=np.where(visible, COLORS[const], "rgba(160,160,160,0.35)"),
        ),
        text=[f"{n} (#{i})" for n, i in zip(data.names, data.norad)],
        hoverinfo="text", name="satellites",
    )
    station_trace = go.Scatter(
        x=[STATION.lon_deg], y=[STATION.lat_deg], mode="markers+text",
        marker=dict(symbol="star", size=14, color="#d62728"),
        text=["深圳"], textposition="top center", hoverinfo="text",
        name="station",
    )
    map_fig = _base_map(
        f"{const.upper()} sub-satellite points · {when.strftime('%Y-%m-%d %H:%M UTC')}",
        [sat_trace, station_trace],
    )

    # ---- 区域热力图 ----
    heat_trace = go.Scatter(
        x=REGION.lon_deg, y=REGION.lat_deg, mode="markers",
        marker=dict(
            size=13, color=REGION.mean_visible, colorscale="Viridis",
            showscale=True, colorbar=dict(title="颗"),
            line=dict(width=0),
        ),
        text=[f"{la:.0f}N {lo:.0f}E：{v:.1f} 颗" for la, lo, v in
              zip(REGION.lat_deg, REGION.lon_deg, REGION.mean_visible)],
        hoverinfo="text",
    )
    heat_fig = _base_map("OneWeb 区域平均可见数（24 h，2° 网格）", [heat_trace])
    heat_fig.update_layout(height=330, margin=dict(l=5, r=5, t=36, b=5))

    # ---- 可见颗数时间序列 ----
    series = data.count_series(threshold)
    series_fig = go.Figure()
    series_fig.add_trace(go.Scatter(
        x=[(t - TIMES[0]).total_seconds() / 3600.0 for t in TIMES],
        y=series, mode="lines", line=dict(color=COLORS[const], width=1.6),
        name="visible",
    ))
    series_fig.add_vline(x=(when - TIMES[0]).total_seconds() / 3600.0,
                         line_dash="dash", line_color="#d62728")
    series_fig.update_layout(
        title=f"{const.upper()} 可见颗数（仰角 ≥ {threshold}°）",
        xaxis_title="Hours since window start", yaxis_title="Satellites",
        margin=dict(l=40, r=10, t=40, b=30), height=260,
        paper_bgcolor="white", plot_bgcolor="white", showlegend=False,
    )

    # ---- KPI ----
    count = int(visible.sum())
    if count:
        idx = int(np.argmax(data.elev[:, index]))
        best_elev = float(data.elev[idx, index])
        best_name = data.names[idx]
        d = data.positions[:, index, :] - STATION.ecef_km
        ranges = np.linalg.norm(d, axis=1)
        nearest = int(np.argmin(ranges))
        kpi = [
            _card("可见卫星数", f"{count}", f"仰角 ≥ {threshold}°"),
            _card("最高仰角", f"{best_elev:.1f}°", best_name),
            _card("最近卫星", f"{ranges[nearest]:.0f} km", data.names[nearest]),
            _card("星座规模", f"{len(data.records)}", data.key.upper()),
        ]
    else:
        kpi = [
            _card("可见卫星数", "0", f"仰角 ≥ {threshold}°"),
            _card("最高仰角", "—", ""),
            _card("最近卫星", "—", ""),
            _card("星座规模", f"{len(data.records)}", data.key.upper()),
        ]

    label = (f"当前时刻：{when.strftime('%Y-%m-%d %H:%M:%S')} UTC　|　"
             f"窗口：{TIMES[0].strftime('%m-%d %H:%M')} – "
             f"{TIMES[-1].strftime('%m-%d %H:%M')} UTC　|　"
             f"过境表：{data.names[0]}")
    return map_fig, heat_fig, series_fig, kpi, data.passes, label


def _card(title, value, sub):
    return html.Div(
        style=CARD_STYLE,
        children=[
            html.Div(title, style={"fontSize": "12px", "color": "#5b6b7c"}),
            html.Div(value, style={"fontSize": "24px", "fontWeight": "600"}),
            html.Div(sub, style={"fontSize": "11px", "color": "#5b6b7c"}),
        ],
    )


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
