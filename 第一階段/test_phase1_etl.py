"""第一階段自動化驗收測試（對應 Milestone 1 與後端 A）。

驗證內容：
1. 模擬資料產生器可正確產出 stores_meta.csv、30 筆精簡分析檔與完整模擬檔。
2. ETL 清洗模組可正確過濾空值、短評、無效日期、非法星等與重複 ID，輸出無亂碼標準化 CSV。
3. 支援外部 Apify / Outscraper 欄位格式轉換與自動補發 review_id。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.config import (
    COMPETITOR_BRAND,
    MIN_REVIEW_TEXT_LENGTH,
    MOCK_ANALYZED_FULL_PATH,
    MOCK_RAW_REVIEWS_PATH,
    MOCK_SAMPLE30_PATH,
    PRIMARY_BRAND,
    REVIEWS_CLEAN_PATH,
    STORES_META_PATH,
)
from 第一階段.etl_cleaner import clean_reviews_dataframe, run_etl_pipeline
from 第一階段.mock_generator import generate_mock_datasets
from 第一階段.validators import (
    validate_reviews_analyzed,
    validate_reviews_clean,
    validate_stores_meta,
)


def test_generate_mock_datasets_and_schemas() -> None:
    """驗證模擬資料產生結果完整且完全符合 SPEC.md 資料規格。"""
    outputs = generate_mock_datasets(seed=42)
    for path in outputs.values():
        assert Path(path).exists(), f"預期輸出檔案不存在：{path}"

    # 1. 驗證 stores_meta.csv（海底撈 15 間 ＋ 青花驕北中南各 1 間）
    stores_df = pd.read_csv(STORES_META_PATH, encoding="utf-8-sig")
    validate_stores_meta(stores_df)
    assert len(stores_df) == 18
    assert (stores_df["brand"] == PRIMARY_BRAND).sum() == 15
    comp_df = stores_df[stores_df["brand"] == COMPETITOR_BRAND]
    assert len(comp_df) == 3
    assert set(comp_df["region"]) == {"北", "中", "南"}

    # 2. 驗證 30 筆精簡分析檔
    sample30_df = pd.read_csv(MOCK_SAMPLE30_PATH, encoding="utf-8-sig")
    validate_reviews_analyzed(sample30_df)
    assert len(sample30_df) == 30
    assert sample30_df["is_incentivized"].any()
    assert sample30_df["is_hidden_neg"].any()
    assert set(sample30_df["brand"]) == {PRIMARY_BRAND, COMPETITOR_BRAND}

    # 3. 驗證完整模擬分析檔（含台南南紡店近期負評飆升情境）
    full_df = pd.read_csv(MOCK_ANALYZED_FULL_PATH, encoding="utf-8-sig")
    validate_reviews_analyzed(full_df)
    assert len(full_df) >= 1000
    nanfang_recent = full_df[
        (full_df["branch"] == "台南南紡店") & (full_df["date"] >= "2026-11-14")
    ]
    assert len(nanfang_recent) >= 15
    assert (nanfang_recent["wait_score"] == -1).sum() >= 5


def test_etl_pipeline_cleans_dirty_mock_data() -> None:
    """驗證 ETL 管線能徹底清除所有刻意注入的髒資料並產出標準化 reviews_clean.csv。"""
    generate_mock_datasets(seed=42)
    report = run_etl_pipeline(
        input_path=MOCK_RAW_REVIEWS_PATH,
        output_path=REVIEWS_CLEAN_PATH,
        stores_meta_path=STORES_META_PATH,
    )

    assert report.dropped_missing_text == 3
    assert report.dropped_short_text == 3
    assert report.dropped_invalid_date == 2
    assert report.dropped_invalid_rating == 2
    assert report.dropped_duplicates == 3

    clean_df = pd.read_csv(REVIEWS_CLEAN_PATH, encoding="utf-8-sig")
    full_analyzed_df = pd.read_csv(MOCK_ANALYZED_FULL_PATH, encoding="utf-8-sig")
    validate_reviews_clean(clean_df)
    assert len(clean_df) == len(full_analyzed_df)
    assert (clean_df["text"].str.strip().str.len() >= MIN_REVIEW_TEXT_LENGTH).all()


def test_etl_supports_apify_and_outscraper_aliases() -> None:
    """驗證清洗器可相容 Apify / Outscraper 欄位命名與合併店名拆解。"""
    apify_like_df = pd.DataFrame(
        [
            {
                "reviewId": "",
                "title": "海底撈火鍋 台南南紡店",
                "publishedAtDate": "2026-11-28T10:15:00Z",
                "stars": "4",
                "text": "湯頭濃郁好喝，但假日現場候位等了一小時以上。",
            },
            {
                "reviewId": "",
                "title": "青花驕麻辣鍋 台北中山北店",
                "publishedAtDate": "2026/11/29",
                "stars": "5",
                "text": "青花椒麻辣湯頭很香，鴨血豆腐非常入味推推！",
            },
            {
                "reviewId": "",
                "title": "青花驕麻辣鍋 台北中山北店",
                "publishedAtDate": "2026.11.29",
                "stars": "5",
                "text": "青花椒麻辣湯頭很香，鴨血豆腐非常入味推推！",
            },
        ]
    )

    clean_df, report = clean_reviews_dataframe(apify_like_df)
    validate_reviews_clean(clean_df)
    assert len(clean_df) == 2
    assert report.dropped_duplicates == 1
    assert set(clean_df["brand"]) == {PRIMARY_BRAND, COMPETITOR_BRAND}
    assert set(clean_df["date"]) == {"2026-11-28", "2026-11-29"}
    assert clean_df["review_id"].str.startswith(("HDL_TN2_", "QHJ_TP1_")).all()
