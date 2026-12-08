"""分頁 1：全台分店紅黃綠燈監控地圖與去灌水星等總覽模組（UI 前端）。

對應 SPEC.md 1.1（主軸 70%：總部全台監控與跨分店比對）：
1. 顯示總部 KPI 卡片（紅／黃／綠燈家數、原始 vs. 真實星等落差、平均灌水佔比、隱性負評總數）。
2. 以 Plotly 互動地圖呈現海底撈全台分店即時紅黃綠燈狀態。
3. 繪製「原始星等 vs. 去灌水真實星等」對比長條圖，直觀揭露換贈品灌水造成的星等膨脹。
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.config import PRIMARY_BRAND
from 第三階段.notifier_api import get_all_branches_df
from 第四階段.styles import STATUS_BADGE_EMOJI, STATUS_COLORS


def build_taiwan_alert_map(branches_df: pd.DataFrame) -> go.Figure:
    """建立海底撈全台分店紅黃綠燈 Plotly 互動地圖。"""
    plot_df = branches_df.copy()
    if plot_df.empty:
        fig = go.Figure()
        fig.update_layout(title="查無符合篩選條件的分店資料")
        return fig

    plot_df["燈號"] = plot_df["status"].map(STATUS_BADGE_EMOJI).fillna("🟢 營運正常")
    plot_df["灌水比例%"] = (plot_df["incentivized_ratio"] * 100).round(1)
    # 依評論數與燈號設定氣泡尺寸，紅黃燈稍微放大方便高階主管一眼辨識
    plot_df["bubble_size"] = plot_df["total_reviews"] + plot_df["status"].map(
        {"red": 45, "yellow": 25, "green": 0}
    ).fillna(0)

    color_discrete_map = {
        STATUS_BADGE_EMOJI["red"]: STATUS_COLORS["red"],
        STATUS_BADGE_EMOJI["yellow"]: STATUS_COLORS["yellow"],
        STATUS_BADGE_EMOJI["green"]: STATUS_COLORS["green"],
    }

    fig = px.scatter_map(
        plot_df,
        lat="lat",
        lon="lon",
        color="燈號",
        size="bubble_size",
        size_max=24,
        hover_name="branch",
        hover_data={
            "region": True,
            "original_avg_rating": ":.2f",
            "true_avg_rating": ":.2f",
            "rating_inflation_gap": ":.2f",
            "灌水比例%": True,
            "triggered_dims": True,
            "top_pain_point": True,
            "lat": False,
            "lon": False,
            "bubble_size": False,
        },
        labels={
            "region": "區域",
            "original_avg_rating": "原始星等",
            "true_avg_rating": "去灌水真實星等",
            "rating_inflation_gap": "灌水膨脹落差",
            "triggered_dims": "異常維度",
            "top_pain_point": "近期高頻痛點",
        },
        color_discrete_map=color_discrete_map,
        category_orders={
            "燈號": [
                STATUS_BADGE_EMOJI["red"],
                STATUS_BADGE_EMOJI["yellow"],
                STATUS_BADGE_EMOJI["green"],
            ]
        },
        zoom=6.4,
        center={"lat": 23.75, "lon": 120.95},
        map_style="carto-positron",
        height=500,
    )
    fig.update_layout(
        margin={"r": 0, "t": 12, "l": 0, "b": 0},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.01, "xanchor": "left", "x": 0},
    )
    return fig


def build_rating_gap_chart(branches_df: pd.DataFrame) -> go.Figure:
    """建立各分店「原始星等 vs. 去灌水真實星等」對比橫向長條圖。"""
    if branches_df.empty:
        return go.Figure()

    sorted_df = branches_df.sort_values(by="rating_inflation_gap", ascending=True)
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            y=sorted_df["branch"],
            x=sorted_df["original_avg_rating"],
            name="Google 原始星等（含灌水）",
            orientation="h",
            marker_color="#B0BEC5",
            text=sorted_df["original_avg_rating"].map(lambda v: f"{v:.2f}"),
            textposition="outside",
        )
    )
    fig.add_trace(
        go.Bar(
            y=sorted_df["branch"],
            x=sorted_df["true_avg_rating"],
            name="去灌水真實星等",
            orientation="h",
            marker_color="#1A73E8",
            text=sorted_df["true_avg_rating"].map(lambda v: f"{v:.2f}"),
            textposition="outside",
        )
    )
    min_rating = float(
        min(sorted_df["original_avg_rating"].min(), sorted_df["true_avg_rating"].min())
    )
    x_lower = max(1.0, round(min_rating - 0.35, 1))
    fig.update_layout(
        barmode="group",
        xaxis={"title": "平均星等（1.0 ～ 5.0）", "range": [x_lower, 5.2]},
        yaxis={"title": ""},
        height=max(360, len(sorted_df) * 32),
        margin={"r": 24, "t": 24, "l": 10, "b": 32},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
    )
    return fig


def render_map_tab(snapshot: dict[str, Any], region_filter: str) -> None:
    """渲染分頁 1：全台分店紅黃綠燈監控與口碑還原。"""
    kpi = snapshot["summary_kpi"]
    branches_df = get_all_branches_df(
        snapshot=snapshot,
        brand_filter=PRIMARY_BRAND,
        region_filter=region_filter,
    )

    # 1. 總部關鍵 KPI 卡片列
    col1, col2, col3, col4 = st.columns(4)
    col1.metric(
        label="全台預警分佈（紅 / 黃 / 綠）",
        value=f"{kpi['red_count']} / {kpi['yellow_count']} / {kpi['green_count']}",
        delta=f"共覆蓋 {kpi['total_primary_branches']} 間門市",
        delta_color="off",
    )
    rating_gap = round(kpi["avg_original_rating"] - kpi["avg_true_rating"], 2)
    col2.metric(
        label="全台真實星等（vs. 原始星等）",
        value=f"{kpi['avg_true_rating']:.2f} ★",
        delta=f"原始 {kpi['avg_original_rating']:.2f}（灌水膨脹 +{rating_gap:.2f}）",
        delta_color="inverse",
    )
    col3.metric(
        label="平均灌水五星評論佔比",
        value=f"{kpi['avg_incentivized_ratio']:.1%}",
        delta="點名店員／換贈品無實質評價",
        delta_color="off",
    )
    col4.metric(
        label="累計挖掘 4 星隱性負評",
        value=f"{kpi['total_hidden_negatives']} 則",
        delta="人工常忽略的高分潛在抱怨",
        delta_color="off",
    )

    st.divider()

    # 2. 左地圖＋右星等落差圖
    map_col, chart_col = st.columns([1.15, 1.0])
    with map_col:
        st.subheader(f"全台門市即時預警地圖（篩選：{region_filter}）")
        st.caption("氣泡顏色代表 SPC 燈號，滑鼠移至門市可檢視異常維度、灌水落差與高頻痛點")
        st.plotly_chart(build_taiwan_alert_map(branches_df), width="stretch")

    with chart_col:
        st.subheader("原始星等 vs. 去灌水真實星等落差")
        st.caption("依「灌水膨脹落差」由高至低排序，快速辨識表面星等失真的門市")
        st.plotly_chart(build_rating_gap_chart(branches_df), width="stretch")

    # 3. 全台分店總覽表
    st.subheader("全台門市商譽預警明細表")
    if branches_df.empty:
        st.info("目前篩選條件下查無門市資料。")
        return

    display_df = branches_df[
        [
            "branch",
            "region",
            "status",
            "original_avg_rating",
            "true_avg_rating",
            "rating_inflation_gap",
            "incentivized_ratio",
            "hidden_neg_count",
            "triggered_dims",
            "top_pain_point",
        ]
    ].copy()
    display_df["status"] = display_df["status"].map(STATUS_BADGE_EMOJI)
    display_df["incentivized_ratio"] = display_df["incentivized_ratio"].map(lambda v: f"{v:.1%}")
    display_df.columns = [
        "分店名稱",
        "區域",
        "預警燈號",
        "原始星等",
        "真實星等",
        "灌水落差",
        "灌水佔比",
        "4星隱性負評數",
        "觸發異常維度",
        "近期最高頻痛點",
    ]
    st.dataframe(display_df, width="stretch", hide_index=True)
