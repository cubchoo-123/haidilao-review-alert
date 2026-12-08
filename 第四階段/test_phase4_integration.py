"""第四階段全系統整合與 UI 互動驗收測試（對應 Milestone 4 與 UI 前端）。

驗證內容：
1. 三大分頁所有 Plotly 圖表建構器在全台 15 間分店、14/30 天視窗與 SPC/備案模式下皆無報錯。
2. 透過 Streamlit 官方 AppTest 實際啟動 app.py，驗證首次載入、切換分店、
   調整側邊欄滑動視窗與預警模式，以及點擊「發送測試預警信」按鈕全程零異常崩潰。
"""

from __future__ import annotations

import plotly.graph_objects as go
from streamlit.testing.v1 import AppTest

from src.config import PRIMARY_BRAND, PROJECT_ROOT
from 第三階段.notifier_api import (
    get_all_branches_df,
    get_branch_backtest_df,
    get_competitor_radar_data,
    get_dashboard_snapshot,
)
from 第四階段.tab_backtest import build_backtest_dual_axis_chart
from 第四階段.tab_competitor import (
    build_competitor_neg_rate_chart,
    build_competitor_radar_chart,
)
from 第四階段.tab_map import build_rating_gap_chart, build_taiwan_alert_map


def test_all_chart_builders_across_all_branches_and_modes() -> None:
    """驗證所有分店與門檻模式下，三大分頁 Plotly 圖表皆能穩定繪製。"""
    for rolling_days, mode in ((14, "spc"), (30, "fallback")):
        snapshot = get_dashboard_snapshot(rolling_days=rolling_days, mode=mode)
        branches_df = get_all_branches_df(snapshot=snapshot, brand_filter=PRIMARY_BRAND)
        assert len(branches_df) == 15

        map_fig = build_taiwan_alert_map(branches_df)
        gap_fig = build_rating_gap_chart(branches_df)
        assert isinstance(map_fig, go.Figure) and len(map_fig.data) >= 1
        assert isinstance(gap_fig, go.Figure) and len(gap_fig.data) == 2

    # 逐一測試全數 15 間主角分店之單店回測圖與競品雷達圖
    snapshot_default = get_dashboard_snapshot(rolling_days=14, mode="spc")
    primary_branches = [
        b["branch"] for b in snapshot_default["branches"] if b["brand"] == PRIMARY_BRAND
    ]
    for branch_name in primary_branches:
        bt_df, early_info = get_branch_backtest_df(branch_name, rolling_days=14)
        bt_fig = build_backtest_dual_axis_chart(
            bt_df=bt_df,
            neg_rate_col="overall_recent_neg_rate",
            neg_rate_label="整體近期負評率",
            early_info=early_info,
        )
        assert isinstance(bt_fig, go.Figure) and len(bt_fig.data) >= 3

        radar_data = get_competitor_radar_data(target_branch=branch_name, snapshot=snapshot_default)
        radar_fig = build_competitor_radar_chart(radar_data)
        neg_bar_fig = build_competitor_neg_rate_chart(radar_data)
        assert isinstance(radar_fig, go.Figure) and len(radar_fig.data) == 2
        assert isinstance(neg_bar_fig, go.Figure) and len(neg_bar_fig.data) == 2


def test_streamlit_app_headless_render_and_interactions() -> None:
    """以 Streamlit AppTest 無頭啟動 app.py，驗證分店切換、滑桿調整與測試寄信零崩潰。"""
    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=30)
    at.run()
    assert not at.exception, f"app.py 首次載入發生異常：{at.exception}"
    assert not at.error, f"app.py 顯示錯誤訊息：{at.error}"
    assert len(at.tabs) == 3

    # 1. 切換側邊欄分店至「台中大遠百店」
    at.sidebar.selectbox[1].select("台中大遠百店").run()
    assert not at.exception, f"切換分店後發生異常：{at.exception}"

    # 2. 切換滑動視窗至 30 天，並切換至「固定比例備案」模式
    at.sidebar.radio[0].set_value(30).run()
    assert not at.exception, f"切換 30 天視窗後發生異常：{at.exception}"

    at.sidebar.radio[1].set_value("固定比例備案").run()
    assert not at.exception, f"切換固定比例備案模式後發生異常：{at.exception}"

    # 3. 調整側邊欄滑桿數值並驗證重算穩定
    at.sidebar.slider[0].set_value(15).run()
    assert not at.exception, f"拖拉備案上升門檻滑桿發生異常：{at.exception}"

    # 4. 點擊「發送測試預警信」按鈕，驗證回饋訊息正常呈現
    at.sidebar.button[0].click().run()
    assert not at.exception, f"點擊測試寄信按鈕發生異常：{at.exception}"
    assert (len(at.info) + len(at.success) + len(at.warning)) >= 1
