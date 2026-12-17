"""分頁 3：外部競品橫向對標（海底撈 vs. 青花驕五大維度雷達圖）模組（UI 前端）。

對應 SPEC.md 1.1（次要 30%：外部競品橫向對標）：
1. 建立市場基準線（Benchmark），以五大維度雷達圖比較海底撈（單店／分區／全台）與青花驕指標店。
2. 以負評率橫向對比長條圖搭配樣本數標註（n=...）與自動商管判讀，協助總部區分「自家失誤」或「市場通病」。
3. 提供跨品牌原始星等、去灌水真實星等與灌水比例對照表（與分頁 1 全台加權 KPI 100% 一致）。
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.config import COMPETITOR_BRAND, PRIMARY_BRAND
from 第三階段.notifier_api import get_competitor_radar_data
from 第四階段.styles import BRAND_COLORS

LOW_SAMPLE_WARNING_THRESHOLD = 10


def build_competitor_radar_chart(radar_data: dict[str, Any]) -> go.Figure:
    """建立海底撈 vs. 青花驕五大服務維度滿意度雷達圖（0～100 分）。"""
    dims = list(radar_data["dimensions"])
    primary_vals = list(radar_data["primary_scores"])
    comp_vals = list(radar_data["competitor_scores"])
    p_mentions = list(radar_data.get("primary_mentions", [0] * len(dims)))
    c_mentions = list(radar_data.get("competitor_mentions", [0] * len(dims)))

    # 閉合多邊形首尾節點，使雷達圖視覺更完整
    closed_dims = dims + [dims[0]]
    closed_primary = primary_vals + [primary_vals[0]]
    closed_comp = comp_vals + [comp_vals[0]]
    closed_p_n = p_mentions + [p_mentions[0]]
    closed_c_n = c_mentions + [c_mentions[0]]

    fig = go.Figure()
    fig.add_trace(
        go.Scatterpolar(
            r=closed_primary,
            theta=closed_dims,
            fill="toself",
            name=radar_data["primary_label"],
            line={"color": BRAND_COLORS[PRIMARY_BRAND], "width": 2.5},
            fillcolor="rgba(198, 40, 40, 0.22)",
            customdata=closed_p_n,
            hovertemplate="%{theta}：%{r:.1f} 分（提及樣本 n=%{customdata}）<extra>"
            + radar_data["primary_label"]
            + "</extra>",
        )
    )
    fig.add_trace(
        go.Scatterpolar(
            r=closed_comp,
            theta=closed_dims,
            fill="toself",
            name=radar_data["competitor_label"],
            line={"color": BRAND_COLORS[COMPETITOR_BRAND], "width": 2.5},
            fillcolor="rgba(0, 105, 92, 0.20)",
            customdata=closed_c_n,
            hovertemplate="%{theta}：%{r:.1f} 分（提及樣本 n=%{customdata}）<extra>"
            + radar_data["competitor_label"]
            + "</extra>",
        )
    )
    fig.update_layout(
        polar={
            "radialaxis": {
                "visible": True,
                "range": [0, 100],
                "tickvals": [20, 40, 60, 80, 100],
            }
        },
        height=450,
        margin={"r": 40, "t": 36, "l": 40, "b": 48},
        legend={"orientation": "h", "yanchor": "top", "y": -0.14, "xanchor": "center", "x": 0.5},
    )
    return fig


def build_competitor_neg_rate_chart(radar_data: dict[str, Any]) -> go.Figure:
    """建立五大服務維度負評率（%）橫向對標長條圖（含樣本數 n 標註）。"""
    dims = list(radar_data["dimensions"])
    primary_neg = [round(v * 100, 1) for v in radar_data["primary_neg_rates"]]
    comp_neg = [round(v * 100, 1) for v in radar_data["competitor_neg_rates"]]
    p_mentions = list(radar_data.get("primary_mentions", [0] * len(dims)))
    c_mentions = list(radar_data.get("competitor_mentions", [0] * len(dims)))

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=dims,
            y=primary_neg,
            name=radar_data["primary_label"],
            marker_color=BRAND_COLORS[PRIMARY_BRAND],
            text=[f"{v:.1f}%<br>(n={n})" for v, n in zip(primary_neg, p_mentions)],
            textposition="outside",
            customdata=p_mentions,
            hovertemplate="%{x}負評率：%{y:.1f}%（有效提及 n=%{customdata}）<extra>"
            + radar_data["primary_label"]
            + "</extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=dims,
            y=comp_neg,
            name=radar_data["competitor_label"],
            marker_color=BRAND_COLORS[COMPETITOR_BRAND],
            text=[f"{v:.1f}%<br>(n={n})" for v, n in zip(comp_neg, c_mentions)],
            textposition="outside",
            customdata=c_mentions,
            hovertemplate="%{x}負評率：%{y:.1f}%（有效提及 n=%{customdata}）<extra>"
            + radar_data["competitor_label"]
            + "</extra>",
        )
    )
    max_val = max(primary_neg + comp_neg + [10.0])
    fig.update_layout(
        barmode="group",
        yaxis={"title": "該維度負評率（%）", "range": [0, min(115, max_val * 1.25)]},
        xaxis={"title": ""},
        height=450,
        margin={"r": 16, "t": 36, "l": 16, "b": 48},
        legend={"orientation": "h", "yanchor": "top", "y": -0.14, "xanchor": "center", "x": 0.5},
    )
    return fig


def _generate_benchmark_insight(radar_data: dict[str, Any]) -> str:
    """根據五大維度負評率差異與樣本數，自動判斷屬於『自家營運失誤』或『產業共通痛點』。"""
    dims = radar_data["dimensions"]
    p_rates = radar_data["primary_neg_rates"]
    c_rates = radar_data["competitor_neg_rates"]
    p_mentions = radar_data.get("primary_mentions", [999] * len(dims))
    c_mentions = radar_data.get("competitor_mentions", [999] * len(dims))

    self_issues: list[str] = []
    industry_common: list[str] = []
    advantages: list[str] = []
    low_sample_notes: list[str] = []

    for dim, p_rate, c_rate, p_n, c_n in zip(dims, p_rates, c_rates, p_mentions, c_mentions):
        is_low_n = p_n < LOW_SAMPLE_WARNING_THRESHOLD or c_n < LOW_SAMPLE_WARNING_THRESHOLD
        n_tag = f"（樣本 n={p_n} vs. {c_n}）"
        if is_low_n:
            low_sample_notes.append(f"{dim}（n={p_n} vs. {c_n}）")

        diff = p_rate - c_rate
        if diff >= 0.08:
            self_issues.append(f"**{dim}**（自家 {p_rate:.1%} vs. 競品 {c_rate:.1%}{n_tag}）")
        elif p_rate >= 0.15 and c_rate >= 0.15:
            industry_common.append(f"**{dim}**（雙方皆偏高：{p_rate:.1%} vs. {c_rate:.1%}{n_tag}）")
        elif diff <= -0.08:
            advantages.append(f"**{dim}**（自家較低：{p_rate:.1%} vs. {c_rate:.1%}{n_tag}）")

    lines: list[str] = []
    if self_issues:
        lines.append(
            f"- **自家內部改善重點（顯著落後競品基準）**：{'、'.join(self_issues)}，屬自家單店或內部流程失誤，建議總部優先介入。"
        )
    if industry_common:
        lines.append(
            f"- **整體麻辣鍋市場通病**：{'、'.join(industry_common)}，競品亦面臨相同顧客痛點，屬產業共同課題。"
        )
    if advantages:
        lines.append(
            f"- **自家品牌相對優勢**：{'、'.join(advantages)}，維持既有服務與品質護城河。"
        )
    if not lines:
        lines.append("- **總體對標結論**：五大維度表現與同區競品基準線相當，無顯著單向落差。")

    if low_sample_notes:
        lines.append(
            f"- **⚠ 統計嚴謹性提醒**：{'、'.join(low_sample_notes)} 提及樣本數少於 {LOW_SAMPLE_WARNING_THRESHOLD} 則，百分比波動幅度較大，解讀時宜搭配原始評論質性檢視。"
        )
    return "\n".join(lines)


def render_competitor_tab(snapshot: dict[str, Any], selected_branch: str) -> None:
    """渲染分頁 3：海底撈 vs. 青花驕競品基準線與五大維度雷達圖。"""
    st.subheader("外部競品橫向對標：建立麻辣鍋市場基準線（Benchmark）")
    st.caption(
        "💡 看圖重點：透過對標同客單價單點麻辣鍋「青花驕（北、中、南 3 指標店）」，協助總部判斷負評上升是「自家單店失誤」還是「整體市場通病」。"
    )

    scope_options = [
        f"當前選定分店（{selected_branch}）vs. 同區青花驕指標店",
        "海底撈全台平均 vs. 青花驕三區平均",
        "北區對標（海底撈北區 vs. 青花驕台北中山北店）",
        "中區對標（海底撈中區 vs. 青花驕台中公益店）",
        "南區對標（海底撈南區 vs. 青花驕高雄裕誠店）",
    ]
    selected_scope = st.selectbox("選擇橫向對標比較範圍", options=scope_options, index=0)

    if selected_scope.startswith("當前選定分店"):
        radar_data = get_competitor_radar_data(target_branch=selected_branch, snapshot=snapshot)
    elif selected_scope.startswith("海底撈全台"):
        radar_data = get_competitor_radar_data(target_branch="全台平均", snapshot=snapshot)
    elif selected_scope.startswith("北區"):
        radar_data = get_competitor_radar_data(region="北", snapshot=snapshot)
    elif selected_scope.startswith("中區"):
        radar_data = get_competitor_radar_data(region="中", snapshot=snapshot)
    else:
        radar_data = get_competitor_radar_data(region="南", snapshot=snapshot)

    # 1. 左雷達圖 ＋ 右負評率對標長條圖
    left_col, right_col = st.columns(2)
    with left_col:
        st.markdown("#### 五大服務維度滿意度雷達圖（0～100）")
        st.caption("分數越往外圍越佳（由 -1～+1 維度均分線性換算：100＝全好評、50＝中立、0＝全負評）")
        st.plotly_chart(build_competitor_radar_chart(radar_data), width="stretch")

    with right_col:
        st.markdown("#### 五大服務維度負評率對標（% 與樣本數 n）")
        st.caption("柱體越低越佳；括號內 (n=...) 為該維度實際提及評論數，避免小樣本誤讀")
        st.plotly_chart(build_competitor_neg_rate_chart(radar_data), width="stretch")

    # 2. 自動商管對標判讀
    st.info(_generate_benchmark_insight(radar_data))

    # 3. 跨品牌口碑與灌水率總表
    st.subheader("跨品牌分區口碑基準表（全評論加權計算，與分頁 1 數據一致）")
    bench = snapshot["competitor_benchmark"]
    table_rows: list[dict[str, Any]] = []
    for scope_name, group_dict in [
        ("全台總計", bench["overall"]),
        ("北區", bench["by_region"]["北"]),
        ("中區", bench["by_region"]["中"]),
        ("南區", bench["by_region"]["南"]),
    ]:
        for brand in (PRIMARY_BRAND, COMPETITOR_BRAND):
            stats = group_dict[brand]
            table_rows.append(
                {
                    "比較區域": scope_name,
                    "品牌": brand,
                    "有效評論數": stats["review_count"],
                    "Google 原始星等": f"{stats['original_avg_rating']:.2f}",
                    "去灌水真實星等": f"{stats['true_avg_rating']:.2f}",
                    "灌水評論佔比": f"{stats['incentivized_ratio']:.1%}",
                    "高分隱性負評佔比（4～5★）": f"{stats['hidden_neg_ratio']:.1%}",
                }
            )
    st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)
