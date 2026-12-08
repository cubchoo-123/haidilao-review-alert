"""資料規格驗證模組（後端 A / 共用驗證器）。

依據 SPEC.md 第 2 節定義之欄位與值域規則，驗證 stores_meta.csv、
reviews_clean.csv 與 reviews_analyzed.csv 是否符合模組交接標準。
"""

from __future__ import annotations

import re

import pandas as pd

from src.config import (
    MIN_REVIEW_TEXT_LENGTH,
    REVIEWS_ANALYZED_COLUMNS,
    REVIEWS_CLEAN_COLUMNS,
    SCORE_COLUMNS,
    STORES_META_COLUMNS,
    VALID_BRANDS,
    VALID_RATING_MAX,
    VALID_RATING_MIN,
    VALID_REGIONS,
    VALID_SCORE_VALUES,
)

# 標準 YYYY-MM-DD 日期正則表示式
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _assert_required_columns(df: pd.DataFrame, expected: list[str], table_name: str) -> None:
    """檢查 DataFrame 是否包含所有必要欄位。"""
    missing = [col for col in expected if col not in df.columns]
    if missing:
        raise ValueError(f"{table_name} 缺少必要欄位：{missing}")


def validate_stores_meta(df: pd.DataFrame) -> None:
    """驗證 stores_meta.csv 欄位、品牌、區域與台灣經緯度範圍。"""
    _assert_required_columns(df, STORES_META_COLUMNS, "stores_meta")
    if df.empty:
        raise ValueError("stores_meta 不得為空表。")

    if df[STORES_META_COLUMNS].isna().any().any():
        raise ValueError("stores_meta 包含空值（NaN）。")

    invalid_brands = set(df["brand"].unique()) - set(VALID_BRANDS)
    if invalid_brands:
        raise ValueError(f"stores_meta 出現未定義品牌：{invalid_brands}")

    invalid_regions = set(df["region"].unique()) - set(VALID_REGIONS)
    if invalid_regions:
        raise ValueError(f"stores_meta 出現未定義區域：{invalid_regions}")

    if df.duplicated(subset=["brand", "branch"]).any():
        raise ValueError("stores_meta 出現重複的 (brand, branch) 組合。")

    # 驗證經緯度位於台灣合理範圍（北緯 21.5~26.5、東經 119.0~122.5）
    if not df["lat"].between(21.5, 26.5).all():
        raise ValueError("stores_meta 緯度超出台灣合理範圍（21.5～26.5）。")
    if not df["lon"].between(119.0, 122.5).all():
        raise ValueError("stores_meta 經度超出台灣合理範圍（119.0～122.5）。")


def validate_reviews_clean(df: pd.DataFrame) -> None:
    """驗證 reviews_clean.csv 欄位、無空值短評、標準日期與合法星等。"""
    _assert_required_columns(df, REVIEWS_CLEAN_COLUMNS, "reviews_clean")
    if df.empty:
        raise ValueError("reviews_clean 不得為空表。")

    if df[REVIEWS_CLEAN_COLUMNS].isna().any().any():
        raise ValueError("reviews_clean 包含空值（NaN）。")

    if df["review_id"].astype(str).str.strip().eq("").any():
        raise ValueError("reviews_clean 包含空白的 review_id。")

    if df["review_id"].duplicated().any():
        raise ValueError("reviews_clean 出現重複的 review_id。")

    # 檢查評論文字長度 >= 5 字
    stripped_lens = df["text"].astype(str).str.strip().str.len()
    if (stripped_lens < MIN_REVIEW_TEXT_LENGTH).any():
        raise ValueError(f"reviews_clean 包含少於 {MIN_REVIEW_TEXT_LENGTH} 字的無效評論。")

    # 檢查日期皆符合 YYYY-MM-DD 且為合法日曆日期
    date_strs = df["date"].astype(str)
    if not date_strs.str.match(DATE_PATTERN).all():
        raise ValueError("reviews_clean 存在不符合 YYYY-MM-DD 格式的日期。")
    parsed_dates = pd.to_datetime(date_strs, format="%Y-%m-%d", errors="coerce")
    if parsed_dates.isna().any():
        raise ValueError("reviews_clean 存在無法解析的無效日曆日期。")

    # 檢查星等皆為 1~5 整數
    ratings = pd.to_numeric(df["rating"], errors="coerce")
    if ratings.isna().any():
        raise ValueError("reviews_clean 存在非數值星等。")
    if not ((ratings >= VALID_RATING_MIN) & (ratings <= VALID_RATING_MAX)).all():
        raise ValueError("reviews_clean 星等超出 1～5 合理範圍。")
    if not (ratings % 1 == 0).all():
        raise ValueError("reviews_clean 星等必須為整數。")


def validate_reviews_analyzed(df: pd.DataFrame) -> None:
    """驗證 reviews_analyzed.csv 欄位規格、布林標記與五大維度分數值域。"""
    _assert_required_columns(df, REVIEWS_ANALYZED_COLUMNS, "reviews_analyzed")
    validate_reviews_clean(df[REVIEWS_CLEAN_COLUMNS])

    for bool_col in ("is_incentivized", "is_hidden_neg"):
        if df[bool_col].isna().any():
            raise ValueError(f"reviews_analyzed 的 {bool_col} 不得包含空值。")
        unique_vals = set(df[bool_col].unique())
        if not unique_vals.issubset({True, False}):
            raise ValueError(f"reviews_analyzed 的 {bool_col} 僅允許布林值：{unique_vals}")

    for score_col in SCORE_COLUMNS:
        non_null = df[score_col].dropna()
        if non_null.empty:
            continue
        numeric_vals = pd.to_numeric(non_null, errors="coerce")
        if numeric_vals.isna().any():
            raise ValueError(f"reviews_analyzed 的 {score_col} 包含非數值內容。")
        invalid_scores = set(numeric_vals.astype(int).unique()) - VALID_SCORE_VALUES
        if invalid_scores:
            raise ValueError(f"reviews_analyzed 的 {score_col} 出現非法分數：{invalid_scores}")
