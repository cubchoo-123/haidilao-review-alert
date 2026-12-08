"""第三階段自動化驗收測試（對應 Milestone 3 與後端 C / D）。

驗證內容：
1. SPC 小樣本防呆（<5 則有效提及絕不誤報）與動態閾值（μ + 1.5σ / μ + 2σ）計算正確性。
2. 固定比例備案（歷史不足自動切換與手動模式切換）。
3. alert_engine 端對端產出 branch_status.json 與 backtest_data.csv，精準揪出主力紅燈案例與灌水落差。
4. email_notifier 乾跑預覽模式與模擬 SMTP 真實寄信流程。
5. notifier_api 所有前端查詢函式與動態門檻即時重算穩定無報錯。
"""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from src.config import (
    BACKTEST_DATA_PATH,
    BRANCH_STATUS_PATH,
    COMPETITOR_BRAND,
    PRIMARY_BRAND,
    REVIEWS_ANALYZED_PATH,
    STORES_META_PATH,
)
from 第三階段.alert_engine import run_alert_pipeline
from 第三階段.email_notifier import send_alert_email
from 第三階段.notifier_api import (
    get_all_branches_df,
    get_branch_backtest_df,
    get_branch_detail,
    get_competitor_radar_data,
    get_dashboard_snapshot,
    get_hidden_negatives_df,
    get_weekly_improvement_summary,
    trigger_alert_email,
)
from 第三階段.spc_calculator import AlertConfig, evaluate_dimension_alert


def _make_synthetic_branch_df(
    history_window_rates: list[tuple[int, int]],
    recent_neg: int,
    recent_total: int,
    window_days: int = 14,
) -> tuple[pd.DataFrame, pd.Timestamp]:
    """建立可控的單店測試評論 DataFrame 以精準驗證 SPC 數學公式。"""
    as_of = date(2026, 12, 4)
    rows: list[dict[str, Any]] = []

    # 依序塞入各歷史視窗資料
    for win_idx, (neg_cnt, total_cnt) in enumerate(history_window_rates, start=1):
        base_day = as_of - timedelta(days=win_idx * window_days + 2)
        for i in range(total_cnt):
            rows.append(
                {
                    "date_dt": pd.Timestamp(base_day - timedelta(days=i % 5)),
                    "wait_score": -1 if i < neg_cnt else 1,
                }
            )

    # 塞入近期視窗資料
    for i in range(recent_total):
        rows.append(
            {
                "date_dt": pd.Timestamp(as_of - timedelta(days=i % window_days)),
                "wait_score": -1 if i < recent_neg else 1,
            }
        )

    return pd.DataFrame(rows), pd.Timestamp(as_of)


def test_spc_small_sample_guard_prevents_false_alarm() -> None:
    """驗證近期有效提及數 < 5 則時，即使負評率 100% 也必須被防呆擋下維持綠燈。"""
    history = [(1, 10), (1, 10), (2, 10), (1, 10), (1, 10)]  # 歷史負評率約 12%
    cfg = AlertConfig(rolling_days=14, yellow_sigma=1.5, red_sigma=2.0, min_sample_size=5)

    # 僅 4 則提及且全為負評 -> 必須被防呆擋下
    df_small, as_of = _make_synthetic_branch_df(history, recent_neg=4, recent_total=4)
    res_small = evaluate_dimension_alert(df_small, "wait_score", as_of, cfg)
    assert res_small["sample_guard_blocked"] is True
    assert res_small["status"] == "green"

    # 達 5 則提及且全為負評 -> 立即觸發紅燈
    df_valid, as_of = _make_synthetic_branch_df(history, recent_neg=5, recent_total=5)
    res_valid = evaluate_dimension_alert(df_valid, "wait_score", as_of, cfg)
    assert res_valid["sample_guard_blocked"] is False
    assert res_valid["status"] == "red"
    assert res_valid["method_used"] == "spc"


def test_spc_dynamic_thresholds_and_fallback_mode() -> None:
    """驗證黃／紅燈動態門檻區間與歷史不足自動退回固定比例備案。"""
    # 歷史 5 期負評率：0.1, 0.2, 0.1, 0.2, 0.1 -> mean=0.14, std≈0.0548
    # yellow_threshold ≈ 0.222, red_threshold ≈ 0.250
    history = [(1, 10), (2, 10), (1, 10), (2, 10), (1, 10)]
    cfg_spc = AlertConfig(rolling_days=14, yellow_sigma=1.5, red_sigma=2.0, min_sample_size=5)

    # 近期負評率 23%（介於黃紅燈之間）-> 黃燈
    df_yellow, as_of = _make_synthetic_branch_df(history, recent_neg=23, recent_total=100)
    res_yellow = evaluate_dimension_alert(df_yellow, "wait_score", as_of, cfg_spc)
    assert res_yellow["status"] == "yellow"
    assert res_yellow["method_used"] == "spc"

    # 歷史僅有 2 期（不足 min_history_windows=4）-> 自動切換為固定比例備案
    short_history = [(1, 10), (1, 10)]
    df_short, as_of = _make_synthetic_branch_df(short_history, recent_neg=3, recent_total=10)
    res_auto_fallback = evaluate_dimension_alert(df_short, "wait_score", as_of, cfg_spc)
    assert res_auto_fallback["method_used"] == "fallback"
    assert res_auto_fallback["status"] == "red"

    # 手動切換 fallback 模式
    cfg_fb = AlertConfig(mode="fallback", fallback_increase_threshold=0.12)
    res_manual_fb = evaluate_dimension_alert(df_yellow, "wait_score", as_of, cfg_fb)
    assert res_manual_fb["method_used"] == "fallback"


