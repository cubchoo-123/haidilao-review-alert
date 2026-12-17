"""後端 D：供 UI 前端呼叫的標準化查詢與推播整合介面（Facade API）。

將後端 A（分店與評論）、後端 B（AI 語意標註）、後端 C（SPC 預警與回測）
與後端 D（寄信與改善摘要）封裝為乾淨、參數化之函式庫，
確保第四階段 UI 前端（app.py）完全不需要撰寫複雜的資料清洗或統計邏輯。
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import (
    COMPETITOR_BRAND,
    DIMENSION_LABELS,
    PRIMARY_BRAND,
    REVIEWS_ANALYZED_PATH,
    SCORE_COLUMNS,
    STORES_META_PATH,
)
from 第三階段.alert_engine import (
    compute_branch_backtest,
    compute_system_analytics,
    prepare_analyzed_dataframe,
)
from 第三階段.email_notifier import EmailSendResult, send_alert_email
from 第三階段.spc_calculator import AlertConfig
from 第三階段.summary_generator import generate_weekly_improvement_summary


def _load_base_tables(
    reviews_path: Path = REVIEWS_ANALYZED_PATH,
    stores_meta_path: Path = STORES_META_PATH,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """載入標準化評論分析檔與分店基本資料表。"""
    reviews_df = pd.read_csv(reviews_path, encoding="utf-8-sig")
    stores_df = pd.read_csv(stores_meta_path, encoding="utf-8-sig")
    return reviews_df, stores_df


def get_dashboard_snapshot(
    rolling_days: int = 14,
    yellow_sigma: float = 1.5,
    red_sigma: float = 2.0,
    min_sample_size: int = 5,
    mode: str = "spc",
    fallback_increase_threshold: float = 0.12,
    fallback_absolute_threshold: float = 0.25,
    include_backtest: bool = False,
    reviews_path: Path = REVIEWS_ANALYZED_PATH,
    stores_meta_path: Path = STORES_META_PATH,
) -> dict[str, Any]:
    """依據側邊欄動態門檻即時重算全台所有分店燈號、KPI 與競品基準。"""
    reviews_df, stores_df = _load_base_tables(reviews_path, stores_meta_path)
    config = AlertConfig(
        rolling_days=rolling_days,
        yellow_sigma=yellow_sigma,
        red_sigma=red_sigma,
        min_sample_size=min_sample_size,
        mode=mode,
        fallback_increase_threshold=fallback_increase_threshold,
        fallback_absolute_threshold=fallback_absolute_threshold,
    )
    status_payload, _ = compute_system_analytics(
        reviews_df=reviews_df,
        stores_df=stores_df,
        config=config,
        include_backtest=include_backtest,
    )
    return status_payload


def get_all_branches_df(
    snapshot: dict[str, Any] | None = None,
    brand_filter: str | None = None,
    region_filter: str | None = None,
) -> pd.DataFrame:
    """將分店狀態快照轉換為扁平化 DataFrame，直接供全台地圖與總覽表繪製。"""
    data = snapshot or get_dashboard_snapshot()
    rows: list[dict[str, Any]] = []
    for item in data["branches"]:
        if brand_filter and item["brand"] != brand_filter:
            continue
        if region_filter and region_filter != "全部" and item["region"] != region_filter:
            continue

        triggered_names = "、".join(
            d["dimension_label"] for d in item.get("triggered_dimensions", [])
        ) or "無"
        top_pain = (
            item["recent_top_pain_points"][0]["pain_point"]
            if item.get("recent_top_pain_points")
            else "無明顯異常"
        )
        rows.append(
            {
                "brand": item["brand"],
                "branch": item["branch"],
                "region": item["region"],
                "lat": item["lat"],
                "lon": item["lon"],
                "status": item["status"],
                "status_label": item["status_label"],
                "total_reviews": item["total_reviews"],
                "recent_reviews": item["recent_reviews"],
                "original_avg_rating": item["original_avg_rating"],
                "true_avg_rating": item["true_avg_rating"],
                "rating_inflation_gap": item["rating_inflation_gap"],
                "incentivized_ratio": item["incentivized_ratio"],
                "hidden_neg_count": item["hidden_neg_count"],
                "hidden_neg_ratio": item["hidden_neg_ratio"],
                "triggered_dims": triggered_names,
                "top_pain_point": top_pain,
            }
        )
    return pd.DataFrame(rows)


def get_branch_detail(
    branch_name: str,
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """查詢指定分店之完整預警指標與五大維度明細。"""
    data = snapshot or get_dashboard_snapshot()
    for item in data["branches"]:
        if item["branch"] == branch_name:
            return item
    raise KeyError(f"查無指定分店：{branch_name}")


def get_branch_backtest_df(
    branch_name: str,
    rolling_days: int = 14,
    yellow_sigma: float = 1.5,
    red_sigma: float = 2.0,
    min_sample_size: int = 5,
    mode: str = "spc",
    fallback_increase_threshold: float = 0.12,
    fallback_absolute_threshold: float = 0.25,
    reviews_path: Path = REVIEWS_ANALYZED_PATH,
    stores_meta_path: Path = STORES_META_PATH,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """即時計算指定分店的歷史回測序列與提早預警量化結果（供雙軸折線圖使用）。"""
    reviews_df, stores_df = _load_base_tables(reviews_path, stores_meta_path)
    prepared_df = prepare_analyzed_dataframe(reviews_df)

    match_stores = stores_df[stores_df["branch"] == branch_name]
    if match_stores.empty:
        raise KeyError(f"stores_meta 中查無分店：{branch_name}")
    brand = str(match_stores.iloc[0]["brand"])

    branch_df = prepared_df[
        (prepared_df["brand"] == brand) & (prepared_df["branch"] == branch_name)
    ].copy()
    config = AlertConfig(
        rolling_days=rolling_days,
        yellow_sigma=yellow_sigma,
        red_sigma=red_sigma,
        min_sample_size=min_sample_size,
        mode=mode,
        fallback_increase_threshold=fallback_increase_threshold,
        fallback_absolute_threshold=fallback_absolute_threshold,
    )
    return compute_branch_backtest(
        branch_df=branch_df,
        brand=brand,
        branch=branch_name,
        config=config,
    )


def get_hidden_negatives_df(
    branch_name: str | None = None,
    limit: int = 50,
    reviews_path: Path = REVIEWS_ANALYZED_PATH,
) -> pd.DataFrame:
    """撈取 4 顆星以上隱性負評清單（按日期由新到舊排序），供管理層檢視潛在營運漏洞。"""
    df = pd.read_csv(reviews_path, encoding="utf-8-sig")
    df["is_hidden_neg"] = df["is_hidden_neg"].astype(bool)

    filtered = df[(df["rating"] >= 4) & (df["is_hidden_neg"])].copy()
    if branch_name and branch_name != "全部":
        filtered = filtered[filtered["branch"] == branch_name]

    if filtered.empty:
        return pd.DataFrame(
            columns=["date", "brand", "branch", "rating", "neg_dimensions", "pain_point", "text"]
        )

    def _collect_neg_dims(row: pd.Series) -> str:
        dims = [DIMENSION_LABELS[col] for col in SCORE_COLUMNS if row[col] == -1]
        return "、".join(dims) if dims else "綜合體驗"

    filtered["neg_dimensions"] = filtered.apply(_collect_neg_dims, axis=1)
    filtered = filtered.sort_values(by="date", ascending=False).head(limit)
    return filtered[
        ["date", "brand", "branch", "rating", "neg_dimensions", "pain_point", "text"]
    ].reset_index(drop=True)


def get_competitor_radar_data(
    target_branch: str | None = None,
    region: str | None = None,
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """回傳海底撈（單店／分區／全台）vs. 青花驕（同區／全台指標店）五大維度雷達圖資料。"""
    data = snapshot or get_dashboard_snapshot()
    benchmark = data["competitor_benchmark"]
    labels = [DIMENSION_LABELS[col] for col in SCORE_COLUMNS]

    # 決定比較範圍
    if target_branch and target_branch != "全台平均":
        branch_info = get_branch_detail(target_branch, snapshot=data)
        target_region = branch_info["region"]
        primary_label = f"{branch_info['brand']} {branch_info['branch']}"
        primary_dims = branch_info["radar_metrics"]
        comp_group = benchmark["by_region"][target_region][COMPETITOR_BRAND]
        competitor_label = f"{COMPETITOR_BRAND} {target_region}區指標店"
        region_used = target_region
    elif region and region in benchmark["by_region"]:
        primary_group = benchmark["by_region"][region][PRIMARY_BRAND]
        comp_group = benchmark["by_region"][region][COMPETITOR_BRAND]
        primary_label = f"{PRIMARY_BRAND} {region}區平均"
        competitor_label = f"{COMPETITOR_BRAND} {region}區指標店"
        primary_dims = primary_group["dimensions"]
        region_used = region
    else:
        primary_group = benchmark["overall"][PRIMARY_BRAND]
        comp_group = benchmark["overall"][COMPETITOR_BRAND]
        primary_label = f"{PRIMARY_BRAND} 全台平均"
        competitor_label = f"{COMPETITOR_BRAND} 指標競品平均"
        primary_dims = primary_group["dimensions"]
        region_used = "全台"

    comp_dims = comp_group["dimensions"]
    return {
        "region": region_used,
        "dimensions": labels,
        "primary_label": primary_label,
        "competitor_label": competitor_label,
        "primary_scores": [primary_dims[col]["satisfaction_score"] for col in SCORE_COLUMNS],
        "competitor_scores": [comp_dims[col]["satisfaction_score"] for col in SCORE_COLUMNS],
        "primary_neg_rates": [primary_dims[col]["neg_rate"] for col in SCORE_COLUMNS],
        "competitor_neg_rates": [comp_dims[col]["neg_rate"] for col in SCORE_COLUMNS],
        "primary_mentions": [int(primary_dims[col]["mentions"]) for col in SCORE_COLUMNS],
        "competitor_mentions": [int(comp_dims[col]["mentions"]) for col in SCORE_COLUMNS],
    }


def get_weekly_improvement_summary(
    branch_name: str,
    snapshot: dict[str, Any] | None = None,
    mode: str = "auto",
) -> str:
    """查詢並生成指定分店之本週改善建議摘要。"""
    data = snapshot or get_dashboard_snapshot()
    branch_info = get_branch_detail(branch_name, snapshot=data)
    return generate_weekly_improvement_summary(
        branch_info=branch_info,
        as_of_date=data["as_of_date"],
        mode=mode,
    )


def trigger_alert_email(
    branch_name: str | None = None,
    include_yellow: bool = False,
    recipients: list[str] | None = None,
    dry_run: bool | None = None,
    snapshot: dict[str, Any] | None = None,
    summary_mode: str = "auto",
) -> EmailSendResult:
    """觸發紅燈（或指定測試分店）自動警報寄信，並隨信附上本週改善建議摘要。"""
    data = snapshot or get_dashboard_snapshot()
    as_of_date = data["as_of_date"]

    if branch_name:
        target_branches = [get_branch_detail(branch_name, snapshot=data)]
    else:
        allowed_statuses = {"red", "yellow"} if include_yellow else {"red"}
        target_branches = [
            b
            for b in data["branches"]
            if b["brand"] == PRIMARY_BRAND and b["status"] in allowed_statuses
        ]

    recommendations = {
        b["branch"]: generate_weekly_improvement_summary(
            branch_info=b,
            as_of_date=as_of_date,
            mode=summary_mode,
        )
        for b in target_branches
    }

    return send_alert_email(
        alert_branches=target_branches,
        as_of_date=as_of_date,
        recipients=recipients,
        recommendations_by_branch=recommendations,
        dry_run=dry_run,
    )


def export_config_dict(config: AlertConfig) -> dict[str, Any]:
    """將 AlertConfig 轉為可序列化字典。"""
    return asdict(config)
