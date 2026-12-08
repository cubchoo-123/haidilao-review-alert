"""專案共用設定模組。

集中管理專案路徑、資料欄位規格（Data Schema）、五大服務維度定義與 SPC 預設參數，
確保後端 A～D 與 UI 前端在平行開發時維持一致的標準介面。
"""

from pathlib import Path

# 專案根目錄與主要資料夾路徑
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
DATA_DIR: Path = PROJECT_ROOT / "data"
RAW_DATA_DIR: Path = DATA_DIR / "raw"
MOCK_DATA_DIR: Path = DATA_DIR / "mock"
PROCESSED_DATA_DIR: Path = DATA_DIR / "processed"
OUTPUTS_DATA_DIR: Path = DATA_DIR / "outputs"

# 標準化交接檔案路徑（對應 SPEC.md 第 2 節）
STORES_META_PATH: Path = PROCESSED_DATA_DIR / "stores_meta.csv"
REVIEWS_CLEAN_PATH: Path = PROCESSED_DATA_DIR / "reviews_clean.csv"
REVIEWS_ANALYZED_PATH: Path = PROCESSED_DATA_DIR / "reviews_analyzed.csv"
LLM_CHECKPOINT_PATH: Path = PROCESSED_DATA_DIR / ".llm_checkpoint.jsonl"
BRANCH_STATUS_PATH: Path = OUTPUTS_DATA_DIR / "branch_status.json"
BACKTEST_DATA_PATH: Path = OUTPUTS_DATA_DIR / "backtest_data.csv"
BLIND_TEST_SAMPLE_PATH: Path = OUTPUTS_DATA_DIR / "blind_test_sample.csv"

# 第二階段 LLM 引擎預設參數
DEFAULT_GEMINI_MODEL: str = "gemini-2.5-flash"
DEFAULT_LLM_BATCH_SIZE: int = 20

# 第一階段模擬資料檔案路徑
MOCK_RAW_REVIEWS_PATH: Path = MOCK_DATA_DIR / "reviews_raw_mock.csv"
MOCK_SAMPLE30_PATH: Path = MOCK_DATA_DIR / "reviews_analyzed_sample30.csv"
MOCK_ANALYZED_FULL_PATH: Path = MOCK_DATA_DIR / "reviews_analyzed_full_mock.csv"

# 品牌名稱常數
PRIMARY_BRAND: str = "海底撈"
COMPETITOR_BRAND: str = "青花驕"
VALID_BRANDS: tuple[str, ...] = (PRIMARY_BRAND, COMPETITOR_BRAND)
VALID_REGIONS: tuple[str, ...] = ("北", "中", "南")

# 資料表標準欄位順序
STORES_META_COLUMNS: list[str] = [
    "brand",
    "branch",
    "region",
    "lat",
    "lon",
]

REVIEWS_CLEAN_COLUMNS: list[str] = [
    "review_id",
    "brand",
    "branch",
    "date",
    "rating",
    "text",
]

SCORE_COLUMNS: list[str] = [
    "food_score",
    "service_score",
    "env_score",
    "price_score",
    "wait_score",
]

REVIEWS_ANALYZED_COLUMNS: list[str] = (
    REVIEWS_CLEAN_COLUMNS
    + ["is_incentivized", "is_hidden_neg"]
    + SCORE_COLUMNS
    + ["pain_point"]
)

# 五大服務維度對應中文名稱
DIMENSION_LABELS: dict[str, str] = {
    "food_score": "餐點品質",
    "service_score": "服務態度",
    "env_score": "環境衛生",
    "price_score": "價格性價比",
    "wait_score": "出餐與候位",
}

# 資料清洗與驗證常數
MIN_REVIEW_TEXT_LENGTH: int = 5
VALID_RATING_MIN: int = 1
VALID_RATING_MAX: int = 5
VALID_SCORE_VALUES: set[int] = {-1, 0, 1}

# SPC 統計預警與備案預設門檻（對應 SPEC.md 第 3 節）
DEFAULT_ROLLING_DAYS: int = 14
DEFAULT_YELLOW_SIGMA: float = 1.5
DEFAULT_RED_SIGMA: float = 2.0
MIN_DIMENSION_SAMPLE_SIZE: int = 5
FALLBACK_INCREASE_THRESHOLD: float = 0.12  # 較歷史基準上升超過 12%（10%~15% 區間）
FALLBACK_ABSOLUTE_THRESHOLD: float = 0.25  # 單一維度負評率絕對值突破 25%


def ensure_directories() -> None:
    """確保所有資料交接目錄皆已建立。"""
    for directory in (
        RAW_DATA_DIR,
        MOCK_DATA_DIR,
        PROCESSED_DATA_DIR,
        OUTPUTS_DATA_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)