def test_alert_engine_pipeline_and_hero_cases(tmp_path: Path) -> None:
    """驗證後端 C 完整管線輸出格式、台南南紡店紅燈提早預警與台中大遠百店灌水落差。"""
    status_json = tmp_path / "branch_status.json"
    backtest_csv = tmp_path / "backtest_data.csv"

    payload, bt_df = run_alert_pipeline(
        reviews_path=REVIEWS_ANALYZED_PATH,
        stores_meta_path=STORES_META_PATH,
        status_output_path=status_json,
        backtest_output_path=backtest_csv,
    )

    assert status_json.exists()
    assert backtest_csv.exists()
    loaded = json.loads(status_json.read_text(encoding="utf-8"))
    assert len(loaded["branches"]) == 18
    assert not bt_df.empty

    by_branch = {b["branch"]: b for b in payload["branches"]}

    # 驗證主力紅燈案例：台南南紡店必須觸發紅燈且具備提早預警量化指標
    nanfang = by_branch["台南南紡店"]
    assert nanfang["status"] == "red"
    triggered_keys = {d["dimension"] for d in nanfang["triggered_dimensions"]}
    assert triggered_keys & {"wait_score", "service_score"}
    assert nanfang["early_warning"]["has_recent_alert"] is True
    assert nanfang["early_warning"]["early_warning_weeks"] >= 1.0

    # 驗證高灌水落差案例：台中大遠百店原始星等明顯高於去灌水真實星等
    taichung = by_branch["台中大遠百店"]
    assert taichung["incentivized_ratio"] >= 0.25
    assert taichung["rating_inflation_gap"] > 0.10

    # 驗證競品基準線完整涵蓋海底撈與青花驕北中南分區
    bench = payload["competitor_benchmark"]
    assert PRIMARY_BRAND in bench["overall"]
    assert COMPETITOR_BRAND in bench["overall"]
    assert set(bench["by_region"].keys()) == {"北", "中", "南"}


def test_email_notifier_dry_run_and_mock_smtp(monkeypatch: pytest.MonkeyPatch) -> None:
    """驗證紅燈預警信在乾跑預覽與模擬 Gmail SMTP 真實寄送兩條路徑皆正常運作。"""
    snapshot = get_dashboard_snapshot()
    nanfang = get_branch_detail("台南南紡店", snapshot=snapshot)

    # 1. 乾跑預覽模式
    dry_res = send_alert_email(
        alert_branches=[nanfang],
        as_of_date=snapshot["as_of_date"],
        recipients=["boss@example.com"],
        dry_run=True,
    )
    assert dry_res.dry_run is True
    assert dry_res.sent is False
    assert "台南南紡店" in dry_res.subject
    assert "<table" in dry_res.preview_html

    # 2. 模擬真實 Gmail SMTP 連線與寄出流程
    smtp_calls: dict[str, Any] = {}

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int = 15) -> None:
            smtp_calls["host"] = host
            smtp_calls["port"] = port

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, *_: Any) -> None:
            return None

        def starttls(self) -> None:
            smtp_calls["tls"] = True

        def login(self, user: str, password: str) -> None:
            smtp_calls["user"] = user
            smtp_calls["password"] = password

        def send_message(self, msg: Any) -> None:
            smtp_calls["subject"] = msg["Subject"]
            smtp_calls["to"] = msg["To"]

    monkeypatch.setenv("SMTP_USER", "alert_bot@gmail.com")
    monkeypatch.setenv("SMTP_APP_PASSWORD", "abcd-efgh-ijkl-mnop")

    real_res = send_alert_email(
        alert_branches=[nanfang],
        as_of_date=snapshot["as_of_date"],
        recipients=["hq@example.com"],
        dry_run=False,
        smtp_factory=FakeSMTP,
    )
    assert real_res.sent is True
    assert real_res.dry_run is False
    assert smtp_calls["tls"] is True
    assert smtp_calls["user"] == "alert_bot@gmail.com"
    assert "台南南紡店" in smtp_calls["subject"]


def test_notifier_api_facade_and_dynamic_sliders() -> None:
    """驗證後端 D 查詢 API 支援前端儀表板所有分頁資料需求與動態滑桿參數。"""
    snap_14 = get_dashboard_snapshot(rolling_days=14, yellow_sigma=1.5, red_sigma=2.0, mode="spc")
    snap_30 = get_dashboard_snapshot(rolling_days=30, mode="fallback")

    branches_df = get_all_branches_df(snapshot=snap_14, brand_filter=PRIMARY_BRAND)
    assert len(branches_df) == 15
    assert {"lat", "lon", "status", "original_avg_rating", "true_avg_rating"}.issubset(
        branches_df.columns
    )

    bt_df, early_info = get_branch_backtest_df("台南南紡店", rolling_days=14)
    assert not bt_df.empty
    assert "cumulative_avg_rating" in bt_df.columns
    assert early_info["has_recent_alert"] is True

    hidden_df = get_hidden_negatives_df(branch_name="台南南紡店")
    assert not hidden_df.empty
    assert (hidden_df["rating"] >= 4).all()

    radar = get_competitor_radar_data(target_branch="台南南紡店", snapshot=snap_14)
    assert len(radar["dimensions"]) == 5
    assert len(radar["primary_scores"]) == 5
    assert len(radar["competitor_scores"]) == 5

    summary_text = get_weekly_improvement_summary("台南南紡店", snapshot=snap_14, mode="mock")
    assert "台南南紡店" in summary_text

    mail_res = trigger_alert_email(snapshot=snap_30, dry_run=True, summary_mode="mock")
    assert mail_res.alert_branch_count >= 1
    assert mail_res.dry_run is True
