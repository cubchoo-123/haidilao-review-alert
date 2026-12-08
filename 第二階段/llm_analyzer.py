"""後端 B：Gemini AI 語意分析與去灌水引擎核心模組。

讀取第一階段產出之 reviews_clean.csv，透過 Gemini Flash + Structured Outputs
批次標註去灌水好評、4 顆星隱性負評、五大服務維度分數與核心痛點摘要，
內建斷點續傳（Checkpoint）與指數退避重試，輸出標準化 reviews_analyzed.csv。

模組邊界（對應 SPEC.md 4.2）：僅負責 AI 語意推論與標註輸出，不進行統計預警計算。
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import os
from pathlib import Path
import threading
import time
from typing import Any, Protocol

from dotenv import load_dotenv
import numpy as np
import pandas as pd
from pydantic import ValidationError
from tqdm import tqdm

from src.config import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_LLM_BATCH_SIZE,
    LLM_CHECKPOINT_PATH,
    REVIEWS_ANALYZED_COLUMNS,
    REVIEWS_ANALYZED_PATH,
    REVIEWS_CLEAN_PATH,
    SCORE_COLUMNS,
    ensure_directories,
)
from 第一階段.validators import validate_reviews_analyzed, validate_reviews_clean
from 第二階段.checkpoint import CheckpointStore
from 第二階段.prompts import SYSTEM_INSTRUCTION, build_batch_user_prompt
from 第二階段.schemas import (
    BatchReviewAnalysisResult,
    ReviewAnalysisItem,
    apply_business_invariants,
)

# 本機模擬引擎關鍵詞字典（供無 API Key 時跑通完整批次管線與驗收測試）
_INCENTIVIZED_KEYWORDS: tuple[str, ...] = (
    "小禮物",
    "小零食",
    "小餅乾",
    "玩具",
    "氣球",
    "嘉獎",
    "點名",
    "表揚",
    "打卡五星",
    "五星評論送",
    "免費美甲",
    "水果盤",
)

_DIMENSION_RULES: dict[str, dict[str, tuple[str, ...]]] = {
    "food_score": {
        "neg": ("退冰", "太稀", "比以前稀", "喝起來死鹹", "過鹹", "粉感", "不新鮮", "新鮮度明顯下降"),
        "pos": ("湯頭", "鍋底", "蝦滑", "肉盤", "毛肚", "滑牛", "肉質", "鴨血", "酸菜白肉", "食材新鮮", "好吃", "美味", "香氣", "不會死鹹"),
    },
    "service_score": {
        "neg": ("人手明顯不足", "服務鈴", "態度偏冷淡", "忙不過來", "不耐煩", "不好意思都沒說", "服務品質退步", "沒人理", "沒人說明"),
        "pos": ("親切", "貼心", "補湯", "有禮貌", "服務人員", "店員", "服務生", "服務也", "主動調整", "服務到位"),
    },
    "env_score": {
        "neg": ("油滑", "沒擦", "冷氣不太冷", "抽風偏弱", "油煙味", "黏黏的", "積水", "小飛蟲", "衛生觀感很差"),
        "pos": ("乾淨", "寬敞", "整潔", "裝潢", "質感", "安靜", "舒適"),
    },
    "price_score": {
        "neg": ("調漲", "荷包很痛", "縮水", "CP 值沒有", "CP 值太低", "吃不飽"),
        "neutral": ("偏高但品質", "偏中高但環境"),
        "pos": ("划算", "超值", "CP 值高"),
    },
    "wait_score": {
        "neg": ("候位等了", "等了快", "等了近", "等了將近", "等了三十", "叫號", "漏單", "拖很久", "空等", "催了三次", "動線完全擠", "等候"),
        "pos": ("不用等", "上菜速度很快", "入場非常順暢", "準時入座", "用餐節奏很舒服"),
    },
}

_PAIN_POINT_DEFAULTS: dict[str, str] = {
    "wait_score": "尖峰候位時間過長或出餐延遲",
    "service_score": "外場人手不足導致服務回應遲緩",
    "env_score": "現場環境清潔與排煙維護不佳",
    "price_score": "單點價格偏高與份量性價比落差",
    "food_score": "餐點品質與食材新鮮度不穩定",
}


class AnalysisBackend(Protocol):
    """批次語意推論後端抽象介面（支援切換真實 Gemini API 或本機模擬引擎）。"""

    def analyze_batch(self, batch_records: list[dict[str, Any]]) -> BatchReviewAnalysisResult:
        """分析單一批次評論並回傳結構化結果。"""
        ...


@dataclass(frozen=True)
class AnalysisRunReport:
    """語意分析執行結果摘要報告。"""

    total_input: int
    loaded_from_checkpoint: int
    newly_processed: int
    json_parse_errors: int
    output_path: Path
    mode_used: str


class GeminiBatchBackend:
    """串接官方 google-genai SDK 執行 Gemini Flash Structured Outputs 推論。"""

    def __init__(
        self,
        api_key: str,
        model_name: str = DEFAULT_GEMINI_MODEL,
        fallback_model_name: str = "gemini-3.5-flash-lite",
        max_retries: int = 8,
        base_retry_delay: float = 2.0,
        client: Any | None = None,
    ) -> None:
        if client is None:
            from google import genai

            self._client = genai.Client(api_key=api_key)
        else:
            self._client = client

        self.model_name = model_name
        # 若主模型與備援模型相同，自動互補配對 gemini-2.5-flash 以分散 503 尖峰負載
        if fallback_model_name == model_name:
            self.fallback_model_name = (
                "gemini-2.5-flash" if model_name != "gemini-2.5-flash" else "gemini-3.5-flash-lite"
            )
        else:
            self.fallback_model_name = fallback_model_name
        self.max_retries = max_retries
        self.base_retry_delay = base_retry_delay

    def analyze_batch(self, batch_records: list[dict[str, Any]]) -> BatchReviewAnalysisResult:
        """呼叫 Gemini API 並強制驗證 JSON Schema 與 review_id 完整覆蓋。"""
        from google.genai import types

        user_prompt = build_batch_user_prompt(batch_records)
        expected_ids = {str(rec["review_id"]) for rec in batch_records}
        last_error: Exception | None = None
        current_model = self.model_name

        for attempt in range(1, self.max_retries + 1):
            try:
                config_kwargs: dict[str, Any] = {
                    "system_instruction": SYSTEM_INSTRUCTION,
                    "response_mime_type": "application/json",
                    "response_schema": BatchReviewAnalysisResult,
                    "temperature": 0.1,
                }
                # 結構化分類關閉思考 token 以大幅加速並降低超時風險
                if "2.5" in current_model:
                    config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)

                response = self._client.models.generate_content(
                    model=current_model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(**config_kwargs),
                )

                parsed = self._parse_response(response)
                returned_ids = {item.review_id for item in parsed.results}
                missing_ids = expected_ids - returned_ids
                if missing_ids:
                    raise ValueError(f"Gemini 回傳遺漏 review_id：{sorted(missing_ids)}")

                return parsed
            except (ValidationError, ValueError, RuntimeError, Exception) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    err_str = str(exc)
                    # 遇 503 高負載自動在主／備援模型間輪替並適度退避
                    if "503" in err_str or "UNAVAILABLE" in err_str:
                        current_model = (
                            self.fallback_model_name
                            if current_model == self.model_name
                            else self.model_name
                        )
                        sleep_seconds = min(30.0, 4.0 * attempt)
                    elif "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                        sleep_seconds = max(12.0 * attempt, self.base_retry_delay)
                    else:
                        sleep_seconds = self.base_retry_delay * (2 ** (attempt - 1))
                    time.sleep(sleep_seconds)

        raise RuntimeError(
            f"批次推論連續重試 {self.max_retries} 次仍失敗：{last_error}"
        ) from last_error

    @staticmethod
    def _parse_response(response: Any) -> BatchReviewAnalysisResult:
        """優先讀取 SDK parsed 結果，否則嚴格解析 response.text 為 Pydantic 模型。"""
        parsed_attr = getattr(response, "parsed", None)
        if isinstance(parsed_attr, BatchReviewAnalysisResult):
            return parsed_attr

        raw_text = getattr(response, "text", None)
        if not raw_text:
            raise ValueError("Gemini API 回傳內容為空。")

        return BatchReviewAnalysisResult.model_validate_json(raw_text)


class RuleBasedMockBackend:
    """無 API Key 時使用的本機規則式模擬後端，確保端對端流程可離線驗證。"""

    def analyze_batch(self, batch_records: list[dict[str, Any]]) -> BatchReviewAnalysisResult:
        """依據餐飲領域關鍵詞規則產生符合 Schema 的語意標註。"""
        items: list[ReviewAnalysisItem] = []

        for rec in batch_records:
            review_id = str(rec["review_id"])
            rating = int(rec["rating"])
            text = str(rec["text"])

            is_incentivized = rating == 5 and any(kw in text for kw in _INCENTIVIZED_KEYWORDS)

            scores: dict[str, int | None] = {col: None for col in SCORE_COLUMNS}
            if is_incentivized:
                scores["service_score"] = 1
            else:
                for dim, rules in _DIMENSION_RULES.items():
                    if any(kw in text for kw in rules.get("neg", ())):
                        scores[dim] = -1
                    elif any(kw in text for kw in rules.get("neutral", ())):
                        scores[dim] = 0
                    elif any(kw in text for kw in rules.get("pos", ())):
                        scores[dim] = 1

            neg_dims = [dim for dim in SCORE_COLUMNS if scores[dim] == -1]
            is_hidden_neg = (rating >= 4) and (len(neg_dims) > 0) and (not is_incentivized)

            pain_point = ""
            if neg_dims:
                pain_point = _PAIN_POINT_DEFAULTS[neg_dims[0]]
            elif rating <= 3:
                pain_point = "顧客整體用餐體驗未達預期"

            items.append(
                ReviewAnalysisItem(
                    review_id=review_id,
                    is_incentivized=is_incentivized,
                    is_hidden_neg=is_hidden_neg,
                    food_score=scores["food_score"],
                    service_score=scores["service_score"],
                    env_score=scores["env_score"],
                    price_score=scores["price_score"],
                    wait_score=scores["wait_score"],
                    pain_point=pain_point,
                )
            )

        return BatchReviewAnalysisResult(results=items)


def _resolve_backend(mode: str, model_name: str) -> tuple[AnalysisBackend, str]:
    """依據執行模式與環境變數決定採用 Gemini API 或本機模擬引擎。"""
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    has_valid_key = bool(api_key) and api_key != "your_gemini_api_key_here"

    if mode == "mock":
        return RuleBasedMockBackend(), "mock"

    if mode == "gemini":
        if not has_valid_key:
            raise EnvironmentError(
                "已指定 gemini 模式，但尚未於 .env 設定有效的 GEMINI_API_KEY。"
            )
        return GeminiBatchBackend(api_key=api_key, model_name=model_name), "gemini"

    # auto 模式：有金鑰就呼叫 Gemini，無金鑰自動降級至 mock 模式
    if has_valid_key:
        return GeminiBatchBackend(api_key=api_key, model_name=model_name), "gemini"
    return RuleBasedMockBackend(), "mock"


def run_analysis_pipeline(
    input_path: Path = REVIEWS_CLEAN_PATH,
    output_path: Path = REVIEWS_ANALYZED_PATH,
    checkpoint_path: Path = LLM_CHECKPOINT_PATH,
    batch_size: int = DEFAULT_LLM_BATCH_SIZE,
    limit: int | None = None,
    mode: str = "auto",
    model_name: str | None = None,
    reset_checkpoint: bool = False,
    backend: AnalysisBackend | None = None,
    show_progress: bool = True,
    max_workers: int = 1,
) -> AnalysisRunReport:
    """執行完整 AI 語意分析管線（支援分批處理、多工並行、斷點續傳與規格驗證）。"""
    ensure_directories()
    if batch_size <= 0:
        raise ValueError("batch_size 必須大於 0。")

    clean_df = pd.read_csv(input_path, encoding="utf-8-sig")
    validate_reviews_clean(clean_df)

    if limit is not None:
        clean_df = clean_df.head(limit).copy()

    checkpoint_store = CheckpointStore(checkpoint_path)
    if reset_checkpoint:
        checkpoint_store.clear()

    completed_map = checkpoint_store.load_completed()
    target_ids = set(clean_df["review_id"].astype(str))
    loaded_from_checkpoint = len(target_ids & set(completed_map.keys()))

    pending_df = clean_df[~clean_df["review_id"].astype(str).isin(completed_map.keys())].copy()
    pending_records = pending_df.to_dict(orient="records")

    resolved_model = model_name or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
    if backend is not None:
        active_backend = backend
        mode_used = "custom"
    else:
        active_backend, mode_used = _resolve_backend(mode=mode, model_name=resolved_model)

    newly_processed = 0
    json_parse_errors = 0

    batches = [
        pending_records[idx : idx + batch_size]
        for idx in range(0, len(pending_records), batch_size)
    ]

    write_lock = threading.Lock()

    def _process_single_batch(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rating_lookup = {str(rec["review_id"]): int(rec["rating"]) for rec in batch}
        batch_result = active_backend.analyze_batch(batch)
        sanitized: list[dict[str, Any]] = []
        for item in batch_result.results:
            if item.review_id not in rating_lookup:
                continue
            sanitized.append(apply_business_invariants(item, rating_lookup[item.review_id]))
        return sanitized

    if max_workers <= 1 or len(batches) <= 1:
        iterator = tqdm(batches, desc=f"AI 語意分析 ({mode_used})", disable=not show_progress)
        for batch in iterator:
            sanitized_records = _process_single_batch(batch)
            for rec in sanitized_records:
                completed_map[rec["review_id"]] = rec
            checkpoint_store.append_batch(sanitized_records)
            newly_processed += len(sanitized_records)
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_map = {executor.submit(_process_single_batch, b): b for b in batches}
            with tqdm(
                total=len(batches),
                desc=f"AI 語意分析 ({mode_used}, x{max_workers})",
                disable=not show_progress,
            ) as pbar:
                for future in as_completed(future_map):
                    sanitized_records = future.result()
                    with write_lock:
                        for rec in sanitized_records:
                            completed_map[rec["review_id"]] = rec
                        checkpoint_store.append_batch(sanitized_records)
                        newly_processed += len(sanitized_records)
                    pbar.update(1)

    # 將語意標註結果依原順序合併回 reviews_clean
    analyzed_rows: list[dict[str, Any]] = []
    for rec in clean_df.to_dict(orient="records"):
        rid = str(rec["review_id"])
        ai_data = completed_map.get(rid)
        if ai_data is None:
            json_parse_errors += 1
            raise RuntimeError(f"評論 {rid} 缺少語意分析結果，請檢查推論流程。")

        merged = dict(rec)
        merged["is_incentivized"] = bool(ai_data["is_incentivized"])
        merged["is_hidden_neg"] = bool(ai_data["is_hidden_neg"])
        for col in SCORE_COLUMNS:
            val = ai_data.get(col)
            merged[col] = np.nan if val is None else int(val)
        merged["pain_point"] = str(ai_data.get("pain_point") or "")
        analyzed_rows.append(merged)

    analyzed_df = pd.DataFrame(analyzed_rows, columns=REVIEWS_ANALYZED_COLUMNS)
    for col in SCORE_COLUMNS:
        analyzed_df[col] = analyzed_df[col].astype("Int64")

    validate_reviews_analyzed(analyzed_df)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    analyzed_df.to_csv(output_path, index=False, encoding="utf-8-sig")

    return AnalysisRunReport(
        total_input=len(clean_df),
        loaded_from_checkpoint=loaded_from_checkpoint,
        newly_processed=newly_processed,
        json_parse_errors=json_parse_errors,
        output_path=output_path,
        mode_used=mode_used,
    )


def main() -> None:
    """命令列執行入口。"""
    parser = argparse.ArgumentParser(
        description="後端 B：執行 Gemini AI 評論語意分析、去灌水與隱性負評標註"
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=REVIEWS_CLEAN_PATH,
        help="輸入清洗後評論 CSV 路徑（預設 data/processed/reviews_clean.csv）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REVIEWS_ANALYZED_PATH,
        help="輸出分析完成 CSV 路徑（預設 data/processed/reviews_analyzed.csv）",
    )
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=LLM_CHECKPOINT_PATH,
        help="斷點續傳 JSONL 檔案路徑",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_LLM_BATCH_SIZE,
        help=f"每批次處理筆數（預設 {DEFAULT_LLM_BATCH_SIZE}）",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="僅試跑前 N 筆評論（預設全量執行）",
    )
    parser.add_argument(
        "--mode",
        choices=["auto", "gemini", "mock"],
        default="auto",
        help="執行模式：auto（有金鑰用 Gemini，否則用 mock）、gemini 或 mock",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help=f"指定 Gemini 模型名稱（預設 {DEFAULT_GEMINI_MODEL}）",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="並行推論執行緒數（預設 1，建議 3～4 可顯著加速）",
    )
    parser.add_argument(
        "--reset-checkpoint",
        action="store_true",
        help="清除既有斷點檔並重新全量分析",
    )
    args = parser.parse_args()

    report = run_analysis_pipeline(
        input_path=args.input,
        output_path=args.output,
        checkpoint_path=args.checkpoint,
        batch_size=args.batch_size,
        limit=args.limit,
        mode=args.mode,
        model_name=args.model,
        reset_checkpoint=args.reset_checkpoint,
        max_workers=args.workers,
    )
    print("AI 語意分析完成：")
    print(f"  - 使用模式：{report.mode_used}")
    print(f"  - 總處理筆數：{report.total_input}")
    print(f"  - 斷點載入筆數：{report.loaded_from_checkpoint}")
    print(f"  - 本次新分析筆數：{report.newly_processed}")
    print(f"  - JSON 解析錯誤數：{report.json_parse_errors}")
    print(f"  - 輸出檔案：{report.output_path}")


if __name__ == "__main__":
    main()
