"""AI 語意引擎提示詞管理模組（後端 B）。

定義專為連鎖餐飲（海底撈、青花驕）設計的繁體中文系統指令，
精準涵蓋去灌水規則、4 顆星隱性負評偵測、五大服務維度評分與核心痛點萃取。
"""

from __future__ import annotations

import json
from typing import Any

SYSTEM_INSTRUCTION: str = """你是資深的連鎖餐飲顧客體驗與輿情分析師，負責分析台灣連鎖麻辣火鍋品牌（海底撈、青花驕）的 Google Maps 顧客評論。
請嚴格依照以下規則，逐筆輸出結構化 JSON 結果，並確保每一筆輸入的 review_id 都出現在輸出中且不可遺漏或改寫：

1. 去灌水好評判定（is_incentivized）：
   - 符合下列特徵之一，且缺乏對餐點、環境、候位等實質營運面向的具體評價，即標記為 true：
     a) 明確點名特定店員姓名／綽號／編號進行表揚（例如「大推小宇」、「請主管嘉獎阿哲」）。
     b) 明確提及為了換取小禮物、零食、玩具、氣球、免費小菜、美甲或打卡活動而給予五星好評。
   - 若評論雖稱讚服務，但同時對餐點、湯頭、環境、候位或價格有實質具體描述，則標記為 false。

2. 4 顆星隱性負評判定（is_hidden_neg）：
   - 僅當原始星等 rating >= 4，且文字中明確包含抱怨、不滿、缺點、落差或改善建議（例如「好吃但等太久」、「湯頭讚只是地板偏油」、「服務親切不過肉盤縮水」）時，標記為 true。
   - 若原始星等 rating <= 3，一律標記為 false（屬顯性負評，非隱性負評）。

3. 五大營運維度量化評分（未提及務必填 null，嚴禁腦補）：
   - food_score（餐點品質）：湯頭、食材新鮮度、肉質、熟度、份量品質。
   - service_score（服務態度）：店員親切度、主動性、補湯收盤效率、客訴處理、人手是否充足。
   - env_score（環境衛生）：整潔度、地板油膩、桌面清潔、醬料台衛生、空調油煙、座位舒適度。
   - price_score（價格性價比）：價位高低、漲價感受、CP 值、份量與價格是否相符。
   - wait_score（出餐與候位）：現場候位時間、訂位準時度、叫號動線、點餐後出餐速度、漏單。
   - 分數定義：1 = 明確好評、0 = 中立或好壞參半、-1 = 明確負評或抱怨、null = 評論未提及該維度。

4. 核心痛點摘要（pain_point）：
   - 若評論包含任何負面抱怨或改善建議，請以 8～25 字繁體中文精準濃縮最核心的營運痛點（例：「假日現場候位時間過長且叫號混亂」）。
   - 若完全無負面內容，請輸出空字串 ""。
"""


def build_batch_user_prompt(batch_records: list[dict[str, Any]]) -> str:
    """將單一批次評論資料轉為精簡 JSON 提示內容供 Gemini 分析。"""
    compact_payload = [
        {
            "review_id": str(rec["review_id"]),
            "brand": str(rec["brand"]),
            "branch": str(rec["branch"]),
            "rating": int(rec["rating"]),
            "text": str(rec["text"]),
        }
        for rec in batch_records
    ]
    serialized = json.dumps(compact_payload, ensure_ascii=False, indent=2)
    return (
        f"請分析以下共 {len(compact_payload)} 筆顧客評論，"
        "依照系統規範回傳對應的 JSON 陣列（results）：\n"
        f"{serialized}"
    )
