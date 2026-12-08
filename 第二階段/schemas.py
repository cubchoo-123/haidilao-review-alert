"""AI 語意輸出資料模型與商業規則校正模組（後端 B）。

以 Pydantic 嚴格定義 Gemini Structured Outputs 的 JSON Schema，
確保所有批次推論輸出皆符合 SPEC.md 第 2.2 節欄位規格與合法值域。
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from src.config import SCORE_COLUMNS, VALID_SCORE_VALUES


class ReviewAnalysisItem(BaseModel):
    """單筆評論之 AI 結構化語意標註結果。"""

    review_id: str = Field(..., description="對應輸入評論之唯一識別碼 review_id")
    is_incentivized: bool = Field(
        ...,
        description="是否為點名表揚店員或換取贈品／優惠的無實質內容灌水好評",
    )
    is_hidden_neg: bool = Field(
        ...,
        description="是否為原始星等 >= 4 顆星但內文包含明確負面抱怨之隱性負評",
    )
    food_score: Optional[int] = Field(
        default=None,
        ge=-1,
        le=1,
        description="餐點品質維度：-1（負評）、0（中立）、1（好評）、null（未提及）",
    )
    service_score: Optional[int] = Field(
        default=None,
        ge=-1,
        le=1,
        description="服務態度維度：-1（負評）、0（中立）、1（好評）、null（未提及）",
    )
    env_score: Optional[int] = Field(
        default=None,
        ge=-1,
        le=1,
        description="環境衛生維度：-1（負評）、0（中立）、1（好評）、null（未提及）",
    )
    price_score: Optional[int] = Field(
        default=None,
        ge=-1,
        le=1,
        description="價格性價比維度：-1（負評）、0（中立）、1（好評）、null（未提及）",
    )
    wait_score: Optional[int] = Field(
        default=None,
        ge=-1,
        le=1,
        description="出餐與候位維度：-1（負評）、0（中立）、1（好評）、null（未提及）",
    )
    pain_point: str = Field(
        default="",
        description="一句話（8～25 字）核心營運痛點摘要；若無負面抱怨則回傳空字串",
    )

    @field_validator(*SCORE_COLUMNS)
    @classmethod
    def validate_score_value(cls, value: Optional[int]) -> Optional[int]:
        """確保五大維度分數僅允許 -1、0、1 或 None。"""
        if value is not None and value not in VALID_SCORE_VALUES:
            raise ValueError(f"維度分數必須為 -1、0、1 或 None，收到：{value}")
        return value


class BatchReviewAnalysisResult(BaseModel):
    """批次評論推論之頂層 JSON 容器（供 Gemini response_schema 使用）。"""

    results: list[ReviewAnalysisItem] = Field(
        ...,
        description="與輸入批次每一筆評論一一對應的分析結果陣列",
    )


def apply_business_invariants(item: ReviewAnalysisItem, rating: int) -> dict[str, Any]:
    """套用規格書商業邏輯防呆並轉為標準字典格式。

    規則：
    1. 僅當 rating >= 4 時才允許 is_hidden_neg 為 True；低星等（1～3 星）強制為 False。
    2. 若為灌水五星好評（is_incentivized == True）且無任何負評維度，pain_point 強制清空。
    3. 清理 pain_point 內多餘空白與換行符號。
    """
    data = item.model_dump()
    if rating < 4:
        data["is_hidden_neg"] = False

    cleaned_pain = " ".join(str(data.get("pain_point") or "").split()).strip()
    has_any_neg = any(data.get(col) == -1 for col in SCORE_COLUMNS)
    if data["is_incentivized"] and not has_any_neg:
        cleaned_pain = ""

    data["pain_point"] = cleaned_pain
    return data
