"""後端 A：Google Maps 評論資料清洗與標準化模組。

負責讀取外部爬蟲匯出檔（支援 Apify / Outscraper 的 CSV、Excel 與 JSON 格式）
或第一階段模擬原始評論檔，執行欄位映射、空值與短評（<5 字）過濾、
日期標準化（YYYY-MM-DD）、非法星等排除與去重，輸出標準化 reviews_clean.csv。

模組邊界（對應 SPEC.md 4.2）：僅負責資料擷取與清洗，不涉及任何 AI 呼叫或統計運算。
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re

import pandas as pd

from src.config import (
    COMPETITOR_BRAND,
    MIN_REVIEW_TEXT_LENGTH,
    MOCK_RAW_REVIEWS_PATH,
    PRIMARY_BRAND,
    REVIEWS_CLEAN_COLUMNS,
    REVIEWS_CLEAN_PATH,
    STORES_META_PATH,
    VALID_RATING_MAX,
    VALID_RATING_MIN,
    ensure_directories,
)
from 第一階段.store_catalog import get_branch_code_map
from 第一階段.validators import validate_reviews_clean

# 支援 Apify、Outscraper 與自訂匯出檔常見欄位別名對照表
COLUMN_ALIASES: dict[str, list[str]] = {
    "review_id": ["review_id", "reviewId", "id", "review_hash"],
    "brand": ["brand", "品牌"],
    "branch": ["branch", "分店", "store_name", "branch_name"],
    "place_title": ["title", "name", "place_name", "store_title"],
    "date": [
        "date",
        "publishedAtDate",
        "publishAt",
        "review_datetime_utc",
        "review_date",
        "created_at",
        "日期",
    ],
    "rating": ["rating", "stars", "review_rating", "score", "星等"],
    "text": ["text", "review_text", "textTranslated", "comment", "content", "評論內容"],
}


@dataclass(frozen=True)
class CleaningReport:
    """資料清洗前後筆數統計摘要。"""

    raw_count: int
    dropped_missing_text: int
    dropped_short_text: int
    dropped_invalid_date: int
    dropped_invalid_rating: int
    dropped_duplicates: int
    clean_count: int


def load_raw_reviews(input_path: Path) -> pd.DataFrame:
    """依據副檔名載入原始評論檔案（支援 .csv、.xlsx、.json）。"""
    path = Path(input_path)
    if not path.exists():
        raise FileNotFoundError(f"找不到原始評論檔案：{path}")

    suffix = path.suffix.lower()
    if suffix == ".csv":
        last_error: Exception | None = None
        for encoding in ("utf-8-sig", "utf-8", "cp950"):
            try:
                return pd.read_csv(path, encoding=encoding, dtype=str)
            except UnicodeDecodeError as exc:
                last_error = exc
        raise UnicodeDecodeError(
            "utf-8",
            b"",
            0,
            1,
            f"無法以常見編碼讀取 CSV 檔案 {path}：{last_error}",
        )
    if suffix in (".xlsx", ".xls"):
        return pd.read_excel(path, dtype=str)
    if suffix == ".json":
        return pd.read_json(path, dtype=str)

    raise ValueError(f"不支援的原始評論檔案格式：{suffix}（請提供 .csv / .xlsx / .json）")


def _infer_brand_and_branch(place_title: str) -> tuple[str, str]:
    """當原始檔僅含合併店名（如『海底撈火鍋 台南南紡店』）時自動拆解品牌與分店。"""
    cleaned = str(place_title).strip()
    if PRIMARY_BRAND in cleaned:
        branch = re.sub(r"海底撈(火鍋)?[\s\-－—]*", "", cleaned).strip()
        return PRIMARY_BRAND, (branch or cleaned)
    if COMPETITOR_BRAND in cleaned:
        branch = re.sub(r"青花驕(麻辣鍋)?[\s\-－—]*", "", cleaned).strip()
        return COMPETITOR_BRAND, (branch or cleaned)
    return "未知品牌", cleaned


def standardize_columns(raw_df: pd.DataFrame) -> pd.DataFrame:
    """將外部爬蟲欄位名稱統一對應至系統標準欄位。"""
    df = raw_df.copy()
    rename_map: dict[str, str] = {}

    for target_col, aliases in COLUMN_ALIASES.items():
        if target_col in df.columns:
            continue
        for alias in aliases:
            if alias in df.columns:
                rename_map[alias] = target_col
                break

    df = df.rename(columns=rename_map)

    # 若原始資料無獨立 brand / branch 欄位，嘗試從合併的 place_title 拆解
    if ("brand" not in df.columns or "branch" not in df.columns) and "place_title" in df.columns:
        parsed = df["place_title"].apply(_infer_brand_and_branch)
        if "brand" not in df.columns:
            df["brand"] = parsed.apply(lambda item: item[0])
        if "branch" not in df.columns:
            df["branch"] = parsed.apply(lambda item: item[1])

    required_minimum = {"brand", "branch", "date", "rating", "text"}
    missing = required_minimum - set(df.columns)
    if missing:
        raise ValueError(f"原始評論檔缺少可對應之必要欄位：{sorted(missing)}")

    if "review_id" not in df.columns:
        df["review_id"] = ""

    return df[REVIEWS_CLEAN_COLUMNS].copy()


def _normalize_text(series: pd.Series) -> pd.Series:
    """清理 HTML <br> 換行標籤、前後空白與多餘換行符號，保留空值供後續過濾。"""
    cleaned = series.astype("string").str.replace(r"<br\s*/?>", " ", regex=True, case=False)
    cleaned = cleaned.str.replace(r"[\r\n\t]+", " ", regex=True)
    cleaned = cleaned.str.replace(r"\s{2,}", " ", regex=True).str.strip()
    return cleaned


def _normalize_dates(series: pd.Series) -> pd.Series:
    """將多種常見日期字串（含 ISO 毫秒時間戳、YYYY/MM/DD、YYYY.MM.DD）標準化為 YYYY-MM-DD。"""
    normalized = (
        series.astype("string")
        .str.strip()
        .str.replace("/", "-", regex=False)
        # 僅替換開頭 YYYY.MM.DD 的點號，保留 ISO 時間戳的小數點毫秒（如 .197Z）
        .str.replace(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})", r"\1-\2-\3", regex=True)
    )
    parsed = pd.to_datetime(normalized, format="mixed", utc=True, errors="coerce")
    return parsed.dt.strftime("%Y-%m-%d")


def _fill_missing_review_ids(df: pd.DataFrame) -> pd.Series:
    """為缺少 review_id 的評論自動補發具分店前綴之唯一識別碼。"""
    code_map = get_branch_code_map()
    existing_ids = set(
        df["review_id"]
        .dropna()
        .astype(str)
        .str.strip()
        .loc[lambda s: s != ""]
    )
    counters: dict[str, int] = {}
    new_ids: list[str] = []

    for row in df.itertuples(index=False):
        current_id = "" if pd.isna(row.review_id) else str(row.review_id).strip()
        if current_id:
            new_ids.append(current_id)
            continue

        prefix = code_map.get((str(row.brand), str(row.branch)), "REV_GEN")
        seq = counters.get(prefix, 0) + 1
        candidate = f"{prefix}_{seq:04d}"
        while candidate in existing_ids:
            seq += 1
            candidate = f"{prefix}_{seq:04d}"
        counters[prefix] = seq
        existing_ids.add(candidate)
        new_ids.append(candidate)

    return pd.Series(new_ids, index=df.index, dtype="string")


def clean_reviews_dataframe(
    raw_df: pd.DataFrame,
    stores_meta_df: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, CleaningReport]:
    """執行完整評論清洗流程，回傳標準化 DataFrame 與清洗報告。"""
    raw_count = len(raw_df)
    df = standardize_columns(raw_df)

    # 1. 清理品牌與分店字串空白
    df["brand"] = df["brand"].astype("string").str.strip()
    df["branch"] = df["branch"].astype("string").str.strip()

    # 若提供 stores_meta_df，過濾不屬於目標名單的門市（可選防呆）
    if stores_meta_df is not None and not stores_meta_df.empty:
        valid_pairs = set(
            zip(
                stores_meta_df["brand"].astype(str).str.strip(),
                stores_meta_df["branch"].astype(str).str.strip(),
            )
        )
        known_mask = [
            (str(b), str(br)) in valid_pairs
            for b, br in zip(df["brand"], df["branch"])
        ]
        # 僅在至少有一筆符合時套用白名單，避免外部新分店測試時被全部清空
        if any(known_mask):
            df = df.loc[known_mask].copy()

    # 2. 過濾空留言與 <5 字短評
    df["text"] = _normalize_text(df["text"])
    missing_text_mask = df["text"].isna() | (df["text"] == "")
    dropped_missing_text = int(missing_text_mask.sum())
    df = df.loc[~missing_text_mask].copy()

    short_text_mask = df["text"].str.len() < MIN_REVIEW_TEXT_LENGTH
    dropped_short_text = int(short_text_mask.sum())
    df = df.loc[~short_text_mask].copy()

    # 3. 日期標準化與濾除無效日期
    df["date"] = _normalize_dates(df["date"])
    invalid_date_mask = df["date"].isna()
    dropped_invalid_date = int(invalid_date_mask.sum())
    df = df.loc[~invalid_date_mask].copy()

    # 4. 星等轉整數並濾除超出 1~5 範圍之異常值
    numeric_rating = pd.to_numeric(df["rating"], errors="coerce")
    valid_rating_mask = (
        numeric_rating.notna()
        & (numeric_rating >= VALID_RATING_MIN)
        & (numeric_rating <= VALID_RATING_MAX)
        & (numeric_rating % 1 == 0)
    )
    dropped_invalid_rating = int((~valid_rating_mask).sum())
    df = df.loc[valid_rating_mask].copy()
    df["rating"] = numeric_rating.loc[valid_rating_mask].astype(int)

    # 5. 記錄原始是否具備 review_id，補齊缺失 ID 並去除重複評論
    had_original_id = (
        df["review_id"].notna() & df["review_id"].astype("string").str.strip().ne("")
    )
    df["review_id"] = _fill_missing_review_ids(df)
    before_dedup = len(df)
    # 依 review_id 去重；僅對原本缺少 review_id 的列額外依內容去重，避免誤刪不同顧客的同日相似評語
    df = df.drop_duplicates(subset=["review_id"], keep="first")
    if not had_original_id.all():
        df_with_id = df.loc[had_original_id.loc[df.index]]
        df_without_id = df.loc[~had_original_id.loc[df.index]].drop_duplicates(
            subset=["brand", "branch", "date", "text"], keep="first"
        )
        df = pd.concat([df_with_id, df_without_id], ignore_index=True)
    dropped_duplicates = before_dedup - len(df)

    # 6. 排序並重設索引，執行嚴格規格驗證
    df = (
        df[REVIEWS_CLEAN_COLUMNS]
        .sort_values(by=["date", "review_id"], ascending=[True, True])
        .reset_index(drop=True)
    )
    validate_reviews_clean(df)

    report = CleaningReport(
        raw_count=raw_count,
        dropped_missing_text=dropped_missing_text,
        dropped_short_text=dropped_short_text,
        dropped_invalid_date=dropped_invalid_date,
        dropped_invalid_rating=dropped_invalid_rating,
        dropped_duplicates=dropped_duplicates,
        clean_count=len(df),
    )
    return df, report


def run_etl_pipeline(
    input_path: Path = MOCK_RAW_REVIEWS_PATH,
    output_path: Path = REVIEWS_CLEAN_PATH,
    stores_meta_path: Path | None = STORES_META_PATH,
) -> CleaningReport:
    """執行端對端 ETL 清洗管線並輸出標準化 reviews_clean.csv。"""
    ensure_directories()
    raw_df = load_raw_reviews(input_path)

    stores_meta_df: pd.DataFrame | None = None
    if stores_meta_path is not None and Path(stores_meta_path).exists():
        stores_meta_df = pd.read_csv(stores_meta_path, encoding="utf-8-sig")

    clean_df, report = clean_reviews_dataframe(raw_df, stores_meta_df=stores_meta_df)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    clean_df.to_csv(output_path, index=False, encoding="utf-8-sig")
    return report


def main() -> None:
    """命令列執行入口。"""
    parser = argparse.ArgumentParser(description="後端 A：清洗 Google Maps 評論並輸出標準化 CSV")
    parser.add_argument(
        "--input",
        type=Path,
        default=MOCK_RAW_REVIEWS_PATH,
        help="原始評論檔路徑（預設使用第一階段模擬原始檔）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REVIEWS_CLEAN_PATH,
        help="清洗後輸出檔案路徑（預設 data/processed/reviews_clean.csv）",
    )
    parser.add_argument(
        "--meta",
        type=Path,
        default=STORES_META_PATH,
        help="分店基本資料路徑（預設 data/processed/stores_meta.csv）",
    )
    args = parser.parse_args()

    report = run_etl_pipeline(
        input_path=args.input,
        output_path=args.output,
        stores_meta_path=args.meta,
    )
    print("ETL 評論清洗完成：")
    print(f"  - 原始筆數：{report.raw_count}")
    print(f"  - 濾除空留言：{report.dropped_missing_text}")
    print(f"  - 濾除少於 {MIN_REVIEW_TEXT_LENGTH} 字短評：{report.dropped_short_text}")
    print(f"  - 濾除無效日期：{report.dropped_invalid_date}")
    print(f"  - 濾除異常星等：{report.dropped_invalid_rating}")
    print(f"  - 濾除重複評論：{report.dropped_duplicates}")
    print(f"  - 最終有效筆數：{report.clean_count} -> {args.output}")


if __name__ == "__main__":
    main()
