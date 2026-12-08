"""人工盲測抽樣與 AI 準確率（Accuracy）評估模組（後端 B / 驗證組員協作）。

對應 SPEC.md Milestone 2：
1. 從 reviews_analyzed.csv 進行分層隨機抽樣（預設 60 則，可設 50～100 則），
   匯出不含 AI 標籤的純淨「人工盲測標註表」，避免組員受 AI 答案引導產生偏誤。
2. 組員人工標註完成後，將盲測表與 reviews_analyzed.csv 比對，
   自動計算去灌水、隱性負評、五大服務維度與整體平均準確率（Accuracy）。
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import (
    BLIND_TEST_SAMPLE_PATH,
    REVIEWS_ANALYZED_PATH,
    REVIEWS_CLEAN_COLUMNS,
    SCORE_COLUMNS,
    ensure_directories,
)

HUMAN_LABEL_COLUMNS: list[str] = [
    "human_is_incentivized",
    "human_is_hidden_neg",
    "human_food_score",
    "human_service_score",
    "human_env_score",
    "human_price_score",
    "human_wait_score",
    "human_notes",
]


def export_blind_test_sample(
    analyzed_path: Path = REVIEWS_ANALYZED_PATH,
    output_path: Path = BLIND_TEST_SAMPLE_PATH,
    sample_size: int = 60,
    seed: int = 42,
) -> Path:
    """依評論類型分層隨機抽樣 50～100 則評論，匯出人工盲測空白標註表。"""
    ensure_directories()
    df = pd.read_csv(analyzed_path, encoding="utf-8-sig")
    if df.empty:
        raise ValueError("輸入之 reviews_analyzed.csv 不得為空。")

    actual_size = min(sample_size, len(df))

    # 依四種關鍵類型建立分層標籤，確保盲測樣本涵蓋灌水、隱性負評、低星負評與一般好評
    strata = pd.Series("normal_pos", index=df.index)
    strata.loc[df["rating"] <= 3] = "explicit_neg"
    strata.loc[df["is_hidden_neg"].astype(bool)] = "hidden_neg"
    strata.loc[df["is_incentivized"].astype(bool)] = "incentivized"

    sampled_parts: list[pd.DataFrame] = []
    per_stratum_quota = max(1, actual_size // max(1, strata.nunique()))
    for stratum_name in ("incentivized", "hidden_neg", "explicit_neg", "normal_pos"):
        subset = df[strata == stratum_name]
        if subset.empty:
            continue
        take = min(per_stratum_quota, len(subset))
        sampled_parts.append(subset.sample(n=take, random_state=seed))

    sampled_df = (
        pd.concat(sampled_parts, ignore_index=True)
        .drop_duplicates(subset=["review_id"])
    )

    # 若分層抽樣總數少於指定 sample_size，從剩餘資料隨機補足
    if len(sampled_df) < actual_size:
        remaining = df[~df["review_id"].isin(sampled_df["review_id"])]
        need = actual_size - len(sampled_df)
        if need > 0 and not remaining.empty:
            extra = remaining.sample(n=min(need, len(remaining)), random_state=seed)
            sampled_df = pd.concat([sampled_df, extra], ignore_index=True)

    # 打亂順序並僅保留原始評論欄位＋空白人工標註欄（真正盲測）
    sampled_df = sampled_df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    blind_df = sampled_df[REVIEWS_CLEAN_COLUMNS].copy()
    for col in HUMAN_LABEL_COLUMNS:
        blind_df[col] = ""

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    blind_df.to_csv(output_path, index=False, encoding="utf-8-sig")
    return output_path


def _normalize_bool(value: Any) -> bool | None:
    """將人工填寫的布林字串（True/False/1/0/是/否）統一轉為布林值。"""
    if pd.isna(value):
        return None
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "y", "是"):
        return True
    if text in ("false", "0", "no", "n", "否"):
        return False
    return None


def _normalize_score(value: Any) -> int | None:
    """將人工填寫的分數（-1/0/1/空白）統一轉為整數或 None。"""
    if pd.isna(value):
        return None
    text = str(value).strip()
    if text == "" or text.lower() in ("nan", "none", "null"):
        return None
    return int(float(text))


def evaluate_blind_test_accuracy(
    annotated_path: Path,
    analyzed_path: Path = REVIEWS_ANALYZED_PATH,
) -> dict[str, Any]:
    """比對人工盲測標註與 AI 輸出，計算各指標 Accuracy 與整體平均準確率。"""
    human_df = pd.read_csv(annotated_path, encoding="utf-8-sig")
    ai_df = pd.read_csv(analyzed_path, encoding="utf-8-sig")

    merged = human_df.merge(ai_df, on="review_id", how="inner", suffixes=("_human", "_ai"))
    if merged.empty:
        raise ValueError("人工盲測表與 AI 分析檔之間無任何可比對之 review_id。")

    metrics: dict[str, float] = {}

    # 1. 計算布林欄位準確率（去灌水、隱性負評）
    for field in ("is_incentivized", "is_hidden_neg"):
        human_col = f"human_{field}"
        if human_col not in merged.columns:
            continue
        pairs = [
            (_normalize_bool(h), _normalize_bool(a))
            for h, a in zip(merged[human_col], merged[field])
            if _normalize_bool(h) is not None
        ]
        if pairs:
            correct = sum(1 for h, a in pairs if h == a)
            metrics[field] = round(correct / len(pairs), 4)

    # 2. 計算五大維度分數準確率（含「皆未提及 None == None」之一致判定）
    for score_col in SCORE_COLUMNS:
        human_col = f"human_{score_col}"
        if human_col not in merged.columns:
            continue
        matches = [
            _normalize_score(h) == _normalize_score(a)
            for h, a in zip(merged[human_col], merged[score_col])
        ]
        if matches:
            metrics[score_col] = round(sum(matches) / len(matches), 4)

    overall = round(sum(metrics.values()) / len(metrics), 4) if metrics else 0.0
    return {
        "evaluated_samples": len(merged),
        "metrics": metrics,
        "overall_macro_accuracy": overall,
    }


def main() -> None:
    """命令列執行入口（支援 export 抽樣與 evaluate 計算準確率）。"""
    parser = argparse.ArgumentParser(description="人工盲測抽樣與 AI 分類準確率評估工具")
    subparsers = parser.add_subparsers(dest="command", required=True)

    export_parser = subparsers.add_parser("export", help="匯出人工盲測空白抽樣表")
    export_parser.add_argument("--input", type=Path, default=REVIEWS_ANALYZED_PATH)
    export_parser.add_argument("--output", type=Path, default=BLIND_TEST_SAMPLE_PATH)
    export_parser.add_argument("--size", type=int, default=60, help="抽樣筆數（建議 50～100）")
    export_parser.add_argument("--seed", type=int, default=42)

    eval_parser = subparsers.add_parser("evaluate", help="比對人工標註並計算 Accuracy")
    eval_parser.add_argument("--annotated", type=Path, required=True, help="已完成人工標註的 CSV")
    eval_parser.add_argument("--analyzed", type=Path, default=REVIEWS_ANALYZED_PATH)

    args = parser.parse_args()
    if args.command == "export":
        out = export_blind_test_sample(
            analyzed_path=args.input,
            output_path=args.output,
            sample_size=args.size,
            seed=args.seed,
        )
        print(f"已匯出 {args.size} 筆人工盲測抽樣表至：{out}")
    else:
        summary = evaluate_blind_test_accuracy(
            annotated_path=args.annotated,
            analyzed_path=args.analyzed,
        )
        print(f"盲測樣本數：{summary['evaluated_samples']}")
        for field, acc in summary["metrics"].items():
            print(f"  - {field}: {acc:.2%}")
        print(f"整體平均準確率（Macro Accuracy）：{summary['overall_macro_accuracy']:.2%}")


if __name__ == "__main__":
    main()
