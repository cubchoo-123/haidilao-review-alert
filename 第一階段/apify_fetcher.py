"""後端 A：Apify Google Maps 真實評論自動擷取模組。

透過 Apify REST API 呼叫官方熱門 Actor（compass/crawler-google-places），
依據 store_catalog.py 內海底撈全台 15 間與青花驕 3 間指標店清單自動抓取最新真實評論，
展開並轉換為標準欄位後輸出至 data/raw/apify_real_reviews.csv，
可直接無縫接軌 etl_cleaner.py 執行清洗與後續三階段分析。
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import time
from typing import Any

from dotenv import load_dotenv
import pandas as pd
import requests

from src.config import RAW_DATA_DIR, ensure_directories
from 第一階段.store_catalog import STORE_CATALOG, StoreInfo

APIFY_BASE_URL = "https://api.apify.com/v2"
DEFAULT_ACTOR_ID = "compass~crawler-google-places"
DEFAULT_RAW_OUTPUT = RAW_DATA_DIR / "apify_real_reviews.csv"


def _build_search_query(store: StoreInfo) -> str:
    """組合精準 Google Maps 搜尋關鍵字以鎖定單一目標分店。"""
    if store.brand == "海底撈":
        return f"海底撈火鍋 {store.branch}"
    if store.brand == "青花驕":
        return f"青花驕麻辣鍋 {store.branch}"
    return f"{store.brand} {store.branch}"


def _match_store_from_title(title: str, search_string: str | None = None) -> StoreInfo | None:
    """將 Apify 回傳之店家標題或原搜尋字串對應回 STORE_CATALOG 標準分店。"""
    combined = f"{search_string or ''} {title or ''}"
    for store in STORE_CATALOG:
        if store.branch in combined:
            return store

    # 次佳比對：移除「店」與品牌前綴後比對核心店名關鍵詞
    for store in STORE_CATALOG:
        core_name = store.branch.replace("店", "").replace("台北", "").replace("新北", "")
        if store.brand in combined and core_name and core_name in combined:
            return store
    return None


def _extract_reviews_from_dataset(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """將 Apify 回傳之巢狀店家物件（含 reviews 陣列）或扁平評論物件展開為標準列。"""
    rows: list[dict[str, Any]] = []
    for item in items:
        # 情況 1：compass/crawler-google-places 回傳每間店物件內嵌 reviews 陣列
        nested_reviews = item.get("reviews")
        if isinstance(nested_reviews, list):
            title = str(item.get("title") or "")
            search_str = str(item.get("searchString") or "")
            matched = _match_store_from_title(title, search_str)
            brand = matched.brand if matched else ""
            branch = matched.branch if matched else title

            for rev in nested_reviews:
                rows.append(
                    {
                        "review_id": rev.get("reviewId") or rev.get("id") or "",
                        "brand": brand,
                        "branch": branch,
                        "title": title,
                        "date": rev.get("publishedAtDate") or rev.get("publishAt") or "",
                        "rating": rev.get("stars") or rev.get("rating") or "",
                        "text": rev.get("text") or rev.get("textTranslated") or "",
                    }
                )
            continue

        # 情況 2：compass/google-maps-reviews-scraper 回傳扁平評論列
        title = str(item.get("title") or item.get("name") or "")
        matched = _match_store_from_title(title)
        rows.append(
            {
                "review_id": item.get("reviewId") or item.get("id") or "",
                "brand": matched.brand if matched else "",
                "branch": matched.branch if matched else title,
                "title": title,
                "date": item.get("publishedAtDate") or item.get("publishAt") or "",
                "rating": item.get("stars") or item.get("rating") or "",
                "text": item.get("text") or item.get("textTranslated") or "",
            }
        )
    return rows


def fetch_real_reviews_via_apify(
    max_reviews_per_store: int = 120,
    output_path: Path = DEFAULT_RAW_OUTPUT,
    actor_id: str = DEFAULT_ACTOR_ID,
    poll_interval_sec: int = 10,
    timeout_sec: int = 900,
) -> Path:
    """呼叫 Apify Actor 抓取全台 18 間門市真實 Google Maps 評論並存成 CSV。"""
    load_dotenv()
    token = os.getenv("APIFY_API_TOKEN", "").strip()
    if not token or token == "your_apify_api_token_here":
        raise EnvironmentError(
            "尚未於 .env 設定有效的 APIFY_API_TOKEN。"
            "請至 Apify Console -> Settings -> API & Integrations 複製 Personal API token。"
        )

    ensure_directories()
    search_queries = [_build_search_query(store) for store in STORE_CATALOG]

    actor_input: dict[str, Any] = {
        "searchStringsArray": search_queries,
        "locationQuery": "Taiwan",
        "maxCrawledPlacesPerSearch": 1,
        "maxReviews": int(max_reviews_per_store),
        "reviewsSort": "newest",
        "language": "zh-TW",
        "scrapeReviewsPersonalData": False,
        "scrapeImageAuthors": False,
        "maxImages": 0,
    }

    print(
        f"正在啟動 Apify Actor ({actor_id})，目標 {len(search_queries)} 間門市，"
        f"每店最多 {max_reviews_per_store} 則最新評論..."
    )
    start_resp = requests.post(
        f"{APIFY_BASE_URL}/acts/{actor_id}/runs",
        params={"token": token},
        json=actor_input,
        timeout=30,
    )
    start_resp.raise_for_status()
    run_data = start_resp.json()["data"]
    run_id = run_data["id"]
    dataset_id = run_data["defaultDatasetId"]
    print(f"已建立 Apify 任務 Run ID: {run_id}，等待爬蟲完成中...")

    deadline = time.time() + timeout_sec
    status = str(run_data.get("status", "RUNNING"))
    while status in ("READY", "RUNNING"):
        if time.time() > deadline:
            raise TimeoutError(f"Apify 任務 {run_id} 超過等待上限 {timeout_sec} 秒。")
        time.sleep(poll_interval_sec)
        poll_resp = requests.get(
            f"{APIFY_BASE_URL}/actor-runs/{run_id}",
            params={"token": token},
            timeout=30,
        )
        poll_resp.raise_for_status()
        status = str(poll_resp.json()["data"]["status"])
        print(f"  - 目前任務狀態：{status}")

    if status != "SUCCEEDED":
        raise RuntimeError(f"Apify 任務未成功結束（狀態：{status}，Run ID：{run_id}）。")

    print(f"任務完成，正在下載 Dataset ({dataset_id}) 資料...")
    items_resp = requests.get(
        f"{APIFY_BASE_URL}/datasets/{dataset_id}/items",
        params={"token": token, "clean": "true"},
        timeout=120,
    )
    items_resp.raise_for_status()
    items = items_resp.json()

    # 備份原始 Dataset JSON，避免未來調整解析規則時須重複呼叫 Apify
    raw_json_path = Path(output_path).with_suffix(".json")
    raw_json_path.parent.mkdir(parents=True, exist_ok=True)
    raw_json_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    rows = _extract_reviews_from_dataset(items)
    if not rows:
        raise RuntimeError("Apify 回傳資料集中未包含任何評論資料，請確認 Actor 設定與額度。")

    out_df = pd.DataFrame(rows)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_csv(output_path, index=False, encoding="utf-8-sig")
    print(f"已成功下載 {len(out_df)} 筆原始真實評論（涵蓋 {out_df['branch'].nunique()} 店）-> {output_path}")
    return output_path


def main() -> None:
    """命令列執行入口。"""
    parser = argparse.ArgumentParser(description="透過 Apify 抓取海底撈與青花驕真實 Google Maps 評論")
    parser.add_argument(
        "--max-reviews",
        type=int,
        default=120,
        help="每間門市最多抓取之最新評論數（預設 120 則，總量約 2,160 則）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_RAW_OUTPUT,
        help=f"原始評論 CSV 輸出路徑（預設 {DEFAULT_RAW_OUTPUT}）",
    )
    args = parser.parse_args()
    fetch_real_reviews_via_apify(
        max_reviews_per_store=args.max_reviews,
        output_path=args.output,
    )


if __name__ == "__main__":
    main()
