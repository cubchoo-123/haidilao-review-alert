"""全台分店基本資料目錄模組（後端 A）。

維護海底撈全台 15 間分店與青花驕北、中、南 3 間指標競品之標準化基本資訊，
包含品牌、分店名稱、區域分類、經緯度座標與評論識別碼前綴。
"""

from dataclasses import dataclass

import pandas as pd

from src.config import STORES_META_COLUMNS


@dataclass(frozen=True)
class StoreInfo:
    """單一分店靜態基本資料結構。"""

    brand: str
    branch: str
    region: str
    lat: float
    lon: float
    code: str


# 海底撈全台 15 間分店 ＋ 青花驕北、中、南各 1 間指標競品（共 18 間）
STORE_CATALOG: tuple[StoreInfo, ...] = (
    # --- 海底撈：北部 7 間 ---
    StoreInfo("海底撈", "台北信義ATT店", "北", 25.0355, 121.5662, "HDL_TP1"),
    StoreInfo("海底撈", "台北慶城店", "北", 25.0528, 121.5446, "HDL_TP2"),
    StoreInfo("海底撈", "台北京站店", "北", 25.0493, 121.5171, "HDL_TP3"),
    StoreInfo("海底撈", "台北西門店", "北", 25.0422, 121.5082, "HDL_TP4"),
    StoreInfo("海底撈", "新北板橋大遠百店", "北", 25.0135, 121.4670, "HDL_NT1"),
    StoreInfo("海底撈", "桃園統領店", "北", 24.9905, 121.3133, "HDL_TY1"),
    StoreInfo("海底撈", "新竹大遠百店", "北", 24.8021, 120.9648, "HDL_HC1"),
    # --- 海底撈：中部 4 間 ---
    StoreInfo("海底撈", "台中大遠百店", "中", 24.1645, 120.6448, "HDL_TC1"),
    StoreInfo("海底撈", "台中中友店", "中", 24.1518, 120.6848, "HDL_TC2"),
    StoreInfo("海底撈", "台中廣三SOGO店", "中", 24.1553, 120.6621, "HDL_TC3"),
    StoreInfo("海底撈", "台中LaLaport店", "中", 24.1342, 120.6915, "HDL_TC4"),
    # --- 海底撈：南部 4 間 ---
    StoreInfo("海底撈", "台南Focus店", "南", 22.9956, 120.2098, "HDL_TN1"),
    StoreInfo("海底撈", "台南南紡店", "南", 22.9912, 120.2335, "HDL_TN2"),
    StoreInfo("海底撈", "高雄漢神巨蛋店", "南", 22.6695, 120.3025, "HDL_KH1"),
    StoreInfo("海底撈", "高雄大遠百店", "南", 22.6131, 120.3042, "HDL_KH2"),
    # --- 青花驕：北、中、南指標競品 3 間 ---
    StoreInfo("青花驕", "台北中山北店", "北", 25.0522, 121.5226, "QHJ_TP1"),
    StoreInfo("青花驕", "台中公益店", "中", 24.1506, 120.6459, "QHJ_TC1"),
    StoreInfo("青花驕", "高雄裕誠店", "南", 22.6634, 120.3046, "QHJ_KH1"),
)


def build_stores_meta_df() -> pd.DataFrame:
    """將靜態分店清單轉換為符合 SPEC.md 規格之 DataFrame。"""
    records = [
        {
            "brand": store.brand,
            "branch": store.branch,
            "region": store.region,
            "lat": store.lat,
            "lon": store.lon,
        }
        for store in STORE_CATALOG
    ]
    return pd.DataFrame(records, columns=STORES_META_COLUMNS)


def get_branch_code_map() -> dict[tuple[str, str], str]:
    """回傳 (brand, branch) 對應識別碼前綴之對照表。"""
    return {(store.brand, store.branch): store.code for store in STORE_CATALOG}
