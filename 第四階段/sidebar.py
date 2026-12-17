"""儀表板側邊欄控制元件模組（UI 前端）。

提供區域篩選、主角分店選單、滑動視窗切換、SPC 動態閾值／固定比例備案滑桿，
以及紅燈預警測試寄信按鈕，並回傳標準化參數物件供主畫面重算。
"""

from __future__ import annotations

from dataclasses import dataclass

import streamlit as st

from src.config import (
    DEFAULT_RED_SIGMA,
    DEFAULT_ROLLING_DAYS,
    DEFAULT_YELLOW_SIGMA,
    FALLBACK_ABSOLUTE_THRESHOLD,
    FALLBACK_INCREASE_THRESHOLD,
    MIN_DIMENSION_SAMPLE_SIZE,
)


@dataclass(frozen=True)
class SidebarSelection:
    """側邊欄使用者互動設定集合。"""

    region_filter: str
    selected_branch: str
    rolling_days: int
    alert_mode: str  # "spc" 或 "fallback"
    yellow_sigma: float
    red_sigma: float
    min_sample_size: int
    fallback_increase_threshold: float
    fallback_absolute_threshold: float
    test_email_clicked: bool
    test_email_recipient: str
    test_email_target_only_selected: bool


def render_sidebar(primary_branches: list[str]) -> SidebarSelection:
    """渲染儀表板左側控制列並回傳目前選取設定。"""
    with st.sidebar:
        st.header("控制面板與預警門檻")
        st.caption("調整參數將即時透過後端 API 重算全台分店燈號與回測圖表")

        # 1. 區域與主力分店選擇
        region_filter = st.selectbox(
            "區域篩選（分頁 1 地圖、KPI 與明細）",
            options=["全部", "北", "中", "南"],
            index=0,
            help="切換區域會同步更新分頁 1 的上方 KPI 卡片、互動地圖與明細表。",
        )

        # 預設優先選中真實紅燈主力案例（台北慶城店）或次選台南南紡店
        if "台北慶城店" in primary_branches:
            default_branch_idx = primary_branches.index("台北慶城店")
        elif "台南南紡店" in primary_branches:
            default_branch_idx = primary_branches.index("台南南紡店")
        else:
            default_branch_idx = 0
        selected_branch = st.selectbox(
            "單店深度診斷分店（海底撈）",
            options=primary_branches,
            index=default_branch_idx,
        )

        st.divider()

        # 2. 滑動視窗與演算法模式
        st.subheader("預警演算法設定")
        rolling_days = st.radio(
            "滑動視窗天數（Rolling Window）",
            options=[14, 30],
            index=0 if DEFAULT_ROLLING_DAYS == 14 else 1,
            horizontal=True,
            format_func=lambda d: f"近 {d} 天",
        )

        mode_label = st.radio(
            "閾值判定邏輯",
            options=["SPC 動態閾值（推薦）", "固定比例備案"],
            index=0,
            help=(
                "SPC 模式以單店歷史平均 μ ＋ k 倍標準差 σ 計算動態管制線；"
                "若該店歷史有效視窗不足 4 期或標準差為 0，系統會自動安全降級為固定比例備案。"
            ),
        )
        alert_mode = "spc" if mode_label.startswith("SPC") else "fallback"

        if alert_mode == "spc":
            yellow_sigma = st.slider(
                "黃燈標準差倍數（μ + kσ）",
                min_value=1.0,
                max_value=2.5,
                value=float(DEFAULT_YELLOW_SIGMA),
                step=0.1,
            )
            red_sigma = st.slider(
                "紅燈標準差倍數（μ + kσ）",
                min_value=float(yellow_sigma),
                max_value=3.5,
                value=max(float(DEFAULT_RED_SIGMA), float(yellow_sigma)),
                step=0.1,
            )
            fallback_inc = float(FALLBACK_INCREASE_THRESHOLD)
            fallback_abs = float(FALLBACK_ABSOLUTE_THRESHOLD)
        else:
            yellow_sigma = float(DEFAULT_YELLOW_SIGMA)
            red_sigma = float(DEFAULT_RED_SIGMA)
            fallback_inc = (
                st.slider(
                    "紅燈負評率上升幅度門檻（%）",
                    min_value=5,
                    max_value=25,
                    value=int(FALLBACK_INCREASE_THRESHOLD * 100),
                    step=1,
                )
                / 100.0
            )
            fallback_abs = (
                st.slider(
                    "紅燈負評率絕對上限（%）",
                    min_value=15,
                    max_value=45,
                    value=int(FALLBACK_ABSOLUTE_THRESHOLD * 100),
                    step=1,
                )
                / 100.0
            )

        min_sample_size = st.slider(
            "小樣本防呆門檻（近期最少提及則數）",
            min_value=3,
            max_value=10,
            value=int(MIN_DIMENSION_SAMPLE_SIZE),
            step=1,
            help="雙重防呆：單一維度近期提及數須達此門檻，且至少累積 2 則負評，才允許觸發黃／紅燈，避免少數偶發抱怨造成誤報。",
        )

        st.divider()

        # 3. 紅燈自動寄信測試區
        st.subheader("紅燈警報信測試推播")
        recipient = st.text_input(
            "測試收件人 Email",
            value="hq_manager@example.com",
            help="若 .env 未設定 Gmail App Password，將自動採安全 Dry-Run 預覽信件內容",
        )
        target_only_selected = st.checkbox(
            "僅寄送目前選定分店（取消勾選則寄送全台所有紅燈分店）",
            value=False,
        )
        test_email_clicked = st.button(
            "發送測試預警信",
            type="primary",
            width="stretch",
        )

    return SidebarSelection(
        region_filter=region_filter,
        selected_branch=selected_branch,
        rolling_days=int(rolling_days),
        alert_mode=alert_mode,
        yellow_sigma=float(yellow_sigma),
        red_sigma=float(red_sigma),
        min_sample_size=int(min_sample_size),
        fallback_increase_threshold=float(fallback_inc),
        fallback_absolute_threshold=float(fallback_abs),
        test_email_clicked=bool(test_email_clicked),
        test_email_recipient=recipient.strip() or "hq_manager@example.com",
        test_email_target_only_selected=bool(target_only_selected),
    )
