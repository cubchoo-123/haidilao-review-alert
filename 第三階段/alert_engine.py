"""後端 C：統計預警、去灌水星等、歷史回測與競品基準核心引擎。

讀取 stores_meta.csv 與 reviews_analyzed.csv，整合 spc_calculator.py 完成：
1. 各分店紅／黃／綠燈異常預警判定（支援動態閾值與備案模式）。
2. 原始星等 vs. 去灌水真實星等落差還原與 4 顆星隱性負評統計。
3. 時間軸歷史回測序列（累積總星等 Before vs. 近期維度負評率 After）與提早預警週數量化。
4. 海底撈 vs. 青花驕北、中、南五大維度競品基準線（Benchmark）計算。
5. 輸出標準化 branch_status.json 與 backtest_data.csv 供後端 D 與 UI 前端使用。
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.config import (
    BACKTEST_DATA_PATH,
    BRANCH_STATUS_PATH,
    COMPETITOR_BRAND,
    DIMENSION_LABELS,
    PRIMARY_BRAND,
    REVIEWS_ANALYZED_PATH,
    SCORE_COLUMNS,
    STORES_META_PATH,
    VALID_REGIONS,
    ensure_directories,
)
from 第一階段.validators import validate_reviews_analyzed, validate_stores_meta
from 第三階段.spc_calculator import (
    AlertConfig,
    SEVERITY_RANK,
    evaluate_branch_alerts,
)


def prepare_analyzed_dataframe(reviews_df: pd.DataFrame) -> pd.DataFrame:
    """驗證並加上日期時間欄位（date_dt）供滑動視窗與回測切片使用。"""
    df = reviews_df.copy()
    validate_reviews_analyzed(df)
    df["date_dt"] = pd.to_datetime(df["date"], format="%Y-%m-%d")
    df["is_incentivized"] = df["is_incentivized"].astype(bool)
    df["is_hidden_neg"] = df["is_hidden_neg"].astype(bool)
    return df


def _compute_dimension_radar_metrics(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """計算五大服務維度之滿意度分數（0～100，供雷達圖使用）與負評率。"""
    metrics: dict[str, dict[str, Any]] = {}
    for col in SCORE_COLUMNS:
        mentioned = df[col].dropna()
        count = int(len(mentioned))
        if count == 0:
            metrics[col] = {
                "label": DIMENSION_LABELS[col],
                "mentions": 0,
                "satisfaction_score": 50.0,
                "neg_rate": 0.0,
                "pos_rate": 0.0,
            }
            continue

        mean_val = float(mentioned.mean())  # 介於 -1 ~ +1
        # 線性轉換為 0～100 分（-1 -> 0, 0 -> 50, +1 -> 100）
        satisfaction = round(((mean_val + 1.0) / 2.0) * 100.0, 1)
        neg_rate = round(float((mentioned == -1).mean()), 4)
        pos_rate = round(float((mentioned == 1).mean()), 4)
        metrics[col] = {
            "label": DIMENSION_LABELS[col],
            "mentions": count,
            "satisfaction_score": satisfaction,
            "neg_rate": neg_rate,
            "pos_rate": pos_rate,
        }
    return metrics


def _extract_top_pain_points(recent_df: pd.DataFrame, top_n: int = 5) -> list[dict[str, Any]]:
    """統計近期評論中出現頻率最高的核心痛點摘要。"""
    pains = [
        str(text).strip()
        for text in recent_df["pain_point"].dropna().tolist()
        if str(text).strip() != ""
    ]
    counter = Counter(pains)
    return [{"pain_point": pain, "count": count} for pain, count in counter.most_common(top_n)]


def compute_branch_backtest(
    branch_df: pd.DataFrame,
    brand: str,
    branch: str,
    config: AlertConfig,
    step_days: int = 7,
    min_warmup_days: int = 42,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """以無未來資訊洩漏方式沿時間軸逐週回測，量化提早預警週數。

    回傳：
      1. 該分店各回測日期之 DataFrame（含累積總星等、去灌水累積星等、各維度近期負評率與燈號）。
      2. 提早預警量化摘要字典（first_alert_date、early_warning_weeks 等）。
    """
    if branch_df.empty:
        return pd.DataFrame(), {
            "has_recent_alert": False,
            "first_alert_date": None,
            "total_rating_drop_date": None,
            "early_warning_days": 0,
            "early_warning_weeks": 0.0,
            "unnoticed_by_total_rating": False,
        }

    min_date = branch_df["date_dt"].min()
    max_date = branch_df["date_dt"].max()
    span_days = int((max_date - min_date).days)

    # 依分店實際評論時間跨度自適應調整暖機期與取樣步長，確保中短期真實資料也能畫出平滑回測曲線
    if span_days >= 90:
        effective_warmup = min_warmup_days
        effective_step = step_days
    elif span_days >= 25:
        effective_warmup = max(7, span_days // 5)
        effective_step = 3
    else:
        effective_warmup = max(1, span_days // 4)
        effective_step = max(1, span_days // 7)

    start_date = min(min_date + pd.Timedelta(days=effective_warmup), max_date)

    # 產生固定步長之時間序列，並確保最新截止日一定納入最後一點
    eval_dates = list(pd.date_range(start=start_date, end=max_date, freq=f"{effective_step}D"))
    if not eval_dates or eval_dates[-1] != max_date:
        eval_dates.append(max_date)

    rows: list[dict[str, Any]] = []
    for snap_date in eval_dates:
        up_to_df = branch_df[branch_df["date_dt"] <= snap_date]
        if up_to_df.empty:
            continue

        cum_avg = float(up_to_df["rating"].mean())
        non_inc = up_to_df[~up_to_df["is_incentivized"]]
        cum_true = float(non_inc["rating"].mean()) if not non_inc.empty else cum_avg

        alert_eval = evaluate_branch_alerts(up_to_df, as_of_date=snap_date, config=config)
        dims = alert_eval["dimensions"]

        # 計算所有維度中的最高近期負評率（僅計入達到有效提及數或至少 1 則之維度）
        dim_rates = {col: dims[col]["recent_neg_rate"] for col in SCORE_COLUMNS}
        max_dim_col = max(SCORE_COLUMNS, key=lambda c: dim_rates[c])

        # 計算近期視窗去灌水後之整體負評率（避免被大量點名店員灌水好評稀釋失真）
        win_start = snap_date - pd.Timedelta(days=config.rolling_days - 1)
        win_df = up_to_df[up_to_df["date_dt"] >= win_start]
        non_inc_win = win_df[~win_df["is_incentivized"]]
        eval_win = non_inc_win if not non_inc_win.empty else win_df
        if not eval_win.empty:
            any_neg_mask = (eval_win[SCORE_COLUMNS] == -1).any(axis=1)
            overall_recent_neg_rate = float(any_neg_mask.mean())
        else:
            overall_recent_neg_rate = 0.0

        triggered_dim_names = "、".join(
            d["dimension_label"] for d in alert_eval.get("triggered_dimensions", [])
        ) or "無"

        row: dict[str, Any] = {
            "brand": brand,
            "branch": branch,
            "date": snap_date.strftime("%Y-%m-%d"),
            "cumulative_reviews": int(len(up_to_df)),
            "cumulative_avg_rating": round(cum_avg, 3),
            "cumulative_true_rating": round(cum_true, 3),
            "overall_recent_neg_rate": round(overall_recent_neg_rate, 4),
            "max_dim_neg_rate": round(dim_rates[max_dim_col], 4),
            "max_dim_name": DIMENSION_LABELS[max_dim_col],
            "alert_status": alert_eval["status"],
            "triggered_dims": triggered_dim_names,
        }
        for col in SCORE_COLUMNS:
            d_info = dims[col]
            row[f"neg_rate_{col}"] = round(dim_rates[col], 4)
            row[f"status_{col}"] = d_info["status"]
            row[f"yellow_th_{col}"] = round(float(d_info["yellow_threshold"]), 4)
            row[f"red_th_{col}"] = round(float(d_info["red_threshold"]), 4)
            row[f"mentions_{col}"] = int(d_info["recent_mentions"])
            row[f"neg_cnt_{col}"] = int(d_info["recent_neg_count"])
        rows.append(row)

    bt_df = pd.DataFrame(rows)
    early_summary = _quantify_early_warning(bt_df, drop_threshold=0.10)
    return bt_df, early_summary


def _quantify_early_warning(bt_df: pd.DataFrame, drop_threshold: float = 0.10) -> dict[str, Any]:
    """量化系統較「傳統累積總星等下跌 >= 0.10 星」提早幾週發出預警。"""
    default_summary: dict[str, Any] = {
        "has_recent_alert": False,
        "first_alert_date": None,
        "total_rating_drop_date": None,
        "early_warning_days": 0,
        "early_warning_weeks": 0.0,
        "unnoticed_by_total_rating": False,
    }
    if bt_df.empty:
        return default_summary

    # 若最新一天為黃燈或紅燈，往前追溯連續預警的起點（最近 45 天內）
    latest_status = str(bt_df.iloc[-1]["alert_status"])
    if latest_status not in ("yellow", "red"):
        return default_summary

    dates = pd.to_datetime(bt_df["date"])
    latest_date = dates.iloc[-1]
    recent_cut = latest_date - pd.Timedelta(days=45)
    recent_slice = bt_df[dates >= recent_cut].reset_index(drop=True)

    alert_rows = recent_slice[recent_slice["alert_status"].isin(["yellow", "red"])]
    if alert_rows.empty:
        return default_summary

    first_idx = int(alert_rows.index[0])
    first_alert_date_str = str(recent_slice.loc[first_idx, "date"])
    first_alert_dt = pd.to_datetime(first_alert_date_str)

    # 取預警當下（或之前一點）的累積總星等作為傳統總星等基準
    baseline_rating = float(recent_slice.loc[first_idx, "cumulative_avg_rating"])
    after_slice = recent_slice.iloc[first_idx:]
    dropped_rows = after_slice[
        after_slice["cumulative_avg_rating"] <= (baseline_rating - drop_threshold)
    ]

    if not dropped_rows.empty:
        drop_date_str = str(dropped_rows.iloc[0]["date"])
        drop_dt = pd.to_datetime(drop_date_str)
        lead_days = max(0, int((drop_dt - first_alert_dt).days))
        unnoticed = False
    else:
        # 直到最新資料日期為止，累積總星等仍未下跌達 0.10 星（僅統計實際已持續警戒天數，不推測未來）
        drop_date_str = None
        lead_days = max(0, int((latest_date - first_alert_dt).days))
        unnoticed = True

    return {
        "has_recent_alert": True,
        "first_alert_date": first_alert_date_str,
        "total_rating_drop_date": drop_date_str,
        "early_warning_days": lead_days,
        "early_warning_weeks": round(lead_days / 7.0, 1),
        "unnoticed_by_total_rating": unnoticed,
    }


def compute_competitor_benchmark(
    reviews_df: pd.DataFrame,
    stores_df: pd.DataFrame,
) -> dict[str, Any]:
    """計算海底撈 vs. 青花驕（全台與北／中／南分區）之五大維度基準線與星等落差。"""
    merged = reviews_df.merge(
        stores_df[["brand", "branch", "region"]],
        on=["brand", "branch"],
        how="left",
    )

    def _summarize_group(sub_df: pd.DataFrame) -> dict[str, Any]:
        if sub_df.empty:
            return {
                "review_count": 0,
                "original_avg_rating": 0.0,
                "true_avg_rating": 0.0,
                "incentivized_ratio": 0.0,
                "hidden_neg_ratio": 0.0,
                "dimensions": _compute_dimension_radar_metrics(sub_df),
            }
        orig_avg = float(sub_df["rating"].mean())
        non_inc = sub_df[~sub_df["is_incentivized"]]
        true_avg = float(non_inc["rating"].mean()) if not non_inc.empty else orig_avg
        high_star = sub_df[sub_df["rating"] >= 4]
        hidden_ratio = float(high_star["is_hidden_neg"].mean()) if not high_star.empty else 0.0
        return {
            "review_count": int(len(sub_df)),
            "original_avg_rating": round(orig_avg, 2),
            "true_avg_rating": round(true_avg, 2),
            "incentivized_ratio": round(float(sub_df["is_incentivized"].mean()), 4),
            "hidden_neg_ratio": round(hidden_ratio, 4),
            "dimensions": _compute_dimension_radar_metrics(sub_df),
        }

    overall = {
        PRIMARY_BRAND: _summarize_group(merged[merged["brand"] == PRIMARY_BRAND]),
        COMPETITOR_BRAND: _summarize_group(merged[merged["brand"] == COMPETITOR_BRAND]),
    }

    by_region: dict[str, dict[str, Any]] = {}
    for region in VALID_REGIONS:
        region_df = merged[merged["region"] == region]
        by_region[region] = {
            PRIMARY_BRAND: _summarize_group(region_df[region_df["brand"] == PRIMARY_BRAND]),
            COMPETITOR_BRAND: _summarize_group(region_df[region_df["brand"] == COMPETITOR_BRAND]),
        }

    return {"overall": overall, "by_region": by_region}


def compute_system_analytics(
    reviews_df: pd.DataFrame,
    stores_df: pd.DataFrame,
    config: AlertConfig | None = None,
    as_of_date: pd.Timestamp | None = None,
    include_backtest: bool = True,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """核心統計分析入口（純記憶體運算，方便 UI 滑桿即時重算而不重寫磁碟）。"""
    active_config = config or AlertConfig()
    validate_stores_meta(stores_df)
    prepared_df = prepare_analyzed_dataframe(reviews_df)

    resolved_as_of = as_of_date or prepared_df["date_dt"].max()
    window_start = resolved_as_of - pd.Timedelta(days=active_config.rolling_days - 1)

    branch_records: list[dict[str, Any]] = []
    backtest_frames: list[pd.DataFrame] = []

    for store in stores_df.itertuples(index=False):
        b_df = prepared_df[
            (prepared_df["brand"] == store.brand) & (prepared_df["branch"] == store.branch)
        ].copy()

        total_reviews = int(len(b_df))
        if total_reviews == 0:
            continue

        orig_avg = float(b_df["rating"].mean())
        inc_mask = b_df["is_incentivized"]
        inc_count = int(inc_mask.sum())
        inc_ratio = float(inc_count / total_reviews)
        non_inc_df = b_df[~inc_mask]
        true_avg = float(non_inc_df["rating"].mean()) if not non_inc_df.empty else orig_avg
        inflation_gap = round(orig_avg - true_avg, 2)

        high_star_df = b_df[b_df["rating"] >= 4]
        hidden_neg_count = int(high_star_df["is_hidden_neg"].sum())
        hidden_neg_ratio = (
            float(hidden_neg_count / len(high_star_df)) if not high_star_df.empty else 0.0
        )

        # SPC 預警評估
        alert_eval = evaluate_branch_alerts(
            branch_df=b_df,
            as_of_date=resolved_as_of,
            config=active_config,
        )

        # 近期視窗痛點摘要
        recent_df = b_df[(b_df["date_dt"] >= window_start) & (b_df["date_dt"] <= resolved_as_of)]
        top_pain_points = _extract_top_pain_points(recent_df, top_n=5)

        # 歷史回測
        if include_backtest:
            bt_df, early_summary = compute_branch_backtest(
                branch_df=b_df,
                brand=str(store.brand),
                branch=str(store.branch),
                config=active_config,
            )
            if not bt_df.empty:
                backtest_frames.append(bt_df)
        else:
            early_summary = {
                "has_recent_alert": alert_eval["status"] in ("yellow", "red"),
                "first_alert_date": None,
                "total_rating_drop_date": None,
                "early_warning_days": 0,
                "early_warning_weeks": 0.0,
                "unnoticed_by_total_rating": False,
            }

        branch_records.append(
            {
                "brand": str(store.brand),
                "branch": str(store.branch),
                "region": str(store.region),
                "lat": float(store.lat),
                "lon": float(store.lon),
                "total_reviews": total_reviews,
                "recent_reviews": int(len(recent_df)),
                "original_avg_rating": round(orig_avg, 2),
                "true_avg_rating": round(true_avg, 2),
                "rating_inflation_gap": inflation_gap,
                "incentivized_count": inc_count,
                "incentivized_ratio": round(inc_ratio, 4),
                "hidden_neg_count": hidden_neg_count,
                "hidden_neg_ratio": round(hidden_neg_ratio, 4),
                "status": alert_eval["status"],
                "status_label": alert_eval["status_label"],
                "triggered_dimensions": alert_eval["triggered_dimensions"],
                "dimensions": alert_eval["dimensions"],
                "radar_metrics": _compute_dimension_radar_metrics(b_df),
                "recent_top_pain_points": top_pain_points,
                "early_warning": early_summary,
            }
        )

    # 依嚴重度（紅 > 黃 > 綠）與灌水落差排序
    branch_records.sort(
        key=lambda r: (
            r["brand"] != PRIMARY_BRAND,
            -SEVERITY_RANK[r["status"]],
            -r["rating_inflation_gap"],
            r["branch"],
        )
    )

    # 總部主軸 KPI（統一採「全台有效評論加權平均」，確保分頁 1 與分頁 3 競品對標數字 100% 一致）
    primary_branches = [b for b in branch_records if b["brand"] == PRIMARY_BRAND]
    primary_reviews = prepared_df[prepared_df["brand"] == PRIMARY_BRAND]
    primary_non_inc = primary_reviews[~primary_reviews["is_incentivized"]]
    weighted_orig_avg = (
        round(float(primary_reviews["rating"].mean()), 2) if not primary_reviews.empty else 0.0
    )
    weighted_true_avg = (
        round(float(primary_non_inc["rating"].mean()), 2)
        if not primary_non_inc.empty
        else weighted_orig_avg
    )
    weighted_inc_ratio = (
        round(float(primary_reviews["is_incentivized"].mean()), 4)
        if not primary_reviews.empty
        else 0.0
    )

    summary_kpi = {
        "primary_brand": PRIMARY_BRAND,
        "total_primary_branches": len(primary_branches),
        "total_primary_reviews": int(len(primary_reviews)),
        "red_count": sum(1 for b in primary_branches if b["status"] == "red"),
        "yellow_count": sum(1 for b in primary_branches if b["status"] == "yellow"),
        "green_count": sum(1 for b in primary_branches if b["status"] == "green"),
        "avg_original_rating": weighted_orig_avg,
        "avg_true_rating": weighted_true_avg,
        "avg_incentivized_ratio": weighted_inc_ratio,
        "total_hidden_negatives": sum(b["hidden_neg_count"] for b in primary_branches),
    }

    competitor_benchmark = compute_competitor_benchmark(prepared_df, stores_df)

    status_payload: dict[str, Any] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "as_of_date": resolved_as_of.strftime("%Y-%m-%d"),
        "config": asdict(active_config),
        "summary_kpi": summary_kpi,
        "branches": branch_records,
        "competitor_benchmark": competitor_benchmark,
    }

    all_backtest_df = (
        pd.concat(backtest_frames, ignore_index=True) if backtest_frames else pd.DataFrame()
    )
    return status_payload, all_backtest_df


def run_alert_pipeline(
    reviews_path: Path = REVIEWS_ANALYZED_PATH,
    stores_meta_path: Path = STORES_META_PATH,
    status_output_path: Path = BRANCH_STATUS_PATH,
    backtest_output_path: Path = BACKTEST_DATA_PATH,
    config: AlertConfig | None = None,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """執行後端 C 完整批次計算並將結果輸出至 branch_status.json 與 backtest_data.csv。"""
    ensure_directories()
    reviews_df = pd.read_csv(reviews_path, encoding="utf-8-sig")
    stores_df = pd.read_csv(stores_meta_path, encoding="utf-8-sig")

    status_payload, backtest_df = compute_system_analytics(
        reviews_df=reviews_df,
        stores_df=stores_df,
        config=config,
        include_backtest=True,
    )

    status_output_path = Path(status_output_path)
    status_output_path.parent.mkdir(parents=True, exist_ok=True)
    with status_output_path.open("w", encoding="utf-8") as file_obj:
        json.dump(status_payload, file_obj, ensure_ascii=False, indent=2)

    backtest_output_path = Path(backtest_output_path)
    backtest_output_path.parent.mkdir(parents=True, exist_ok=True)
    backtest_df.to_csv(backtest_output_path, index=False, encoding="utf-8-sig")

    return status_payload, backtest_df


def main() -> None:
    """命令列執行入口。"""
    parser = argparse.ArgumentParser(description="後端 C：執行 SPC 預警計算與歷史回測")
    parser.add_argument("--reviews", type=Path, default=REVIEWS_ANALYZED_PATH)
    parser.add_argument("--meta", type=Path, default=STORES_META_PATH)
    parser.add_argument("--status-out", type=Path, default=BRANCH_STATUS_PATH)
    parser.add_argument("--backtest-out", type=Path, default=BACKTEST_DATA_PATH)
    parser.add_argument("--rolling-days", type=int, default=14)
    parser.add_argument("--yellow-sigma", type=float, default=1.5)
    parser.add_argument("--red-sigma", type=float, default=2.0)
    parser.add_argument("--mode", choices=["spc", "fallback"], default="spc")
    args = parser.parse_args()

    cfg = AlertConfig(
        rolling_days=args.rolling_days,
        yellow_sigma=args.yellow_sigma,
        red_sigma=args.red_sigma,
        mode=args.mode,
    )
    payload, backtest_df = run_alert_pipeline(
        reviews_path=args.reviews,
        stores_meta_path=args.meta,
        status_output_path=args.status_out,
        backtest_output_path=args.backtest_out,
        config=cfg,
    )
    kpi = payload["summary_kpi"]
    print(f"統計預警與歷史回測完成（基準日：{payload['as_of_date']}）：")
    print(
        f"  - 海底撈全台 {kpi['total_primary_branches']} 店："
        f"紅燈 {kpi['red_count']} / 黃燈 {kpi['yellow_count']} / 綠燈 {kpi['green_count']}"
    )
    print(
        f"  - 平均原始星等 {kpi['avg_original_rating']} vs. 真實無灌水星等 {kpi['avg_true_rating']}"
        f"（平均灌水比例 {kpi['avg_incentivized_ratio']:.1%}）"
    )
    print(f"  - 歷史回測序列筆數：{len(backtest_df)}")
    print(f"  - 輸出檔案：{args.status_out}、{args.backtest_out}")


if __name__ == "__main__":
    main()
