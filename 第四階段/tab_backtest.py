"""分頁 2：單店歷史回測雙軸驗證與 4 顆星隱性負評挖掘模組（UI 前端）。

對應 SPEC.md 3.2（提前預警驗證）與 1.2（挖掘 4 顆星隱性負評）：
1. 顯示單店即時燈號橫幅與「提早預警週數」量化卡片。
2. 繪製「累積總星等（Before）vs. 近期負評率（After）」雙軸折線圖，驗證提早預警效益。
3. 展示五大服務維度即時 SPC 管制表與小樣本防呆狀態。
4. 呈現可篩選的 4 顆星隱性負評清單與 AI 總部本週改善建議摘要。
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from src.config import DIMENSION_LABELS, SCORE_COLUMNS
from 第四階段.styles import STATUS_BADGE_EMOJI, STATUS_COLORS


def build_backtest_dual_axis_chart(
    bt_df: pd.DataFrame,
    neg_rate_col: str,
    neg_rate_label: str,
    early_info: dict[str, Any],
) -> go.Figure:
    """建立「累積總星等（左軸 Before）vs. 近期負評率（右軸 After）」雙軸回測折線圖。"""
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if bt_df.empty:
        fig.update_layout(title="尚無足夠歷史資料繪製回測趨勢圖")
        return fig

    # 左軸（Before）：傳統累積總星等與去灌水累積星等
    fig.add_trace(
        go.Scatter(
            x=bt_df["date"],
            y=bt_df["cumulative_avg_rating"],
            name="傳統累積總星等（Before）",
            mode="lines+markers",
            line={"color": "#607D8B", "width": 2.5, "dash": "dash"},
            marker={"size": 5},
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=bt_df["date"],
            y=bt_df["cumulative_true_rating"],
            name="去灌水累積星等",
            mode="lines",
            line={"color": "#1A73E8", "width": 2, "dash": "dot"},
        ),
        secondary_y=False,
    )

    # 右軸（After）：本系統近期滑動視窗負評率
    neg_pct = bt_df[neg_rate_col] * 100.0
    fig.add_trace(
        go.Scatter(
            x=bt_df["date"],
            y=neg_pct,
            name=f"{neg_rate_label}（After）",
            mode="lines+markers",
            line={"color": "#D93025", "width": 3},
            marker={"size": 6},
            fill="tozeroy",
            fillcolor="rgba(217, 48, 37, 0.10)",
        ),
        secondary_y=True,
    )

    # 標註紅黃燈觸發時間點
    for level, marker_label in (("red", "紅燈觸發點"), ("yellow", "黃燈觸發點")):
        alert_pts = bt_df[bt_df["alert_status"] == level]
        if not alert_pts.empty:
            fig.add_trace(
                go.Scatter(
                    x=alert_pts["date"],
                    y=alert_pts[neg_rate_col] * 100.0,
                    name=marker_label,
                    mode="markers",
                    marker={
                        "color": STATUS_COLORS[level],
                        "size": 11,
                        "symbol": "diamond",
                        "line": {"color": "#FFFFFF", "width": 1.5},
                    },
                ),
                secondary_y=True,
            )

    # 標記首次預警垂直虛線
    first_alert_date = early_info.get("first_alert_date")
    if first_alert_date and first_alert_date in set(bt_df["date"].astype(str)):
        lead_days = early_info.get("early_warning_days", 0)
        lead_weeks = early_info.get("early_warning_weeks", 0.0)
        if early_info.get("unnoticed_by_total_rating"):
            anno_text = f"預警起始（已警戒 {lead_days} 天，總星等尚未反映）"
        else:
            anno_text = f"系統提早預警（提早 {lead_days} 天／約 {lead_weeks:.1f} 週）"
        fig.add_vline(
            x=first_alert_date,
            line_width=2,
            line_dash="dot",
            line_color="#D93025",
        )
        fig.add_annotation(
            x=first_alert_date,
            y=1.06,
            yref="paper",
            text=anno_text,
            showarrow=False,
            font={"color": "#D93025", "size": 12},
            bgcolor="rgba(252, 232, 230, 0.9)",
        )

    min_y_rating = float(
        min(bt_df["cumulative_avg_rating"].min(), bt_df["cumulative_true_rating"].min())
    )
    y_lower = max(1.0, round(min_y_rating - 0.25, 1))
    fig.update_xaxes(title_text="回測時間軸（日期）")
    fig.update_yaxes(
        title_text="累積平均星等（1.0 ～ 5.0）",
        range=[y_lower, 5.08],
        secondary_y=False,
    )
    fig.update_yaxes(
        title_text="近期負評率（%）",
        rangemode="tozero",
        secondary_y=True,
    )
    fig.update_layout(
        height=440,
        hovermode="x unified",
        margin={"r": 16, "t": 44, "l": 16, "b": 32},
        legend={"orientation": "h", "yanchor": "bottom", "y": -0.26, "xanchor": "center", "x": 0.5},
    )
    return fig


def render_backtest_tab(
    branch_info: dict[str, Any],
    bt_df: pd.DataFrame,
    early_info: dict[str, Any],
    hidden_df: pd.DataFrame,
    weekly_summary: str,
    rolling_days: int,
) -> None:
    """渲染分頁 2：單店歷史回測雙軸驗證、隱性負評明細與 AI 改善建議。"""
    status = branch_info["status"]
    banner_class = f"alert-banner-{status}"
    triggered = branch_info.get("triggered_dimensions", [])
    triggered_text = (
        "、".join(
            f"{d['dimension_label']}（近 {rolling_days} 天負評率 {d['recent_neg_rate']:.1%}，基準 {d['hist_mean']:.1%}）"
            for d in triggered
        )
        if triggered
        else "目前五大服務維度均維持於正常管制區間內"
    )

    # 1. 單店即時狀態橫幅
    if early_info.get("has_recent_alert"):
        lead_days = early_info.get("early_warning_days", 0)
        lead_weeks = early_info.get("early_warning_weeks", 0.0)
        first_date = early_info.get("first_alert_date", "-")
        if early_info.get("unnoticed_by_total_rating"):
            early_msg = (
                f"系統已於 <strong>{first_date}</strong> 發出預警（截至最新資料日已持續警戒 <strong>{lead_days} 天</strong>），"
                "同期間傳統 Google 累積總星等仍尚未顯著反映，後續影響待持續追蹤。"
            )
        else:
            drop_date = early_info.get("total_rating_drop_date", "-")
            early_msg = (
                f"系統於 <strong>{first_date}</strong> 即發出預警，比傳統累積總星等明顯下跌（{drop_date}）"
                f"<strong>提早 {lead_days} 天（{lead_weeks:.1f} 週）</strong>發現營運異常！"
            )
    else:
        early_msg = "近 45 天歷史回測未出現異常負評斜率，營運品質穩定。"

    st.markdown(
        f"""
        <div class="{banner_class}">
          <strong>{branch_info['brand']} {branch_info['branch']}｜{STATUS_BADGE_EMOJI[status]}</strong><br/>
          異常診斷：{triggered_text}<br/>
          回測驗證：{early_msg}
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 2. 單店核心指標卡
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Google 原始星等", f"{branch_info['original_avg_rating']:.2f} ★")
    m2.metric(
        "去灌水真實星等",
        f"{branch_info['true_avg_rating']:.2f} ★",
        delta=f"落差 -{branch_info['rating_inflation_gap']:.2f}",
        delta_color="inverse",
    )
    m3.metric(
        "灌水五星比例",
        f"{branch_info['incentivized_ratio']:.1%}",
        delta=f"{branch_info['incentivized_count']} / {branch_info['total_reviews']} 則",
        delta_color="off",
    )
    m4.metric(
        "4 星以上隱性負評",
        f"{branch_info['hidden_neg_count']} 則",
        delta=f"佔高分評論 {branch_info['hidden_neg_ratio']:.1%}",
        delta_color="off",
    )

    st.divider()

    # 3. 雙軸歷史回測折線圖（支援切換檢視單一維度或整體近期負評率）
    st.subheader("歷史回測驗證：累積總星等（Before）vs. 近期負評率（After）")
    metric_options: dict[str, str] = {
        "整體近期負評率（任一維度負評）": "overall_recent_neg_rate",
    }
    for col in SCORE_COLUMNS:
        metric_options[f"{DIMENSION_LABELS[col]} 近期負評率"] = f"neg_rate_{col}"

    # 若分店有觸發異常維度，預設直接選中該最高風險維度，讓簡報效果最直覺
    default_metric_idx = 0
    if triggered:
        top_dim_label = f"{triggered[0]['dimension_label']} 近期負評率"
        keys_list = list(metric_options.keys())
        if top_dim_label in keys_list:
            default_metric_idx = keys_list.index(top_dim_label)

    selected_metric_label = st.selectbox(
        "選擇右軸監控之負評率指標",
        options=list(metric_options.keys()),
        index=default_metric_idx,
    )
    selected_metric_col = metric_options[selected_metric_label]

    bt_fig = build_backtest_dual_axis_chart(
        bt_df=bt_df,
        neg_rate_col=selected_metric_col,
        neg_rate_label=selected_metric_label,
        early_info=early_info,
    )
    st.plotly_chart(bt_fig, width="stretch")

    # 4. 五大服務維度即時 SPC 統計診斷表
    st.subheader(f"五大服務維度 SPC 即時診斷表（近 {rolling_days} 天滑動視窗）")
    dim_rows: list[dict[str, Any]] = []
    for col in SCORE_COLUMNS:
        d = branch_info["dimensions"][col]
        dim_rows.append(
            {
                "服務維度": d["dimension_label"],
                "燈號狀態": STATUS_BADGE_EMOJI[d["status"]],
                "判定方法": "SPC 動態閾值" if d["method_used"] == "spc" else "固定比例備案",
                "近期提及數": d["recent_mentions"],
                "近期負評數": d["recent_neg_count"],
                "近期負評率": f"{d['recent_neg_rate']:.1%}",
                "歷史基準 μ": f"{d['hist_mean']:.1%}",
                "黃燈門檻": f"{d['yellow_threshold']:.1%}",
                "紅燈門檻": f"{d['red_threshold']:.1%}",
                "小樣本防呆": "觸發防呆（樣本不足）" if d["sample_guard_blocked"] else "通過檢定",
            }
        )
    st.dataframe(pd.DataFrame(dim_rows), width="stretch", hide_index=True)

    st.divider()

    # 5. 左側：4 顆星隱性負評清單｜右側：AI 總部改善建議摘要
    left_col, right_col = st.columns([1.35, 1.0])
    with left_col:
        st.subheader("4 顆星以上隱性負評挖掘清單")
        if hidden_df.empty:
            st.success("本分店目前無偵測到 4 顆星以上隱性負評。")
        else:
            dim_filter_options = ["全部維度"] + list(DIMENSION_LABELS.values())
            chosen_dim = st.selectbox("依抱怨維度篩選隱性負評", options=dim_filter_options)
            view_df = hidden_df.copy()
            if chosen_dim != "全部維度":
                view_df = view_df[view_df["neg_dimensions"].str.contains(chosen_dim, na=False)]

            renamed = view_df[
                ["date", "rating", "neg_dimensions", "pain_point", "text"]
            ].rename(
                columns={
                    "date": "評論日期",
                    "rating": "原始星等",
                    "neg_dimensions": "負評維度",
                    "pain_point": "AI 萃取痛點",
                    "text": "原始評論全文",
                }
            )
            st.dataframe(renamed, width="stretch", hide_index=True, height=340)

    with right_col:
        st.subheader("總部本週改善建議摘要")
        st.markdown(weekly_summary)
