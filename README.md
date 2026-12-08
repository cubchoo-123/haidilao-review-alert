# 連鎖餐飲 Google Maps 評論自動化輿情與商譽預警系統

本專案為 **115-1 商管程式設計（Programming for Business Computing）** 期末專案，針對連鎖餐飲總部建置「**總部全台監控為主（海底撈全台 15 店，70%）＋外部競品對標為輔（青花驕北／中／南 3 指標店，30%）**」的自動化輿情與商譽預警系統。

---

## 專案分階段模組架構

```text
商管報告/
├── GEMINI.md                     # 專案開發規範
├── SPEC.md                       # 系統需求規格書
├── requirements.txt              # Python 套件清單
├── pyproject.toml                # Pytest 測試路徑設定
├── .env.example                  # API Key 與 Gmail App Password 範本
├── app.py                        # 【UI 入口】Streamlit 互動決策儀表板主程式
├── src/config.py                 # 【共用設定】標準化檔案路徑、欄位規格與預設門檻
├── data/                         # 【標準交接資料】raw / mock / processed / outputs
├── 第一階段/                      # 【後端 A】分店目錄、模擬資料生成、ETL 清洗與驗證器
├── 第二階段/                      # 【後端 B】Gemini Structured Outputs、斷點續傳與盲測準確率
├── 第三階段/                      # 【後端 C + D】SPC 動態閾值、歷史回測、自動寄信與查詢 API
└── 第四階段/                      # 【UI 前端】樣式、側邊欄、三大決策分頁與整合測試
```

---

## 快速開始（一鍵跑通四階段）

```bash
# 1. 安裝環境套件（專案已建置 .venv）
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. 第一階段：產生分店資料與模擬評論，執行 ETL 清洗
.venv/bin/python -m 第一階段.mock_generator
.venv/bin/python -m 第一階段.etl_cleaner

# 3. 第二階段：執行語意分析（無 API Key 可用 mock 模式；填入 .env 後改 --mode gemini）
.venv/bin/python -m 第二階段.llm_analyzer --mode mock --reset-checkpoint
.venv/bin/python -m 第二階段.accuracy_evaluator export --size 60

# 4. 第三階段：執行 SPC 動態預警與歷史回測
.venv/bin/python -m 第三階段.alert_engine

# 5. 第四階段：啟動 Streamlit 互動決策儀表板
.venv/bin/streamlit run app.py
```

## 替換真實 Google Maps 評論資料步驟
1. 將 Apify / Outscraper 匯出的原始評論檔（`.csv` / `.xlsx` / `.json`）放入 `data/raw/`。
2. 執行清洗：`.venv/bin/python -m 第一階段.etl_cleaner --input data/raw/<你的檔名>.csv`。
3. 複製 `.env.example` 為 `.env`，填入 `GEMINI_API_KEY`（及選填 Gmail App Password）。
4. 執行全量語意分析：`.venv/bin/python -m 第二階段.llm_analyzer --mode gemini --batch-size 20 --reset-checkpoint`。
5. 重新計算預警並啟動儀表板：`.venv/bin/python -m 第三階段.alert_engine && .venv/bin/streamlit run app.py`。

## 全系統自動化驗收測試
```bash
.venv/bin/pytest -v
```
