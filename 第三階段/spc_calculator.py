"""後端 C：SPC 統計製程管制動態閾值與預警燈號計算模組。

依據 SPEC.md 第 3.1 節實作：
1. 以單一分店過去歷史評論為母體，切分時間視窗計算各維度負評率之歷史平均值 μ 與標準差 σ。
2. 計算近 14 天（或近 30 天）滑動視窗負評率 P_recent。
3. 兩階段預警：黃燈（P_recent > μ + 1.5σ）、紅燈（P_recent > μ + 2.0σ）。
4. 小樣本防呆：近期提及該維度有效評論數須 >= 5 則才允許觸發任何預警燈號。
5. 固定比例備案：歷史跨度不足或標準差為 0（或手動切換備案模式）時，
   改以較基準上升超過 12%（10%～15%）或單一維度負評率突破 25% 觸發紅燈。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from src.config import (
    DEFAULT_RED_SIGMA,
    DEFAULT_ROLLING_DAYS,
    DEFAULT_YELLOW_SIGMA,
    DIMENSION_LABELS,
    FALLBACK_ABSOLUTE_THRESHOLD,
    FALLBACK_INCREASE_THRESHOLD,
    MIN_DIMENSION_SAMPLE_SIZE,
    SCORE_COLUMNS,
)

# 燈號嚴重度排序
SEVERITY_RANK: dict[str, int] = {"green": 0, "yellow": 1, "red": 2}
SEVERITY_LABELS: dict[str, str] = {
    "green": "綠燈（正常）",
    "yellow": "黃燈（異常注意）",
    "red": "紅燈（商譽預警）",
}


@dataclass(frozen=True)
class AlertConfig:
    """SPC 預警與備案門檻參數（支援前端 UI 側邊欄滑桿即時傳入調整）。"""

    rolling_days: int = DEFAULT_ROLLING_DAYS
    yellow_sigma: float = DEFAULT_YELLOW_SIGMA
    red_sigma: float = DEFAULT_RED_SIGMA
    min_sample_size: int = MIN_DIMENSION_SAMPLE_SIZE
    min_neg_count: int = 2  # 避免單一顧客負評（1/5 或 1/6）造成總部紅燈誤報
    mode: str = "spc"  # "spc"（動態閾值＋不足自動備案）或 "fallback"（強制固定比例）
    min_history_windows: int = 4
    fallback_increase_threshold: float = FALLBACK_INCREASE_THRESHOLD
    fallback_absolute_threshold: float = FALLBACK_ABSOLUTE_THRESHOLD


def _compute_historical_window_rates(
    hist_df: pd.DataFrame,
    dim_col: str,
    cutoff_date: pd.Timestamp,
    window_days: int,
) -> tuple[list[float], float]:
    """將歷史評論依 window_days 往前切分視窗，計算各期負評率列表與整體歷史負評率。"""
    mentioned = hist_df[hist_df[dim_col].notna()].copy()
    if mentioned.empty:
        return [], 0.0

    overall_hist_rate = float((mentioned[dim_col] == -1).mean())
    days_before = (cutoff_date - mentioned["date_dt"]).dt.days
    bucket_ids = (days_before // window_days).astype(int)

    bucket_rates: list[float] = []
    for _, grp in mentioned.groupby(bucket_ids):
        if len(grp) >= 1:
            bucket_rates.append(float((grp[dim_col] == -1).mean()))

    return bucket_rates, overall_hist_rate


def evaluate_dimension_alert(
    branch_df: pd.DataFrame,
    dim_col: str,
    as_of_date: pd.Timestamp,
    config: AlertConfig,
) -> dict[str, Any]:
    """計算單一分店在單一服務維度上的近期負評率、SPC 門檻與預警燈號。"""
    window_start = as_of_date - pd.Timedelta(days=config.rolling_days - 1)
    recent_df = branch_df[
        (branch_df["date_dt"] >= window_start) & (branch_df["date_dt"] <= as_of_date)
    ]
    hist_df = branch_df[branch_df["date_dt"] < window_start]

    recent_mentioned = recent_df[recent_df[dim_col].notna()]
    recent_mentions = int(len(recent_mentioned))
    recent_neg_count = int((recent_mentioned[dim_col] == -1).sum()) if recent_mentions > 0 else 0
    recent_neg_rate = float(recent_neg_count / recent_mentions) if recent_mentions > 0 else 0.0

    bucket_rates, overall_hist_rate = _compute_historical_window_rates(
        hist_df=hist_df,
        dim_col=dim_col,
        cutoff_date=window_start - pd.Timedelta(days=1),
        window_days=config.rolling_days,
    )

    if len(bucket_rates) >= 2:
        hist_mean = float(np.mean(bucket_rates))
        hist_std = float(np.std(bucket_rates, ddof=1))
    else:
        hist_mean = overall_hist_rate
        hist_std = 0.0

    # 決定採用 SPC 動態閾值或固定比例備案
    use_fallback = (
        config.mode == "fallback"
        or len(bucket_rates) < config.min_history_windows
        or hist_std < 1e-6
    )

    if not use_fallback:
        yellow_threshold = float(min(1.0, hist_mean + config.yellow_sigma * hist_std))
        red_threshold = float(min(1.0, hist_mean + config.red_sigma * hist_std))
        method_used = "spc"
    else:
        # 固定比例備案：較歷史基準上升超過門檻（或絕對值突破門檻）觸發紅燈；60% 幅度為黃燈
        yellow_threshold = float(
            min(
                hist_mean + config.fallback_increase_threshold * 0.6,
                config.fallback_absolute_threshold * 0.7,
            )
        )
        red_threshold = float(
            min(
                hist_mean + config.fallback_increase_threshold,
                config.fallback_absolute_threshold,
            )
        )
        method_used = "fallback"

    # 防呆機制：近期有效提及評論數 < min_sample_size（預設 5 則）或負評數 < min_neg_count（預設 2 則）時不觸發預警
    sample_guard_blocked = recent_mentions < config.min_sample_size
    neg_count_blocked = recent_neg_count < config.min_neg_count
    if sample_guard_blocked or neg_count_blocked:
        status = "green"
    elif not use_fallback:
        if recent_neg_rate > red_threshold:
            status = "red"
        elif recent_neg_rate > yellow_threshold:
            status = "yellow"
        else:
            status = "green"
    else:
        rate_increase = recent_neg_rate - hist_mean
        if (
            rate_increase > config.fallback_increase_threshold
            or recent_neg_rate > config.fallback_absolute_threshold
        ):
            status = "red"
        elif (
            rate_increase > config.fallback_increase_threshold * 0.6
            or recent_neg_rate > config.fallback_absolute_threshold * 0.7
        ):
            status = "yellow"
        else:
            status = "green"

    # 產生透明的防呆狀態說明，讓表格中每一列燈號與數字 100% 自洽
    if sample_guard_blocked:
        guard_reason = f"觸發防呆（提及數 < {config.min_sample_size}）"
    elif neg_count_blocked and recent_neg_count > 0:
        guard_reason = f"觸發防呆（僅 {recent_neg_count} 則偶發負評）"
    elif neg_count_blocked:
        guard_reason = "無負評（正常）"
    else:
        guard_reason = "通過雙重防呆"

    return {
        "dimension": dim_col,
        "dimension_label": DIMENSION_LABELS[dim_col],
        "status": status,
        "status_label": SEVERITY_LABELS[status],
        "method_used": method_used,
        "sample_guard_blocked": sample_guard_blocked,
        "neg_count_blocked": neg_count_blocked,
        "guard_reason": guard_reason,
        "recent_mentions": recent_mentions,
        "recent_neg_count": recent_neg_count,
        "recent_neg_rate": round(recent_neg_rate, 4),
        "hist_windows_count": len(bucket_rates),
        "hist_mean": round(hist_mean, 4),
        "hist_std": round(hist_std, 4),
        "yellow_threshold": round(yellow_threshold, 4),
        "red_threshold": round(red_threshold, 4),
    }


def evaluate_branch_alerts(
    branch_df: pd.DataFrame,
    as_of_date: pd.Timestamp,
    config: AlertConfig,
) -> dict[str, Any]:
    """彙整單一分店五大服務維度之預警結果，並決定分店整體最高燈號。"""
    dim_results: dict[str, dict[str, Any]] = {}
    worst_status = "green"
    triggered: list[dict[str, Any]] = []

    for dim_col in SCORE_COLUMNS:
        dim_eval = evaluate_dimension_alert(
            branch_df=branch_df,
            dim_col=dim_col,
            as_of_date=as_of_date,
            config=config,
        )
        dim_results[dim_col] = dim_eval
        if SEVERITY_RANK[dim_eval["status"]] > SEVERITY_RANK[worst_status]:
            worst_status = dim_eval["status"]
        if dim_eval["status"] in ("yellow", "red"):
            triggered.append(dim_eval)

    # 依燈號嚴重度與近期負評率排序異常維度
    triggered.sort(
        key=lambda item: (SEVERITY_RANK[item["status"]], item["recent_neg_rate"]),
        reverse=True,
    )

    return {
        "status": worst_status,
        "status_label": SEVERITY_LABELS[worst_status],
        "triggered_dimensions": triggered,
        "dimensions": dim_results,
    }
