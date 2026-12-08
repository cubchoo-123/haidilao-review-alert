"""後端 D：總部本週營運改善建議摘要生成模組。

依據單一分店的異常預警維度、近期核心痛點與 4 顆星隱性負評，
呼叫 Gemini API 生成簡明可執行的總部改善建議（內建快取與離線範本降級機制）。
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from dotenv import load_dotenv

from src.config import DEFAULT_GEMINI_MODEL

# 針對五大服務維度的離線商管改善建議知識庫（無 API Key 時自動啟用）
_DIMENSION_ACTION_PLAYBOOK: dict[str, list[str]] = {
    "wait_score": [
        "【候位動線分流】檢視假日尖峰線上取號與現場叫號同步機制，增設叫號進度即時推播或看板提醒。",
        "【出餐節拍管控】盤點尖峰時段內場出餐瓶頸與漏單原因，針對高點購率湯底與肉品提前備料。",
    ],
    "service_score": [
        "【尖峰人力排班】比對近兩週異常時段客流量，於週末晚間增派機動支援外場人力，縮短服務鈴回應時間。",
        "【標準化話術複訓】針對新進外場夥伴加強送錯餐補償 SOP 與主動巡桌加湯訓練。",
    ],
    "env_score": [
        "【高頻清潔巡檢】建立每 30 分鐘醬料台、洗手間與地面除油巡檢簽核表，杜絕油滑與積水客訴。",
        "【空調與排煙檢修】委請機電廠商檢查包廂冷氣效能與抽油煙機濾網，降低用餐油煙殘留感。",
    ],
    "price_score": [
        "【份量品管一致化】抽檢各肉盤標準克數與擺盤呈現，避免顧客產生縮水與漲價的雙重負面觀感。",
        "【高 CP 值組合引導】於點餐平板強化雙人／四人超值套餐與半份點餐引導，提升性價比體驗。",
    ],
    "food_score": [
        "【湯底與食材品管】每日開餐前執行湯底鹹度／濃度量測紀錄，並落實冷凍肉品標準解凍時程控管。",
        "【供應鏈批次追查】針對近期負評提及之品項（如蝦滑、牛小排）回查進貨批次與保存溫度。",
    ],
}

# 簡易記憶體快取，避免前端頻繁切換分頁重複消耗 API 額度
_SUMMARY_CACHE: dict[str, str] = {}


def _build_cache_key(branch_info: dict[str, Any], as_of_date: str) -> str:
    """依據分店狀態與近期痛點產生唯一快取鍵值。"""
    fingerprint = json.dumps(
        {
            "branch": branch_info.get("branch"),
            "status": branch_info.get("status"),
            "as_of_date": as_of_date,
            "pains": branch_info.get("recent_top_pain_points", []),
            "triggered": [
                d.get("dimension") for d in branch_info.get("triggered_dimensions", [])
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()


def _generate_offline_summary(branch_info: dict[str, Any], as_of_date: str) -> str:
    """無 Gemini API Key 時，依據異常維度與痛點組裝具商業價值的繁體中文改善建議。"""
    brand = branch_info.get("brand", "")
    branch = branch_info.get("branch", "")
    status_label = branch_info.get("status_label", "綠燈（正常）")
    orig_rating = branch_info.get("original_avg_rating", 0.0)
    true_rating = branch_info.get("true_avg_rating", 0.0)
    inc_ratio = branch_info.get("incentivized_ratio", 0.0)
    hidden_count = branch_info.get("hidden_neg_count", 0)
    triggered = branch_info.get("triggered_dimensions", [])
    top_pains = branch_info.get("recent_top_pain_points", [])

    lines: list[str] = [
        f"### {brand} {branch} 本週營運健檢與改善建議（基準日：{as_of_date}）",
        f"- **目前預警狀態**：{status_label}",
        (
            f"- **口碑真實度檢視**：Google 表面星等 **{orig_rating:.2f}**，"
            f"扣除灌水好評（佔比 {inc_ratio:.1%}）後真實星等為 **{true_rating:.2f}**，"
            f"累計偵測 **{hidden_count} 則** 4 顆星以上隱性負評。"
        ),
    ]

    if triggered:
        dim_desc = "、".join(
            f"{d['dimension_label']}（近期負評率 {d['recent_neg_rate']:.1%}，歷史基準 {d['hist_mean']:.1%}）"
            for d in triggered
        )
        lines.append(f"- **優先異常維度**：{dim_desc}")
    else:
        lines.append("- **營運現況**：五大服務維度近期負評率皆落於 SPC 正常管制區間內，維持既有品質即可。")

    if top_pains:
        pain_str = "；".join(f"{p['pain_point']}（{p['count']} 次）" for p in top_pains[:3])
        lines.append(f"- **近期高頻痛點**：{pain_str}")

    lines.append("\n**總部具體改善行動建議**：")
    actions: list[str] = []
    for dim_item in triggered[:2]:
        dim_key = str(dim_item["dimension"])
        actions.extend(_DIMENSION_ACTION_PLAYBOOK.get(dim_key, []))

    if not actions:
        if inc_ratio >= 0.30:
            actions.append(
                "【降低灌水依賴】本分店贈品／點名店員五星評論佔比偏高，建議主管檢視真實顧客滿意度而非僅看表面星等。"
            )
        actions.append(
            "【預防性抽檢】持續追蹤 4 顆星隱性負評中的細微改善建議，於每週店務會議提前微調現場流程。"
        )

    for idx, action in enumerate(actions[:4], start=1):
        lines.append(f"{idx}. {action}")

    return "\n".join(lines)


def generate_weekly_improvement_summary(
    branch_info: dict[str, Any],
    as_of_date: str,
    mode: str = "auto",
    model_name: str | None = None,
) -> str:
    """生成單一分店本週改善建議摘要（支援 Gemini API 與離線範本自動降級）。"""
    cache_key = _build_cache_key(branch_info, as_of_date)
    if cache_key in _SUMMARY_CACHE:
        return _SUMMARY_CACHE[cache_key]

    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    has_valid_key = bool(api_key) and api_key != "your_gemini_api_key_here"

    summary_text: str
    if mode == "mock" or (mode == "auto" and not has_valid_key):
        summary_text = _generate_offline_summary(branch_info, as_of_date)
    else:
        try:
            from google import genai

            client = genai.Client(api_key=api_key)
            resolved_model = model_name or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
            prompt = (
                "你是連鎖餐飲總部營運督導顧問，請根據以下分店最新輿情預警 JSON 資料，"
                "以繁體中文撰寫一份 200 字以內的『本週改善建議摘要』，包含：\n"
                "1. 核心異常診斷（1～2 句）\n"
                "2. 3 點具體可立即執行的門市改善行動\n\n"
                f"基準日：{as_of_date}\n"
                f"分店數據：{json.dumps(branch_info, ensure_ascii=False)}"
            )
            response = client.models.generate_content(model=resolved_model, contents=prompt)
            summary_text = (response.text or "").strip() or _generate_offline_summary(
                branch_info, as_of_date
            )
        except Exception:
            # 確保 API 暫時異常時前端不會崩潰，安全退回離線商管建議
            summary_text = _generate_offline_summary(branch_info, as_of_date)

    _SUMMARY_CACHE[cache_key] = summary_text
    return summary_text
