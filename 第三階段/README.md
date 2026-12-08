# 第三階段：SPC 統計預警、歷史回測與自動推播 API（後端 C ＋ 後端 D）

## 模組清單
* `spc_calculator.py`（後端 C）：SPC 動態閾值（$\mu + 1.5\sigma$ 黃燈／$\mu + 2.0\sigma$ 紅燈）、小樣本防呆（$\ge 5$ 則）與固定比例備案邏輯。
* `alert_engine.py`（後端 C）：去灌水真實星等對比、逐週無洩漏歷史回測、提早預警週數量化、海底撈 vs. 青花驕競品基準線計算，輸出 `branch_status.json` 與 `backtest_data.csv`。
* `summary_generator.py`（後端 D）：呼叫 Gemini API（或離線商管範本降級）生成單店本週改善建議摘要，內建快取。
* `email_notifier.py`（後端 D）：以 Python 內建 `smtplib`（Gmail App Password + TLS）寄送紅燈商譽預警信，內建安全 Dry-Run 預覽模式。
* `notifier_api.py`（後端 D）：封裝標準化查詢與推播介面，供第四階段 UI 前端直接呼叫。
* `test_phase3_alert.py`：第三階段自動化驗收測試。

## 常用執行指令
```bash
# 1. 執行 SPC 預警與全分店歷史回測（產出 branch_status.json 與 backtest_data.csv）
.venv/bin/python -m 第三階段.alert_engine

# 2. 切換 30 天滑動視窗或固定比例備案模式試算
.venv/bin/python -m 第三階段.alert_engine --rolling-days 30 --mode fallback

# 3. 執行第三階段自動化驗收測試
.venv/bin/pytest 第三階段/test_phase3_alert.py -v
```
