"""批次推論斷點續傳模組（後端 B）。

採用附加寫入（Append-only）之 JSONL 檔案保存每一批次已完成的語意分析結果，
確保在執行約 2,000～2,300 則評論全量分析時，即使發生網路斷線、API 限流或手動中斷，
重新執行即可自動跳過已完成的 review_id，避免重複消耗 API 額度或產生重複資料列。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


class CheckpointStore:
    """以 JSONL 格式管理批次語意分析之斷點紀錄。"""

    def __init__(self, checkpoint_path: Path) -> None:
        self.checkpoint_path = Path(checkpoint_path)

    def load_completed(self) -> dict[str, dict[str, Any]]:
        """讀取既有斷點紀錄，回傳 {review_id: 分析結果字典}。

        若最後一行因異常中斷而殘缺，會自動安全忽略該殘缺行並於下次續跑重算。
        """
        completed: dict[str, dict[str, Any]] = {}
        if not self.checkpoint_path.exists():
            return completed

        with self.checkpoint_path.open("r", encoding="utf-8") as file_obj:
            for line in file_obj:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    record = json.loads(stripped)
                except json.JSONDecodeError:
                    # 忽略因程序異常終止產生的殘缺行，待續跑時自動補齊
                    continue
                review_id = record.get("review_id")
                if review_id:
                    completed[str(review_id)] = record

        return completed

    def append_batch(self, records: list[dict[str, Any]]) -> None:
        """將單一批次分析完成的結果即時附加寫入並同步至磁碟。"""
        if not records:
            return

        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        with self.checkpoint_path.open("a", encoding="utf-8") as file_obj:
            for record in records:
                file_obj.write(json.dumps(record, ensure_ascii=False) + "\n")
            file_obj.flush()
            os.fsync(file_obj.fileno())

    def clear(self) -> None:
        """清除既有斷點檔（用於指定重新全量跑批）。"""
        if self.checkpoint_path.exists():
            self.checkpoint_path.unlink()
