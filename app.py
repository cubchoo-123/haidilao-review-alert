"""連鎖餐飲 Google Maps 評論自動化輿情與商譽預警系統 — Streamlit 主程式入口。

職責邊界（對應 SPEC.md 4.2）：
本檔案僅負責頁面初始化、快取呼叫後端 D 查詢 API（第三階段/notifier_api.py）
與組裝第四階段側邊欄及三大決策分頁元件，不撰寫任何資料清洗或統計運算邏輯。

啟動指令：
    .venv/bin/streamlit run app.py
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from src.config import PRIMARY_BRAND, REVIEWS_ANALYZED_PATH, STORES_META_PATH
from 第三階段.notifier_api import (
    get_branch_backtest_df,
    get_branch_detail,
    get_dashboard_snapshot,
    get_hidden_negatives_df,
    get_weekly_improvement_summary,
    trigger_alert_email,
)
from 第四階段.sidebar import render_sidebar
from 第四階段.styles import inject_custom_css
from 第四階段.tab_backtest import render_backtest_tab
from 第四階段.tab_competitor import render_competitor_tab
from 第四階段.tab_map import render_map_tab


@st.cache_data(ttl=120)
def _load_primary_branch_names() -> list[str]:
    """讀取主角品牌（海底撈）全台分店名單供側邊欄選單使用。"""
    stores_df = pd.read_csv(STORES_META_PATH, encoding="utf-8-sig")
    return stores_df.loc[stores_df["brand"] == PRIMARY_BRAND, "branch"].tolist()


@st.cache_data(ttl=120)
def _cached_snapshot(
    rolling_days: int,
    yellow_sigma: float,
    red_sigma: float,
    min_sample_size: int,
    mode: str,
    fallback_increase_threshold: float,
    fallback_absolute_threshold: float,
) -> dict[str, Any]:
    """快取側邊欄同組門檻參數之全台預警狀態快照，加速分頁切換。"""
    return get_dashboard_snapshot(
        rolling_days=rolling_days,
        yellow_sigma=yellow_sigma,
        red_sigma=red_sigma,
        min_sample_size=min_sample_size,
        mode=mode,
        fallback_increase_threshold=fallback_increase_threshold,
        fallback_absolute_threshold=fallback_absolute_threshold,
        include_backtest=False,
    )


@st.cache_data(ttl=120)
def _cached_backtest(
    branch_name: str,
    rolling_days: int,
    yellow_sigma: float,
    red_sigma: float,
    min_sample_size: int,
    mode: str,
    fallback_increase_threshold: float,
    fallback_absolute_threshold: float,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """快取單店歷史回測序列與提早預警量化結果。"""
    return get_branch_backtest_df(
        branch_name=branch_name,
        rolling_days=rolling_days,
        yellow_sigma=yellow_sigma,
        red_sigma=red_sigma,
        min_sample_size=min_sample_size,
        mode=mode,
        fallback_increase_threshold=fallback_increase_threshold,
        fallback_absolute_threshold=fallback_absolute_threshold,
    )


def main() -> None:
    """Streamlit 應用程式進入點。"""
    st.set_page_config(
        page_title="連鎖餐飲自動化輿情與商譽預警系統",
        page_icon="🔥",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_custom_css()

    # 檢查必要資料檔是否就緒
    if not REVIEWS_ANALYZED_PATH.exists() or not STORES_META_PATH.exists():
        st.error(
            "尚未偵測到標準化分析資料檔（reviews_analyzed.csv 或 stores_meta.csv）。"
            "請先依序執行第一階段與第二階段管線後重新整理頁面。"
        )
        return

    primary_branches = _load_primary_branch_names()
    selection = render_sidebar(primary_branches)

    # 依據側邊欄動態參數呼叫後端 D API 取得最新運算結果
    snapshot = _cached_snapshot(
        rolling_days=selection.rolling_days,
        yellow_sigma=selection.yellow_sigma,
        red_sigma=selection.red_sigma,
        min_sample_size=selection.min_sample_size,
        mode=selection.alert_mode,
        fallback_increase_threshold=selection.fallback_increase_threshold,
        fallback_absolute_threshold=selection.fallback_absolute_threshold,
    )

    # 頂部主標題列
    st.title("連鎖餐飲自動化輿情與商譽預警決策系統")
    mode_desc = (
        f"SPC 動態閾值（黃燈 μ+{selection.yellow_sigma:.1f}σ／紅燈 μ+{selection.red_sigma:.1f}σ）"
        if selection.alert_mode == "spc"
        else f"固定比例備案（上升 >{selection.fallback_increase_threshold:.0%} 或絕對值 >{selection.fallback_absolute_threshold:.0%}）"
    )
    st.caption(
        f"監控主角：海底撈全台門市（70%）｜對標競品：青花驕北中南指標店（30%）｜"
        f"資料基準日：{snapshot['as_of_date']}｜滑動視窗：近 {selection.rolling_days} 天｜模式：{mode_desc}"
    )

    # 處理側邊欄「發送測試預警信」互動結果
    if selection.test_email_clicked:
        target_branch = (
            selection.selected_branch if selection.test_email_target_only_selected else None
        )
        mail_result = trigger_alert_email(
            branch_name=target_branch,
            recipients=[selection.test_email_recipient],
            snapshot=snapshot,
        )
        if mail_result.alert_branch_count == 0:
            st.warning(mail_result.status_message)
        elif mail_result.sent:
            st.success(mail_result.status_message)
        else:
            st.info(mail_result.status_message)
            with st.expander("展開預覽產出之預警信件內容", expanded=False):
                st.markdown(f"**信件主旨**：{mail_result.subject}")
                st.code(mail_result.preview_text, language="text")

    # 三大核心決策分頁
    tab1, tab2, tab3 = st.tabs(
        [
            "🗺️ 全台紅黃綠燈監控與去灌水星等",
            "📈 單店歷史回測與 4 星隱性負評",
            "⚔️ 外部競品橫向對標（海底撈 vs. 青花驕）",
        ]
    )

    with tab1:
        render_map_tab(snapshot=snapshot, region_filter=selection.region_filter)

    with tab2:
        branch_info = get_branch_detail(selection.selected_branch, snapshot=snapshot)
        bt_df, early_info = _cached_backtest(
            branch_name=selection.selected_branch,
            rolling_days=selection.rolling_days,
            yellow_sigma=selection.yellow_sigma,
            red_sigma=selection.red_sigma,
            min_sample_size=selection.min_sample_size,
            mode=selection.alert_mode,
            fallback_increase_threshold=selection.fallback_increase_threshold,
            fallback_absolute_threshold=selection.fallback_absolute_threshold,
        )
        hidden_df = get_hidden_negatives_df(branch_name=selection.selected_branch, limit=50)
        weekly_summary = get_weekly_improvement_summary(
            branch_name=selection.selected_branch,
            snapshot=snapshot,
        )
        render_backtest_tab(
            branch_info=branch_info,
            bt_df=bt_df,
            early_info=early_info,
            hidden_df=hidden_df,
            weekly_summary=weekly_summary,
            rolling_days=selection.rolling_days,
        )

    with tab3:
        render_competitor_tab(snapshot=snapshot, selected_branch=selection.selected_branch)


if __name__ == "__main__":
    main()
