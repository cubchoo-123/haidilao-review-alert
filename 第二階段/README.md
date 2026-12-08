# 第二階段：AI 語意分析與去灌水引擎（後端 B）

## 模組清單
* `schemas.py`：Pydantic Structured Outputs Schema 與商業邏輯防呆規則。
* `prompts.py`：繁體中文系統提示詞（涵蓋去灌水規則、4 顆星隱性負評判定、五大維度評分與核心痛點摘要）。
* `checkpoint.py`：JSONL 斷點續傳儲存器（中斷續跑不重花額度、不重複寫入）。
* `llm_analyzer.py`：批次語意分析主引擎（支援真實 Gemini Flash API 與離線 `mock` 模式、指數退避重試）。
* `accuracy_evaluator.py`：分層隨機抽樣 50～100 則人工盲測表匯出與 Accuracy 準確率自動計算工具。
* `test_phase2_llm.py`：第二階段自動化驗收測試。

## 常用執行指令
```bash
# 1. 離線模擬模式跑通全量語意分析管線（無需 API Key）
.venv/bin/python -m 第二階段.llm_analyzer --mode mock --reset-checkpoint

# 2. 填入 .env 的 GEMINI_API_KEY 後，先試跑 30 筆真實 Gemini Flash API
.venv/bin/python -m 第二階段.llm_analyzer --mode gemini --limit 30 --batch-size 15

# 3. 全量跑批（內建斷點續傳，中斷後重跑同一指令即可無痛續跑）
.venv/bin/python -m 第二階段.llm_analyzer --mode gemini --batch-size 20

# 4. 匯出 60 則人工盲測抽樣表（供組員盲測）
.venv/bin/python -m 第二階段.accuracy_evaluator export --size 60

# 5. 組員完成人工標註後計算 AI 準確率（Accuracy）
.venv/bin/python -m 第二階段.accuracy_evaluator evaluate --annotated data/outputs/blind_test_sample.csv

# 6. 執行第二階段自動化驗收測試
.venv/bin/pytest 第二階段/test_phase2_llm.py -v
```
