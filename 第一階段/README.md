# 第一階段：資料規格定案、模擬資料與 ETL 清洗（後端 A）

## 模組清單
* `store_catalog.py`：海底撈全台 15 間分店與青花驕北／中／南 3 間指標店座標清單。
* `mock_generator.py`：產生 `stores_meta.csv`、含髒資料模擬原始檔、30 筆精簡分析檔與完整模擬分析檔。
* `etl_cleaner.py`：支援 Apify / Outscraper 欄位映射、空值與 `<5` 字過濾、日期標準化（`YYYY-MM-DD`）與去重。
* `validators.py`：三張標準交接表（`stores_meta`、`reviews_clean`、`reviews_analyzed`）嚴格規格驗證器。
* `test_phase1_etl.py`：第一階段自動化驗收測試。

## 常用執行指令
```bash
# 1. 產生分店清單與模擬資料
.venv/bin/python -m 第一階段.mock_generator

# 2. 執行評論清洗（可透過 --input 指定真實 Apify/Outscraper 匯出檔）
.venv/bin/python -m 第一階段.etl_cleaner

# 3. 執行第一階段自動化驗收測試
.venv/bin/pytest 第一階段/test_phase1_etl.py -v
```
