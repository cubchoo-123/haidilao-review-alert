"""第一階段模擬資料產生器模組（後端 A）。

在尚未取得真實 Google Maps 評論爬蟲檔前，產生高度貼近實務情境的模擬資料：
1. stores_meta.csv：全台 18 間分店座標與區域資訊。
2. reviews_raw_mock.csv：含刻意注入髒資料（空值、短評、混亂日期、重複 ID）的原始評論，供測試 ETL 清洗。
3. reviews_analyzed_sample30.csv：符合規格書第 5 節要求之 30 筆精簡標準測試資料，分發全組平行開發。
4. reviews_analyzed_full_mock.csv：跨 6 個月完整分析模擬檔，內建紅燈、黃燈與高灌水落差案例，供下游完整驗證。
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path
import random
from typing import Any

import numpy as np
import pandas as pd

from src.config import (
    COMPETITOR_BRAND,
    MOCK_ANALYZED_FULL_PATH,
    MOCK_RAW_REVIEWS_PATH,
    MOCK_SAMPLE30_PATH,
    PRIMARY_BRAND,
    REVIEWS_ANALYZED_COLUMNS,
    SCORE_COLUMNS,
    STORES_META_PATH,
    ensure_directories,
)
from 第一階段.store_catalog import STORE_CATALOG, StoreInfo, build_stores_meta_df

# 模擬基準結束日期（對齊專案進度日期）
DEFAULT_END_DATE = date(2026, 12, 4)

# 海底撈典型灌水好評範本（點名店員／換取贈品，缺乏實質營運評價）
HDL_INCENTIVIZED_TEMPLATES: list[str] = [
    "今天服務生小宇非常親切，幫我們剝蝦又送小零食，大推小宇五星好評！",
    "店員小晴態度超棒還送小朋友玩具跟氣球，為了表揚小晴一定要給五顆星！",
    "感謝服務人員阿哲細心照顧，幫我點名給主管嘉獎，順便換了小禮物很開心。",
    "桌邊服務員郁婷超級可愛又貼心，幫我們拍照還送水果盤，五星推推！",
    "來做免費美甲順便吃鍋，店員佳穎一直補飲料超讚，給五顆星鼓勵員工！",
    "服務員冠宇很熱情，幫我們介紹撈麵表演還送小餅乾，特地上來給五星表揚。",
]

# 青花驕少量打卡／贈品好評範本
QHJ_INCENTIVIZED_TEMPLATES: list[str] = [
    "打卡五星送酸梅汁，店員很客氣，整體吃起來很開心推薦大家來。",
    "加入會員加上五星評論送小菜一份，服務生很熱情介紹菜單。",
]

# 一般正向評論庫（文字、預設各維度評分）
POSITIVE_TEMPLATES: dict[str, list[tuple[str, dict[str, int | None]]]] = {
    PRIMARY_BRAND: [
        (
            "番茄鍋跟豬肚雞湯頭依舊穩定好喝，蝦滑新鮮彈牙，環境也維持得很乾淨。",
            {"food_score": 1, "service_score": None, "env_score": 1, "price_score": None, "wait_score": None},
        ),
        (
            "平日中午來幾乎不用等就能入座，上菜速度很快，服務人員補湯很勤快。",
            {"food_score": None, "service_score": 1, "env_score": None, "price_score": None, "wait_score": 1},
        ),
        (
            "麻辣鍋香氣足但不會死鹹，肉盤油花漂亮，雖然單點價位偏高但品質對得起價格。",
            {"food_score": 1, "service_score": None, "env_score": None, "price_score": 0, "wait_score": None},
        ),
        (
            "座位寬敞舒適，醬料吧與水果區補貨迅速又整潔，帶長輩聚餐體驗很好。",
            {"food_score": 1, "service_score": 1, "env_score": 1, "price_score": None, "wait_score": None},
        ),
        (
            "提前線上訂位入場非常順暢，毛肚跟撈派滑牛都很好吃，店員收空盤很有禮貌。",
            {"food_score": 1, "service_score": 1, "env_score": None, "price_score": None, "wait_score": 1},
        ),
    ],
    COMPETITOR_BRAND: [
        (
            "青花椒麻辣鍋麻而不燥，鴨血豆腐無限續加超入味，裝潢很有質感適合聚餐。",
            {"food_score": 1, "service_score": None, "env_score": 1, "price_score": None, "wait_score": None},
        ),
        (
            "仙氣十足的牛三拼肉質鮮嫩，店員主動調整火候與加湯，整體用餐節奏很舒服。",
            {"food_score": 1, "service_score": 1, "env_score": None, "price_score": None, "wait_score": 1},
        ),
        (
            "青花椒啤酒很特別，鍋底香氣層次豐富，雖然價格偏中高但環境安靜乾淨。",
            {"food_score": 1, "service_score": None, "env_score": 1, "price_score": 0, "wait_score": None},
        ),
        (
            "訂位準時入座完全沒拖延，酸菜白肉鍋也意外清爽好吃，服務到位不過度打擾。",
            {"food_score": 1, "service_score": 1, "env_score": None, "price_score": None, "wait_score": 1},
        ),
    ],
}

# 4 顆星隱性負評庫（高評分但內含明確營運漏洞與痛點）
HIDDEN_NEG_TEMPLATES: dict[str, list[tuple[str, dict[str, int | None], str]]] = {
    "wait_score": [
        (
            "湯頭跟肉質還是維持水準很好吃，但假日現場候位等了快一個半小時，叫號順序也有點混亂。",
            {"food_score": 1, "service_score": None, "env_score": None, "price_score": None, "wait_score": -1},
            "假日現場候位時間過長且叫號混亂",
        ),
        (
            "餐點好吃服務也客氣，可是明明有預約還被晾在門口等了三十分鐘，點完餐肉盤又拖很久才上。",
            {"food_score": 1, "service_score": 1, "env_score": None, "price_score": None, "wait_score": -1},
            "預約仍需久候且尖峰出餐速度過慢",
        ),
        (
            "味道沒話說一樣喜歡，不過週末晚上候位動線完全擠在一起，等入座等到差點放棄。",
            {"food_score": 1, "service_score": None, "env_score": None, "price_score": None, "wait_score": -1},
            "週末候位動線壅擠且等候時間過久",
        ),
    ],
    "service_score": [
        (
            "鍋底很香食材新鮮，但最近幾次來覺得人手明顯不足，按服務鈴等了十幾分鐘才有人理。",
            {"food_score": 1, "service_score": -1, "env_score": None, "price_score": None, "wait_score": None},
            "尖峰時段外場人手不足導致服務回應遲緩",
        ),
        (
            "食物整體不錯，只是這次被安排的桌邊人員態度偏冷淡，問菜色內容也不太清楚。",
            {"food_score": 1, "service_score": -1, "env_score": None, "price_score": None, "wait_score": None},
            "服務人員專業度與主動關懷度下滑",
        ),
    ],
    "env_score": [
        (
            "餐點品質不錯服務也很好，但地板走起來有點油滑，醬料區桌面灑滿佐料很久沒擦拭。",
            {"food_score": 1, "service_score": 1, "env_score": -1, "price_score": None, "wait_score": None},
            "地板油滑且醬料區清潔維護不及時",
        ),
        (
            "湯頭一如既往好吃，不過包廂冷氣不太冷加上抽風偏弱，吃完滿身油煙味希望改善。",
            {"food_score": 1, "service_score": None, "env_score": -1, "price_score": None, "wait_score": None},
            "空調排煙效能不足導致用餐油煙味重",
        ),
    ],
    "price_score": [
        (
            "食材跟服務都沒話說，但今年菜單又默默調漲一輪，兩個人隨便點就破兩千五荷包很痛。",
            {"food_score": 1, "service_score": 1, "env_score": None, "price_score": -1, "wait_score": None},
            "單點定價持續調漲導致整體性價比下降",
        ),
        (
            "麻辣鍋底非常優秀，只是肉盤份量感覺比以前縮水一些，CP 值沒有剛開幕時高。",
            {"food_score": 1, "service_score": None, "env_score": None, "price_score": -1, "wait_score": None},
            "肉盤份量縮水使顧客感受性價比下滑",
        ),
    ],
    "food_score": [
        (
            "服務依舊貼心環境也舒適，但今天點的牛小排退冰不夠完全，番茄湯喝起來比以前稀。",
            {"food_score": -1, "service_score": 1, "env_score": 1, "price_score": None, "wait_score": None},
            "肉品退冰不完全且湯頭濃郁度不穩定",
        ),
    ],
}

# 明確 1～3 顆星負評庫（依五大維度分類）
NEGATIVE_TEMPLATES: dict[str, list[tuple[str, dict[str, int | None], str]]] = {
    "wait_score": [
        (
            "現場取號說等四十分鐘，結果實際等了將近兩小時完全沒人說明進度，入座後加點菜又漏單。",
            {"food_score": None, "service_score": -1, "env_score": None, "price_score": None, "wait_score": -1},
            "候位預估嚴重失準且尖峰出餐漏單",
        ),
        (
            "點完餐快半小時湯底才送上來，後面加點的肉盤催了三次才出現，整頓飯都在空等。",
            {"food_score": None, "service_score": None, "env_score": None, "price_score": None, "wait_score": -1},
            "湯底與加點菜色出餐延遲嚴重",
        ),
    ],
    "service_score": [
        (
            "現場外場明顯忙不過來，加湯要自己喊好幾次，店員口氣也變得不耐煩，完全不像以往水準。",
            {"food_score": None, "service_score": -1, "env_score": None, "price_score": None, "wait_score": None},
            "外場人手不足造成服務態度與加湯效率惡化",
        ),
        (
            "反映送錯餐點結果店員直接把盤子收走連一句不好意思都沒說，服務品質退步太多。",
            {"food_score": None, "service_score": -1, "env_score": None, "price_score": None, "wait_score": None},
            "送錯餐客訴處理消極且缺乏致歉",
        ),
    ],
    "env_score": [
        (
            "桌子表面摸起來黏黏的沒擦乾淨，洗手間地板積水也沒人整理，整體衛生觀感很差。",
            {"food_score": None, "service_score": None, "env_score": -1, "price_score": None, "wait_score": None},
            "桌面清潔不確實且洗手間衛生維護不佳",
        ),
        (
            "座位走道堆放回收餐車，油煙味非常重，還看到小飛蟲在醬料台附近飛，急需加強清潔。",
            {"food_score": None, "service_score": None, "env_score": -1, "price_score": None, "wait_score": None},
            "醬料台衛生疑慮與走道動線雜亂",
        ),
    ],
    "price_score": [
        (
            "一盤肉少少幾片就要四百多塊，加上湯底與服務費人均快一千五卻吃不飽，CP 值太低。",
            {"food_score": 0, "service_score": None, "env_score": None, "price_score": -1, "wait_score": None},
            "餐點份量偏少與高單價落差過大",
        ),
    ],
    "food_score": [
        (
            "麻辣湯底今天喝起來死鹹又不香，蝦滑吃起來粉感很重，食材新鮮度明顯下降。",
            {"food_score": -1, "service_score": None, "env_score": None, "price_score": None, "wait_score": None},
            "湯底調味過鹹且食材新鮮度不穩",
        ),
    ],
}


def _pick_branch_profile(store: StoreInfo) -> dict[str, Any]:
    """依據分店設定不同的模擬情境參數，以完整呈現預警與去灌水案例。"""
    # 預設正常分店參數
    profile: dict[str, Any] = {
        "n_reviews": 62 if store.brand == PRIMARY_BRAND else 58,
        "incentivized_rate": 0.24 if store.brand == PRIMARY_BRAND else 0.04,
        "base_neg_rate": 0.09 if store.brand == PRIMARY_BRAND else 0.10,
        "recent_spike_days": 0,
        "recent_neg_rate": 0.09,
        "spike_dims": [],
        "dim_weights": {
            "food_score": 0.20,
            "service_score": 0.20,
            "env_score": 0.20,
            "price_score": 0.20,
            "wait_score": 0.20,
        },
    }

    # 競品青花驕：價格較容易被提及，環境與餐點偏強
    if store.brand == COMPETITOR_BRAND:
        profile["dim_weights"] = {
            "food_score": 0.12,
            "service_score": 0.18,
            "env_score": 0.10,
            "price_score": 0.42,
            "wait_score": 0.18,
        }

    # 主力紅燈案例：台南南紡店近 21 天出現候位與服務負評飆升（含大量 4 星隱性負評）
    if store.branch == "台南南紡店":
        profile.update(
            {
                "n_reviews": 96,
                "incentivized_rate": 0.26,
                "base_neg_rate": 0.08,
                "recent_spike_days": 21,
                "recent_neg_rate": 0.62,
                "spike_dims": ["wait_score", "service_score"],
            }
        )
    # 黃燈注意案例：新北板橋大遠百店近 14 天環境清潔負評溫和上升
    elif store.branch == "新北板橋大遠百店":
        profile.update(
            {
                "n_reviews": 84,
                "incentivized_rate": 0.22,
                "base_neg_rate": 0.08,
                "recent_spike_days": 14,
                "recent_neg_rate": 0.34,
                "spike_dims": ["env_score"],
            }
        )
    # 高灌水落差案例：台中大遠百店存在大量換贈品五星評論
    elif store.branch == "台中大遠百店":
        profile.update(
            {
                "n_reviews": 78,
                "incentivized_rate": 0.40,
                "base_neg_rate": 0.16,
                "recent_neg_rate": 0.16,
            }
        )

    return profile


def _generate_single_review(
    rng: random.Random,
    store: StoreInfo,
    review_id: str,
    review_date: date,
    is_in_spike_window: bool,
    profile: dict[str, Any],
) -> dict[str, Any]:
    """產生單筆同時具備原始欄位與 AI 標註欄位的模擬評論。"""
    neg_prob = profile["recent_neg_rate"] if is_in_spike_window else profile["base_neg_rate"]
    incentivized_prob = profile["incentivized_rate"]

    roll = rng.random()

    # 1. 灌水五星好評
    if roll < incentivized_prob and not (is_in_spike_window and rng.random() < 0.65):
        templates = (
            HDL_INCENTIVIZED_TEMPLATES
            if store.brand == PRIMARY_BRAND
            else QHJ_INCENTIVIZED_TEMPLATES
        )
        text = rng.choice(templates)
        return {
            "review_id": review_id,
            "brand": store.brand,
            "branch": store.branch,
            "date": review_date.isoformat(),
            "rating": 5,
            "text": text,
            "is_incentivized": True,
            "is_hidden_neg": False,
            "food_score": np.nan,
            "service_score": 1,
            "env_score": np.nan,
            "price_score": np.nan,
            "wait_score": np.nan,
            "pain_point": "",
        }

    # 2. 負面體驗（拆分為「4 顆星隱性負評」與「1～3 顆星顯性負評」）
    if roll < incentivized_prob + neg_prob:
        if is_in_spike_window and profile["spike_dims"]:
            target_dim = rng.choice(profile["spike_dims"])
        else:
            dims = list(profile["dim_weights"].keys())
            weights = list(profile["dim_weights"].values())
            target_dim = rng.choices(dims, weights=weights, k=1)[0]

        # 模擬約 48% 負面回饋藏在 4 顆星隱性負評中，以突顯系統挖掘價值
        is_hidden = rng.random() < 0.48
        if is_hidden and target_dim in HIDDEN_NEG_TEMPLATES:
            text, scores, pain_point = rng.choice(HIDDEN_NEG_TEMPLATES[target_dim])
            rating = 4
            is_hidden_neg = True
        else:
            text, scores, pain_point = rng.choice(NEGATIVE_TEMPLATES[target_dim])
            rating = rng.choices([1, 2, 3], weights=[0.20, 0.35, 0.45], k=1)[0]
            is_hidden_neg = False

        record: dict[str, Any] = {
            "review_id": review_id,
            "brand": store.brand,
            "branch": store.branch,
            "date": review_date.isoformat(),
            "rating": rating,
            "text": text,
            "is_incentivized": False,
            "is_hidden_neg": is_hidden_neg,
            "pain_point": pain_point,
        }
        for col in SCORE_COLUMNS:
            val = scores.get(col)
            record[col] = np.nan if val is None else val
        return record

    # 3. 實質正向評價
    text, scores = rng.choice(POSITIVE_TEMPLATES[store.brand])
    rating = rng.choices([4, 5], weights=[0.28, 0.72], k=1)[0]
    record = {
        "review_id": review_id,
        "brand": store.brand,
        "branch": store.branch,
        "date": review_date.isoformat(),
        "rating": rating,
        "text": text,
        "is_incentivized": False,
        "is_hidden_neg": False,
        "pain_point": "",
    }
    for col in SCORE_COLUMNS:
        val = scores.get(col)
        record[col] = np.nan if val is None else val
    return record


def _build_dirty_raw_df(clean_df: pd.DataFrame, rng: random.Random) -> pd.DataFrame:
    """基於乾淨評論刻意混入多種類型髒資料，以完整測試 etl_cleaner.py 清洗能力。"""
    raw_df = clean_df[["review_id", "brand", "branch", "date", "rating", "text"]].copy()

    # 隨機將部分日期改寫為常見外部爬蟲格式（ISO 時間戳、斜線、點號）
    date_indices = rng.sample(range(len(raw_df)), k=min(80, len(raw_df)))
    for idx_pos, row_idx in enumerate(date_indices):
        iso_date = str(raw_df.at[row_idx, "date"])
        if idx_pos % 3 == 0:
            raw_df.at[row_idx, "date"] = f"{iso_date}T13:45:00Z"
        elif idx_pos % 3 == 1:
            raw_df.at[row_idx, "date"] = iso_date.replace("-", "/")
        else:
            raw_df.at[row_idx, "date"] = iso_date.replace("-", ".")

    # 刻意注入重複 ID、空留言、<5 字短評、不合法日期與異常星等
    dirty_rows: list[dict[str, Any]] = [
        # 重複列（應被去重）
        raw_df.iloc[0].to_dict(),
        raw_df.iloc[1].to_dict(),
        raw_df.iloc[2].to_dict(),
        # 空值與純空白留言（應被濾除）
        {"review_id": "DIRTY_001", "brand": "海底撈", "branch": "台南南紡店", "date": "2026-11-20", "rating": 5, "text": None},
        {"review_id": "DIRTY_002", "brand": "海底撈", "branch": "台北信義ATT店", "date": "2026-11-21", "rating": 4, "text": ""},
        {"review_id": "DIRTY_003", "brand": "青花驕", "branch": "台北中山北店", "date": "2026-11-22", "rating": 5, "text": "    "},
        # 少於 5 字之無效短評（應被濾除）
        {"review_id": "DIRTY_004", "brand": "海底撈", "branch": "台中大遠百店", "date": "2026-11-23", "rating": 5, "text": "讚"},
        {"review_id": "DIRTY_005", "brand": "海底撈", "branch": "高雄漢神巨蛋店", "date": "2026-11-24", "rating": 5, "text": "好吃推"},
        {"review_id": "DIRTY_006", "brand": "青花驕", "branch": "台中公益店", "date": "2026-11-25", "rating": 4, "text": "  不錯喔  "},
        # 無法解析之無效日期（應被濾除）
        {"review_id": "DIRTY_007", "brand": "海底撈", "branch": "台南南紡店", "date": "invalid-date", "rating": 3, "text": "這是一則日期完全錯誤的測試留言"},
        {"review_id": "DIRTY_008", "brand": "海底撈", "branch": "台北京站店", "date": "", "rating": 4, "text": "這是一則缺少日期欄位的測試留言"},
        # 超出 1~5 範圍之非法星等（應被濾除）
        {"review_id": "DIRTY_009", "brand": "海底撈", "branch": "新竹大遠百店", "date": "2026-11-26", "rating": 0, "text": "星等為零的異常爬蟲資料應該被排除"},
        {"review_id": "DIRTY_010", "brand": "青花驕", "branch": "高雄裕誠店", "date": "2026-11-27", "rating": 6, "text": "星等為六的異常爬蟲資料應該被排除"},
    ]

    dirty_df = pd.DataFrame(dirty_rows)
    combined = pd.concat([raw_df, dirty_df], ignore_index=True)
    return combined


def _select_sample30(full_analyzed_df: pd.DataFrame) -> pd.DataFrame:
    """從完整模擬分析檔中精選 30 筆多樣化樣本，分發全組同步開發。"""
    selected_parts: list[pd.DataFrame] = [
        # 1. 台南南紡店近期隱性負評（6 筆）
        full_analyzed_df[
            (full_analyzed_df["branch"] == "台南南紡店") & (full_analyzed_df["is_hidden_neg"])
        ].tail(6),
        # 2. 海底撈灌水五星好評（6 筆）
        full_analyzed_df[
            (full_analyzed_df["brand"] == PRIMARY_BRAND) & (full_analyzed_df["is_incentivized"])
        ].head(6),
        # 3. 顯性低星等負評（6 筆）
        full_analyzed_df[full_analyzed_df["rating"] <= 3].head(6),
        # 4. 青花驕競品代表評論（6 筆，涵蓋北中南三店）
        full_analyzed_df[full_analyzed_df["brand"] == COMPETITOR_BRAND]
        .groupby("branch", group_keys=False)
        .head(2),
        # 5. 海底撈正常正向評價（6 筆）
        full_analyzed_df[
            (full_analyzed_df["brand"] == PRIMARY_BRAND)
            & (~full_analyzed_df["is_incentivized"])
            & (~full_analyzed_df["is_hidden_neg"])
            & (full_analyzed_df["rating"] >= 4)
        ].head(6),
    ]

    sample_df = (
        pd.concat(selected_parts, ignore_index=True)
        .drop_duplicates(subset=["review_id"])
        .head(30)
        .reset_index(drop=True)
    )

    # 若去重後不足 30 筆，自動補齊剩餘不重複列
    if len(sample_df) < 30:
        existing_ids = set(sample_df["review_id"])
        supplement = full_analyzed_df[~full_analyzed_df["review_id"].isin(existing_ids)].head(
            30 - len(sample_df)
        )
        sample_df = pd.concat([sample_df, supplement], ignore_index=True)

    return sample_df[REVIEWS_ANALYZED_COLUMNS]


def generate_mock_datasets(
    seed: int = 42,
    end_date: date = DEFAULT_END_DATE,
    lookback_days: int = 180,
) -> dict[str, Path]:
    """產生第一階段所有標準模擬資料與分店基本資料檔。

    回傳各產出檔案路徑之字典，供呼叫端與測試腳本驗證。
    """
    ensure_directories()
    rng = random.Random(seed)

    # 1. 產出 stores_meta.csv
    stores_df = build_stores_meta_df()
    stores_df.to_csv(STORES_META_PATH, index=False, encoding="utf-8-sig")

    # 2. 產生各分店跨 180 天的模擬評論
    all_records: list[dict[str, Any]] = []
    for store in STORE_CATALOG:
        profile = _pick_branch_profile(store)
        n_reviews = profile["n_reviews"]
        spike_days = profile["recent_spike_days"]

        # 確保近期 14 天有足夠樣本（至少 10～24 則）供 SPC 防呆檢定（>=5）生效
        recent_count = 24 if spike_days > 0 else 10
        history_count = max(n_reviews - recent_count, 20)

        review_dates: list[date] = []
        for _ in range(history_count):
            offset = rng.randint(max(spike_days, 14) + 1, lookback_days)
            review_dates.append(end_date - timedelta(days=offset))
        for _ in range(recent_count):
            window = max(spike_days, 14)
            offset = rng.randint(0, window - 1)
            review_dates.append(end_date - timedelta(days=offset))

        review_dates.sort()

        for seq, r_date in enumerate(review_dates, start=1):
            review_id = f"{store.code}_{seq:04d}"
            in_spike = spike_days > 0 and (end_date - r_date).days < spike_days
            record = _generate_single_review(
                rng=rng,
                store=store,
                review_id=review_id,
                review_date=r_date,
                is_in_spike_window=in_spike,
                profile=profile,
            )
            all_records.append(record)

    full_analyzed_df = pd.DataFrame(all_records, columns=REVIEWS_ANALYZED_COLUMNS)
    # 將五大分數欄位保持為可含空值的整數型別（Int64），輸出 CSV 時不出現 .0
    for col in SCORE_COLUMNS:
        full_analyzed_df[col] = full_analyzed_df[col].astype("Int64")

    full_analyzed_df = full_analyzed_df.sort_values(
        by=["date", "review_id"], ascending=[True, True]
    ).reset_index(drop=True)

    # 3. 輸出完整模擬分析檔與 30 筆精簡檔
    full_analyzed_df.to_csv(MOCK_ANALYZED_FULL_PATH, index=False, encoding="utf-8-sig")

    sample30_df = _select_sample30(full_analyzed_df)
    sample30_df.to_csv(MOCK_SAMPLE30_PATH, index=False, encoding="utf-8-sig")

    # 4. 輸出含髒資料的模擬原始評論檔，供 etl_cleaner.py 實測
    raw_mock_df = _build_dirty_raw_df(full_analyzed_df, rng)
    raw_mock_df.to_csv(MOCK_RAW_REVIEWS_PATH, index=False, encoding="utf-8-sig")

    return {
        "stores_meta": STORES_META_PATH,
        "raw_mock": MOCK_RAW_REVIEWS_PATH,
        "sample30": MOCK_SAMPLE30_PATH,
        "analyzed_full_mock": MOCK_ANALYZED_FULL_PATH,
    }


def main() -> None:
    """命令列執行入口。"""
    parser = argparse.ArgumentParser(description="產生第一階段模擬評論與分店資料")
    parser.add_argument("--seed", type=int, default=42, help="隨機種子（預設 42）")
    args = parser.parse_args()

    outputs = generate_mock_datasets(seed=args.seed)
    print("模擬資料產生完成：")
    for name, path in outputs.items():
        print(f"  - {name}: {path}")


if __name__ == "__main__":
    main()
