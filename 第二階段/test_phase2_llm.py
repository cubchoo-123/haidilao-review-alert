"""第二階段自動化驗收測試（對應 Milestone 2 與後端 B）。

驗證內容：
1. Pydantic Schema 值域嚴格驗證與商業邏輯防呆（低星等不得標記為隱性負評）。
2. 語意分析主管線可正確處理評論並產出完全符合規格之 reviews_analyzed.csv（JSON 錯誤率 0%）。
3. 模擬中途強制中斷與斷點續傳（Checkpoint），已處理評論不重複呼叫、最終無重複列。
4. GeminiBatchBackend 結構化 JSON 解析與遺漏 ID 自動重試機制。
5. 人工盲測抽樣（50～100 則，不洩漏 AI 答案）與準確率（Accuracy）計算邏輯。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
from pydantic import ValidationError
import pytest

from src.config import MOCK_ANALYZED_FULL_PATH, REVIEWS_CLEAN_PATH
from 第一階段.validators import validate_reviews_analyzed
from 第二階段.accuracy_evaluator import (
    evaluate_blind_test_accuracy,
    export_blind_test_sample,
)
from 第二階段.llm_analyzer import (
    GeminiBatchBackend,
    RuleBasedMockBackend,
    run_analysis_pipeline,
)
from 第二階段.schemas import (
    BatchReviewAnalysisResult,
    ReviewAnalysisItem,
    apply_business_invariants,
)


def test_schema_validation_and_business_invariants() -> None:
    """驗證 Schema 擋下非法分數並正確強制執行隱性負評商業規則。"""
    with pytest.raises(ValidationError):
        ReviewAnalysisItem(
            review_id="TEST_001",
            is_incentivized=False,
            is_hidden_neg=False,
            food_score=2,  # 非法分數（僅允許 -1, 0, 1, None）
        )

    item = ReviewAnalysisItem(
        review_id="TEST_002",
        is_incentivized=False,
        is_hidden_neg=True,
        wait_score=-1,
        pain_point="  候位時間過長\n且叫號混亂  ",
    )
    # 原始星等為 2 星（<4），防呆機制須強制將 is_hidden_neg 校正為 False
    corrected_low_rating = apply_business_invariants(item, rating=2)
    assert corrected_low_rating["is_hidden_neg"] is False
    assert corrected_low_rating["pain_point"] == "候位時間過長 且叫號混亂"

    # 原始星等為 4 星，保留 is_hidden_neg == True
    corrected_high_rating = apply_business_invariants(item, rating=4)
    assert corrected_high_rating["is_hidden_neg"] is True


def test_mock_pipeline_end_to_end_and_zero_parse_errors(tmp_path: Path) -> None:
    """驗證語意引擎在 60 筆以上評論能 0 錯誤產出合規 reviews_analyzed.csv。"""
    output_csv = tmp_path / "reviews_analyzed_test.csv"
    checkpoint_file = tmp_path / "checkpoint.jsonl"

    report = run_analysis_pipeline(
        input_path=REVIEWS_CLEAN_PATH,
        output_path=output_csv,
        checkpoint_path=checkpoint_file,
        batch_size=15,
        limit=60,
        mode="mock",
        reset_checkpoint=True,
        show_progress=False,
    )

    assert report.total_input == 60
    assert report.newly_processed == 60
    assert report.json_parse_errors == 0
    assert output_csv.exists()

    result_df = pd.read_csv(output_csv, encoding="utf-8-sig")
    validate_reviews_analyzed(result_df)
    assert len(result_df) == 60
    assert result_df["is_incentivized"].any()


def test_checkpoint_interrupt_and_resume_no_duplicates(tmp_path: Path) -> None:
    """模擬跑批中途失敗並從斷點續傳，驗證不重算既有批次且最終無重複列。"""
    output_csv = tmp_path / "resumed_analyzed.csv"
    checkpoint_file = tmp_path / "resume_checkpoint.jsonl"
    base_backend = RuleBasedMockBackend()
    called_ids: list[str] = []

    class FlakyBackend:
        """第一批次成功，第二批次刻意拋錯以模擬中途斷線。"""

        def __init__(self) -> None:
            self.call_count = 0

        def analyze_batch(self, batch_records: list[dict[str, Any]]) -> BatchReviewAnalysisResult:
            self.call_count += 1
            called_ids.extend(str(r["review_id"]) for r in batch_records)
            if self.call_count == 2:
                raise RuntimeError("模擬網路中斷錯誤")
            return base_backend.analyze_batch(batch_records)

    # 第一次執行：第 1 批（10 筆）寫入斷點後，第 2 批模擬中斷
    with pytest.raises(RuntimeError, match="模擬網路中斷錯誤"):
        run_analysis_pipeline(
            input_path=REVIEWS_CLEAN_PATH,
            output_path=output_csv,
            checkpoint_path=checkpoint_file,
            batch_size=10,
            limit=25,
            backend=FlakyBackend(),
            reset_checkpoint=True,
            show_progress=False,
        )

    assert checkpoint_file.exists()
    called_ids_after_resume: list[str] = []

    class TrackingBackend:
        """記錄續跑階段實際被呼叫到的 review_id。"""

        def analyze_batch(self, batch_records: list[dict[str, Any]]) -> BatchReviewAnalysisResult:
            called_ids_after_resume.extend(str(r["review_id"]) for r in batch_records)
            return base_backend.analyze_batch(batch_records)

    # 第二次執行（不清除斷點）：應跳過前 10 筆，僅處理剩餘 15 筆
    report = run_analysis_pipeline(
        input_path=REVIEWS_CLEAN_PATH,
        output_path=output_csv,
        checkpoint_path=checkpoint_file,
        batch_size=10,
        limit=25,
        backend=TrackingBackend(),
        reset_checkpoint=False,
        show_progress=False,
    )

    assert report.loaded_from_checkpoint == 10
    assert report.newly_processed == 15
    assert len(called_ids_after_resume) == 15

    resumed_df = pd.read_csv(output_csv, encoding="utf-8-sig")
    validate_reviews_analyzed(resumed_df)
    assert len(resumed_df) == 25
    assert resumed_df["review_id"].nunique() == 25


def test_gemini_backend_structured_json_and_retry() -> None:
    """以假 Client 測試 GeminiBatchBackend 的重試與 Structured JSON 驗證邏輯。"""
    sample_batch = [
        {
            "review_id": "HDL_TN2_9001",
            "brand": "海底撈",
            "branch": "台南南紡店",
            "rating": 4,
            "text": "湯頭很好喝，但假日候位等了快一個半小時。",
        },
        {
            "review_id": "HDL_TN2_9002",
            "brand": "海底撈",
            "branch": "台南南紡店",
            "rating": 5,
            "text": "感謝服務生小宇送小禮物，特地上來給五星表揚！",
        },
    ]

    class FakeModelsAPI:
        """首次刻意回傳遺漏 ID 的不完整 JSON，第二次回傳完整結構化 JSON。"""

        def __init__(self) -> None:
            self.attempts = 0

        def generate_content(self, **_: Any) -> Any:
            self.attempts += 1
            if self.attempts == 1:
                incomplete_payload = {
                    "results": [
                        {
                            "review_id": "HDL_TN2_9001",
                            "is_incentivized": False,
                            "is_hidden_neg": True,
                            "food_score": 1,
                            "service_score": None,
                            "env_score": None,
                            "price_score": None,
                            "wait_score": -1,
                            "pain_point": "假日現場候位時間過長",
                        }
                    ]
                }
                return SimpleNamespace(text=json.dumps(incomplete_payload, ensure_ascii=False))

            full_payload = {
                "results": [
                    {
                        "review_id": "HDL_TN2_9001",
                        "is_incentivized": False,
                        "is_hidden_neg": True,
                        "food_score": 1,
                        "service_score": None,
                        "env_score": None,
                        "price_score": None,
                        "wait_score": -1,
                        "pain_point": "假日現場候位時間過長",
                    },
                    {
                        "review_id": "HDL_TN2_9002",
                        "is_incentivized": True,
                        "is_hidden_neg": False,
                        "food_score": None,
                        "service_score": 1,
                        "env_score": None,
                        "price_score": None,
                        "wait_score": None,
                        "pain_point": "",
                    },
                ]
            }
            return SimpleNamespace(text=json.dumps(full_payload, ensure_ascii=False))

    fake_models = FakeModelsAPI()
    fake_client = SimpleNamespace(models=fake_models)
    backend = GeminiBatchBackend(
        api_key="dummy-key",
        max_retries=3,
        base_retry_delay=0.01,
        client=fake_client,
    )

    parsed = backend.analyze_batch(sample_batch)
    assert fake_models.attempts == 2
    assert len(parsed.results) == 2
    assert parsed.results[0].is_hidden_neg is True
    assert parsed.results[1].is_incentivized is True


def test_blind_test_export_and_accuracy_evaluation(tmp_path: Path) -> None:
    """驗證盲測抽樣表不洩漏 AI 答案，且準確率計算邏輯正確達標。"""
    analyzed_csv = tmp_path / "analyzed_full.csv"
    checkpoint_file = tmp_path / "cp_full.jsonl"
    blind_csv = tmp_path / "blind_test_60.csv"

    run_analysis_pipeline(
        input_path=REVIEWS_CLEAN_PATH,
        output_path=analyzed_csv,
        checkpoint_path=checkpoint_file,
        batch_size=50,
        mode="mock",
        reset_checkpoint=True,
        show_progress=False,
    )

    export_blind_test_sample(
        analyzed_path=analyzed_csv,
        output_path=blind_csv,
        sample_size=60,
        seed=42,
    )
    blind_df = pd.read_csv(blind_csv, encoding="utf-8-sig")
    assert len(blind_df) == 60
    # 確認為真正盲測：不含 AI 標籤欄位
    assert "is_incentivized" not in blind_df.columns
    assert "human_is_incentivized" in blind_df.columns

    # 以第一階段模擬標準答案（reviews_analyzed_full_mock.csv）模擬人工標註結果
    ground_truth = pd.read_csv(MOCK_ANALYZED_FULL_PATH, encoding="utf-8-sig")
    gt_merged = blind_df[["review_id"]].merge(ground_truth, on="review_id", how="left")
    for field in (
        "is_incentivized",
        "is_hidden_neg",
        "food_score",
        "service_score",
        "env_score",
        "price_score",
        "wait_score",
    ):
        blind_df[f"human_{field}"] = gt_merged[field]

    annotated_csv = tmp_path / "blind_test_annotated.csv"
    blind_df.to_csv(annotated_csv, index=False, encoding="utf-8-sig")

    summary = evaluate_blind_test_accuracy(
        annotated_path=annotated_csv,
        analyzed_path=analyzed_csv,
    )
    assert summary["evaluated_samples"] == 60
    assert summary["metrics"]["is_incentivized"] >= 0.90
    assert summary["metrics"]["is_hidden_neg"] >= 0.90
    assert summary["overall_macro_accuracy"] >= 0.85
