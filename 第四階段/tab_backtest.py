"""分頁 2：單店歷史回測雙軸驗證與高分隱性負評（4～5★）挖掘模組（UI 前端）。

對應 SPEC.md 3.2（提前預警驗證）與 1.2（挖掘高分隱性負評）：
1. 顯示單店即時燈號橫幅與嚴謹的回測驗證／持續警戒狀態。
2. 繪製「累積總星等（Before）vs. 近期負評率（After）」雙軸折線圖：
   - 選擇單一維度時，同步繪製該維度的紅／黃燈門檻參考線，並只標示該維度自己的亮燈點，徹底消除跨維度視覺誤會。
   - 選擇「去灌水整體負評率」時，於懸停提示直接顯示當天觸發亮燈的具體維度。
3. 展示五大服務維度即時 SPC 診斷表（清楚列出雙重防呆狀態）。
4. 呈現可篩選的高分隱性負評（4～5★）清單與總部本週改善建議摘要。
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
    """建立「累積總星等（左軸 Before）vs. 近期負評率與門檻線（右軸 After）」雙軸回測圖。"""
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if bt_df.empty:
        fig.update_layout(title="尚無足夠歷史資料繪製回測趨勢圖")
        return fig

    is_single_dim = neg_rate_col.startswith("neg_rate_")
    dim_key = neg_rate_col.removeprefix("neg_rate_") if is_single_dim else None
    has_dim_meta = bool(
        dim_key
        and f"status_{dim_key}" in bt_df.columns
        and f"red_th_{dim_key}" in bt_df.columns
    )

    # 左軸（Before）：傳統累積總星等與去灌水累積星等
    fig.add_trace(
        go.Scatter(
            x=bt_df["date"],
            y=bt_df["cumulative_avg_rating"],
            name="傳統累積總星等（Before）",
            mode="lines+markers",
            line={"color": "#78909C", "width": 2.2, "dash": "dash"},
            marker={"size": 4},
            hovertemplate="傳統總星等：%{y:.2f} ★<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=bt_df["date"],
            y=bt_df["cumulative_true_rating"],
            name="去灌水累積星等",
            mode="lines",
            line={"color": "#42A5F5", "width": 2.2, "dash": "dot"},
            hovertemplate="去灌水星等：%{y:.2f} ★<extra></extra>",
        ),
        secondary_y=False,
    )

    # 右軸（After）：本系統近期滑動視窗負評率
    neg_pct = bt_df[neg_rate_col] * 100.0
    if has_dim_meta and dim_key is not None:
        hover_texts = [
            f"{neg_rate_label}：{r[neg_rate_col]*100:.1f}%（負評 {int(r[f'neg_cnt_{dim_key}'])} / 提及 {int(r[f'mentions_{dim_key}'])} 則）"
            for _, r in bt_df.iterrows()
        ]
    else:
        trig_col = bt_df["triggered_dims"] if "triggered_dims" in bt_df.columns else ["無"] * len(bt_df)
        hover_texts = [
            f"{neg_rate_label}：{val:.1f}%（當日異常維度：{trig}）"
            for val, trig in zip(neg_pct, trig_col)
        ]

    fig.add_trace(
        go.Scatter(
            x=bt_df["date"],
            y=neg_pct,
            name=f"{neg_rate_label}（After）",
            mode="lines+markers",
            line={"color": "#D93025", "width": 3},
            marker={"size": 5},
            fill="tozeroy",
            fillcolor="rgba(217, 48, 37, 0.10)",
            text=hover_texts,
            hovertemplate="%{text}<extra></extra>",
        ),
        secondary_y=True,
    )

    # 若檢視單一維度，同步畫出該維度之紅／黃燈門檻參考線，一眼看懂何時突破門檻
    if has_dim_meta and dim_key is not None:
        fig.add_trace(
            go.Scatter(
                x=bt_df["date"],
                y=bt_df[f"red_th_{dim_key}"] * 100.0,
                name="該維度紅燈門檻",
                mode="lines",
                line={"color": "rgba(217, 48, 37, 0.65)", "width": 1.6, "dash": "dash"},
                hovertemplate="紅燈門檻：%{y:.1f}%<extra></extra>",
            ),
            secondary_y=True,
        )
        fig.add_trace(
            go.Scatter(
                x=bt_df["date"],
                y=bt_df[f"yellow_th_{dim_key}"] * 100.0,
                name="該維度黃燈門檻",
                mode="lines",
                line={"color": "rgba(242, 153, 0, 0.65)", "width": 1.4, "dash": "dot"},
                hovertemplate="黃燈門檻：%{y:.1f}%<extra></extra>",
            ),
            secondary_y=True,
        )

    # 標註紅黃燈觸發時間點（單一維度時僅標記該維度自己的亮燈點，徹底消除誤解）
    status_col = f"status_{dim_key}" if (has_dim_meta and dim_key is not None) else "alert_status"
    marker_scope_prefix = "本維度" if has_dim_meta else "全店綜合"
    for level, marker_label in (
        ("red", f"{marker_scope_prefix}紅燈觸發點"),
        ("yellow", f"{marker_scope_prefix}黃燈觸發點"),
    ):
        alert_pts = bt_df[bt_df[status_col] == level]
        if not alert_pts.empty:
            if has_dim_meta and dim_key is not None:
                pt_texts = [
                    f"{marker_label}：{r[neg_rate_col]*100:.1f}%（{int(r[f'neg_cnt_{dim_key}'])}/{int(r[f'mentions_{dim_key}'])} 則，超過門檻）"
                    for _, r in alert_pts.iterrows()
                ]
            else:
                pt_texts = [
                    f"{marker_label}｜觸發維度：{r['triggered_dims']}"
                    if "triggered_dims" in alert_pts.columns
                    else marker_label
                    for _, r in alert_pts.iterrows()
                ]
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
                    text=pt_texts,
                    hovertemplate="%{text}<extra></extra>",
                ),
                secondary_y=True,
            )

    # 標記首次預警垂直虛線
    first_alert_date = early_info.get("first_alert_date")
    if first_alert_date and first_alert_date in set(bt_df["date"].astype(str)):
        lead_days = early_info.get("early_warning_days", 0)
        lead_weeks = early_info.get("early_warning_weeks", 0.0)
        if early_info.get("unnoticed_by_total_rating"):
            anno_text = f"全店預警起始（已警戒 {lead_days} 天，總星等尚未反映）"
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
            y=1.07,
            yref="paper",
            text=anno_text,
            showarrow=False,
            font={"color": "#D93025", "size": 12},
            bgcolor="rgba(252, 232, 230, 0.92)",
        )

    min_y_rating = float(
        min(bt_df["cumulative_avg_rating"].min(), bt_df["cumulative_true_rating"].min())
    )
    y_lower = max(1.0, round(min_y_rating - 0.25, 1))
    fig.update_xaxes(title_text="回測時間軸（日期）", title_standoff=10)
    fig.update_yaxes(
        title_text="累積平均星等（1.0 ～ 5.0）",
        range=[y_lower, 5.08],
        secondary_y=False,
    )
    fig.update_yaxes(
        title_text="近期負評率與門檻（%）",
        rangemode="tozero",
        secondary_y=True,
    )
    fig.update_layout(
        height=490,
        hovermode="x unified",
        margin={"r": 16, "t": 50, "l": 16, "b": 95},
        legend={
            "orientation": "h",
            "yanchor": "top",
            "y": -0.22,
            "xanchor": "center",
            "x": 0.5,
        },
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
    """渲染分頁 2：單店歷史回測雙軸驗證、高分隱性負評明細與 AI 改善建議。"""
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
        "高分隱性負評（4～5★）",
        f"{branch_info['hidden_neg_count']} 則",
        delta=f"佔 4～5 星評論 {branch_info['hidden_neg_ratio']:.1%}",
        delta_color="off",
    )

    st.divider()

    # 3. 雙軸歷史回測折線圖（支援切換檢視單一維度或去灌水整體近期負評率）
    st.subheader("歷史回測驗證：累積總星等（Before）vs. 近期負評率（After）")
    st.caption(
        "💡 看圖重點：左軸對比「灰虛線（傳統表面總星等）」與「藍點線（去灌水真實星等）」；"
        "右軸「紅實線」若衝破紅／黃門檻虛線且通過防呆即亮菱形警報（選擇單一維度時會同步畫出該維度專屬門檻線）。"
    )
    metric_options: dict[str, str] = {
        "去灌水整體近期負評率（全店綜合燈號）": "overall_recent_neg_rate",
    }
    for col in SCORE_COLUMNS:
        metric_options[f"{DIMENSION_LABELS[col]} 近期負評率（含該維度紅黃門檻線）"] = f"neg_rate_{col}"

    # 若分店有觸發異常維度，預設直接選中該最高風險維度，讓門檻線與亮燈點完全對齊
    default_metric_idx = 0
    if triggered:
        top_dim_label = f"{triggered[0]['dimension_label']} 近期負評率（含該維度紅黃門檻線）"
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
        neg_rate_label=selected_metric_label.split("（")[0],
        early_info=early_info,
    )
    st.plotly_chart(bt_fig, width="stretch")

    # 4. 五大服務維度即時 SPC 統計診斷表
    st.subheader(f"五大服務維度即時診斷表（近 {rolling_days} 天滑動視窗）")
    st.caption(
        "💡 判讀說明：須同時滿足「近期提及數達防呆門檻（預設 ≥ 5 則）」與「近期負評數 ≥ 2 則」才允許亮燈；"
        "若歷史有效視窗不足 4 期或標準差為 0，系統自動退回固定比例備案。"
    )
    dim_rows: list[dict[str, Any]] = []
    for col in SCORE_COLUMNS:
        d = branch_info["dimensions"][col]
        guard_text = d.get(
            "guard_reason",
            "觸發防呆（提及數不足）" if d["sample_guard_blocked"] else "通過防呆",
        )
        dim_rows.append(
            {
                "服務維度": d["dimension_label"],
                "燈號狀態": STATUS_BADGE_EMOJI[d["status"]],
                "實際判定方法": "SPC 動態閾值" if d["method_used"] == "spc" else "固定比例備案",
                "近期提及數": d["recent_mentions"],
                "近期負評數": d["recent_neg_count"],
                "近期負評率": f"{d['recent_neg_rate']:.1%}",
                "歷史基準 μ": f"{d['hist_mean']:.1%}",
                "黃燈門檻": f"{d['yellow_threshold']:.1%}",
                "紅燈門檻": f"{d['red_threshold']:.1%}",
                "雙重防呆檢定": guard_text,
            }
        )
    st.dataframe(pd.DataFrame(dim_rows), width="stretch", hide_index=True)

    st.divider()

    # 5. 左側：高分隱性負評（4～5★）清單｜右側：AI 總部改善建議摘要
    left_col, right_col = st.columns([1.35, 1.0])
    with left_col:
        st.subheader("高分隱性負評挖掘清單（4～5★ 但含負面抱怨）")
        if hidden_df.empty:
            st.success("本分店目前無偵測到 4～5 顆星隱性負評。")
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
