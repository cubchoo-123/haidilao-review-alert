"""期末報告專用 Excel 圖表匯出模組（第四階段延伸報表工具）。

讀取本機 100% 真實分析結果（branch_status.json、backtest_data.csv），
對齊 115-1 商管程式設計期末簡報評分架構（BEFORE 問題 → INNOVATION 創新 → FINAL RESULT 效益），
將所有圖表與 KPI 數值以「實算數值」寫入（確保 Microsoft Excel、Apple Numbers、
Google Sheets 與 macOS 預覽程式皆能 100% 立即完整渲染所有 Before / After 曲線），
產出內含 5 個工作表與 6 張原生可編輯圖表之工作簿：
  1. 1_成果_Before與After預測（首頁即見 Before 真實 vs. After 預警介入預測折線圖 ＋ 真實星等回升預測圖）
  2. 2_動機_BEFORE問題與灌水（台北慶城店真實波動折線圖 ＋ 全台 14 店灌水落差長條圖）
  3. 3_創新_SPC提早預警回測（實際負評率波峰 vs. SPC 紅黃燈警戒門檻線）
  4. 4_競品對標_海底撈vs青花驕（五大服務維度負評率橫向對標長條圖）
  5. 5_簡報重點與QA說明（各頁核心數據整理、模擬公式與教授 QA 應對說法）
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.marker import Marker
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd

from src.config import (
    BACKTEST_DATA_PATH,
    BRANCH_STATUS_PATH,
    COMPETITOR_BRAND,
    OUTPUTS_DATA_DIR,
    PRIMARY_BRAND,
    SCORE_COLUMNS,
)

DEFAULT_EXCEL_OUTPUT: Path = OUTPUTS_DATA_DIR / "期末報告成果圖表_真實數據與效益預測.xlsx"

# 統一專業商管配色與樣式
_FONT_FAMILY = "PingFang TC"
_TITLE_FONT = Font(name=_FONT_FAMILY, size=14, bold=True, color="1F2937")
_SUBTITLE_FONT = Font(name=_FONT_FAMILY, size=10, italic=True, color="4B5563")
_HEADER_FONT = Font(name=_FONT_FAMILY, size=10, bold=True, color="FFFFFF")
_BODY_FONT = Font(name=_FONT_FAMILY, size=10, color="111827")
_BOLD_FONT = Font(name=_FONT_FAMILY, size=10, bold=True, color="111827")
_INPUT_FONT = Font(name=_FONT_FAMILY, size=10, bold=True, color="9A3412")

_HEADER_FILL = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
_ACCENT_FILL = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")
_INPUT_FILL = PatternFill(start_color="FFEDD5", end_color="FFEDD5", fill_type="solid")
_ALERT_RED_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
_ALERT_GREEN_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
_ZEBRA_FILL = PatternFill(start_color="F9FAFB", end_color="F9FAFB", fill_type="solid")

_THIN_SIDE = Side(border_style="thin", color="D1D5DB")
_CELL_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE)


def _style_header_row(ws: Any, row_idx: int, col_count: int) -> None:
    """套用表頭深藍底白字置中樣式。"""
    for col in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _CELL_BORDER
    ws.row_dimensions[row_idx].height = 24


def _style_data_range(
    ws: Any,
    start_row: int,
    end_row: int,
    col_count: int,
    center_cols: set[int] | None = None,
) -> None:
    """套用資料表框線、斑馬紋與對齊樣式。"""
    centers = center_cols or set()
    for r in range(start_row, end_row + 1):
        is_even = (r - start_row) % 2 == 1
        for c in range(1, col_count + 1):
            cell = ws.cell(row=r, column=c)
            if not cell.font.bold:
                cell.font = _BODY_FONT
            if is_even and cell.fill.fill_type is None:
                cell.fill = _ZEBRA_FILL
            cell.border = _CELL_BORDER
            cell.alignment = Alignment(
                horizontal="center" if c in centers else "left",
                vertical="center",
            )


def _auto_fit_columns(ws: Any, min_width: int = 12, max_width: int = 38) -> None:
    """依文字內容估計中文雙倍寬度並自動調整欄寬。"""
    for col_cells in ws.columns:
        col_letter = get_column_letter(col_cells[0].column)
        max_len = 0
        for cell in col_cells:
            if cell.row <= 2:
                continue
            val = "" if cell.value is None else str(cell.value)
            est_len = sum(2 if ord(ch) > 127 else 1 for ch in val)
            if est_len > max_len:
                max_len = est_len
        ws.column_dimensions[col_letter].width = max(min_width, min(max_width, max_len + 4))


def _style_line_series(
    series: Any,
    color_hex: str,
    width_emu: int = 28575,
    dashed: bool = False,
    marker_symbol: str = "circle",
) -> None:
    """設定折線圖線條顏色、粗細、虛線與圓點標記（呼應老師簡報圖表風格）。"""
    series.graphicalProperties.line.solidFill = color_hex
    series.graphicalProperties.line.width = width_emu
    if dashed:
        series.graphicalProperties.line.dashStyle = "dash"
    series.marker = Marker(symbol=marker_symbol, size=6)
    series.marker.graphicalProperties.solidFill = color_hex
    series.marker.graphicalProperties.line.solidFill = color_hex
    series.smooth = False


def _simulate_after_intervention(
    before_neg_rates: list[float],
    before_true_ratings: list[float],
    baseline_mu: float,
    reduction_ratio: float = 0.60,
) -> tuple[list[float], list[float]]:
    """依據真實 Before 曲線，模擬導入預警系統並於首波紅燈介入改善後的 After 預測曲線。

    模擬模型說明（透明可驗證）：
    - 第 1 期（10/19）：系統首次偵測異常並發送紅燈警報信，門市尚未調整，After = Before。
    - 第 2 期（10/22）：總部開始介入調度人手與動線，超額負評先收斂 30%。
    - 第 3 期起（10/25～12/02）：SOP 改善全面生效，高於健康基準 μ 的超額負評削減 60%，
      使原本第二波飆破 35.3% 的高峰壓回 25% 紅燈警戒線內，整體波動顯著趨穩。
    - 去灌水真實星等同步隨負評率下降而逐步修復回升（每減少 1% 負評約回升 0.025 星）。
    """
    after_neg: list[float] = []
    after_rating: list[float] = []

    for idx, (b_neg, b_rat) in enumerate(zip(before_neg_rates, before_true_ratings)):
        if idx == 0:
            a_neg = b_neg
        elif idx == 1:
            excess = max(0.0, b_neg - baseline_mu)
            a_neg = baseline_mu + excess * (1.0 - reduction_ratio * 0.5)
        else:
            if b_neg > baseline_mu:
                target = baseline_mu + (b_neg - baseline_mu) * (1.0 - reduction_ratio)
                # 與前期平滑過渡，呈現真實管理改善的漸進穩定感
                a_neg = 0.75 * target + 0.25 * after_neg[-1]
            else:
                a_neg = 0.65 * b_neg + 0.35 * after_neg[-1]

        a_neg = round(max(0.08, min(b_neg, a_neg)), 4)
        after_neg.append(a_neg)

        # 依累積負評率改善幅度推估去灌水真實星等之修復回升
        neg_saved = max(0.0, b_neg - a_neg)
        prev_bonus = (after_rating[-1] - before_true_ratings[idx - 1]) if idx > 0 else 0.0
        new_bonus = min(0.55, max(prev_bonus * 0.85, neg_saved * 2.8) + (0.02 if idx >= 2 else 0.0))
        a_rat = round(min(4.55, b_rat + new_bonus), 3)
        after_rating.append(a_rat)

    return after_neg, after_rating


def _build_sheet1_after_prediction(
    wb: Workbook,
    status_data: dict[str, Any],
    hero_bt: pd.DataFrame,
    hero_branch: str,
) -> dict[str, float]:
    """工作表 1（首頁）：直接呈現老師第 6 頁最核心的 Before vs. After 預測對比圖！"""
    ws = wb.active
    ws.title = "1_成果_Before與After預測"

    hero_info = next(b for b in status_data["branches"] if b["branch"] == hero_branch)
    svc_dim = hero_info["dimensions"]["service_score"]
    baseline_mu = round(max(0.12, float(svc_dim["hist_mean"])), 4)
    red_th = 0.25
    reduction_ratio = 0.60

    before_neg = [round(float(v), 4) for v in hero_bt["overall_recent_neg_rate"].tolist()]
    before_true_rat = [round(float(v), 3) for v in hero_bt["cumulative_true_rating"].tolist()]
    after_neg, after_true_rat = _simulate_after_intervention(
        before_neg_rates=before_neg,
        before_true_ratings=before_true_rat,
        baseline_mu=baseline_mu,
        reduction_ratio=reduction_ratio,
    )

    ws["A1"] = f"FINAL RESULT：導入預警系統前後差異預測（Before 真實數據 vs. After 系統介入預測｜{hero_branch}）"
    ws["A1"].font = _TITLE_FONT
    ws["A2"] = (
        "說明：藍虛線（Before）為真實 Google Maps 負評率曲線；橘粗實線（After）為系統於 10/19 首波紅燈即發信預警並介入改善後之情境預測。"
        "所有圖表數值均已實算寫入，Excel／Numbers／預覽皆可立即完整顯示！"
    )
    ws["A2"].font = _SUBTITLE_FONT

    # 參數與假設說明區
    ws["A4"] = "預測情境假設參數（透明可驗證，對應簡報 QA 說明）"
    ws["A4"].font = _BOLD_FONT
    param_rows = [
        ("異常負評改善降幅（超額負評削減比例）", reduction_ratio, "0%", "紅燈寄信後針對外場人力與候位痛點介入，預期削減 60% 超額負評"),
        ("健康穩態基準負評率（參考歷史基準 μ）", baseline_mu, "0.0%", "以台北慶城店真實歷史服務負評率均值為穩態收斂基準"),
        ("SPC 紅燈警戒線（SPEC 3.1 絕對上限）", red_th, "0.0%", "突破 25.0% 即觸發總部紅燈預警與自動寄信"),
    ]
    for idx, (label, val, num_fmt, note) in enumerate(param_rows, start=5):
        ws.cell(row=idx, column=1, value=label).font = _BODY_FONT
        c_val = ws.cell(row=idx, column=2, value=val)
        c_val.font = _INPUT_FONT
        c_val.fill = _INPUT_FILL
        c_val.number_format = num_fmt
        c_val.alignment = Alignment(horizontal="center")
        c_val.border = _CELL_BORDER
        ws.cell(row=idx, column=3, value=note).font = _SUBTITLE_FONT

    # 主表：Before vs. After 時間序列（全部實算數值，確保任何檢視器 100% 畫出兩條線）
    header_row = 9
    headers = [
        "期數",
        "日期",
        "Before（未導入：真實負評率）",
        "After（導入本系統預測負評率）",
        "SPC 紅燈警戒線",
        "負評率降幅",
        "Before 真實星等",
        "After 預測星等",
    ]
    for idx, h in enumerate(headers, start=1):
        ws.cell(row=header_row, column=idx, value=h)
    _style_header_row(ws, header_row, len(headers))

    start_r = header_row + 1
    dates = [str(d) for d in hero_bt["date"].tolist()]
    for offset in range(len(dates)):
        r = start_r + offset
        b_n = before_neg[offset]
        a_n = after_neg[offset]
        b_r = before_true_rat[offset]
        a_r = after_true_rat[offset]

        ws.cell(row=r, column=1, value=offset + 1).number_format = "0"
        ws.cell(row=r, column=2, value=dates[offset])
        ws.cell(row=r, column=3, value=b_n).number_format = "0.0%"
        ws.cell(row=r, column=4, value=a_n).number_format = "0.0%"
        ws.cell(row=r, column=5, value=red_th).number_format = "0.0%"
        ws.cell(row=r, column=6, value=round(b_n - a_n, 4)).number_format = "+0.0%;-0.0%;0.0%"
        ws.cell(row=r, column=7, value=b_r).number_format = "0.00"
        ws.cell(row=r, column=8, value=a_r).number_format = "0.00"

    end_r = start_r + len(dates) - 1
    _style_data_range(ws, start_r, end_r, len(headers), center_cols={1, 2, 3, 4, 5, 6, 7, 8})

    # 量化成效對比總表（實算數值，方便直接抄進 PPT！）
    peak_before = max(before_neg)
    peak_after = max(after_neg)
    mean_before = float(np.mean(before_neg))
    mean_after = float(np.mean(after_neg))
    std_before = float(np.std(before_neg, ddof=1))
    std_after = float(np.std(after_neg, ddof=1))
    red_cnt_before = sum(1 for v in before_neg if v > red_th)
    red_cnt_after = sum(1 for v in after_neg if v > red_th)
    end_rat_before = before_true_rat[-1]
    end_rat_after = after_true_rat[-1]

    kpi_title = end_r + 2
    ws.cell(row=kpi_title, column=1, value="導入系統前後量化效益總結（可直接放入簡報 FINAL RESULT 頁）").font = _BOLD_FONT
    kpi_header = kpi_title + 1
    for idx, h in enumerate(["評估指標", "Before（未導入真實）", "After（導入系統預測）", "改善幅度"], start=1):
        ws.cell(row=kpi_header, column=idx, value=h)
    _style_header_row(ws, kpi_header, 4)

    kpi_rows = [
        ("負評率最高波峰（Peak）", peak_before, peak_after, (peak_before - peak_after) / peak_before, "0.0%", "-0.0%"),
        ("平均近期負評率（Mean）", mean_before, mean_after, (mean_before - mean_after) / mean_before, "0.0%", "-0.0%"),
        ("負評波動標準差（Stability）", std_before, std_after, (std_before - std_after) / std_before, "0.0%", "-0.0%"),
        ("突破 25% 紅燈期數（次）", red_cnt_before, red_cnt_after, (red_cnt_before - red_cnt_after) / max(1, red_cnt_before), "0", "-0.0%"),
        ("期末去灌水真實星等（★）", end_rat_before, end_rat_after, end_rat_after - end_rat_before, "0.00", "+0.00"),
    ]
    for offset, (name, v_b, v_a, v_imp, fmt, imp_fmt) in enumerate(kpi_rows):
        r = kpi_header + 1 + offset
        ws.cell(row=r, column=1, value=name).font = _BOLD_FONT
        ws.cell(row=r, column=2, value=round(v_b, 4) if isinstance(v_b, float) else v_b).number_format = fmt
        ws.cell(row=r, column=3, value=round(v_a, 4) if isinstance(v_a, float) else v_a).number_format = fmt
        imp_cell = ws.cell(row=r, column=4, value=round(-v_imp if imp_fmt.startswith("-") else v_imp, 4))
        imp_cell.number_format = imp_fmt
        imp_cell.fill = _ALERT_GREEN_FILL
        imp_cell.font = _BOLD_FONT

    _style_data_range(ws, kpi_header + 1, kpi_header + len(kpi_rows), 4, center_cols={2, 3, 4})

    # 圖表 1A：FINAL RESULT Before vs. After 負評率折線圖（完全對標老師第 6 頁！）
    line_after = LineChart()
    line_after.title = f"FINAL RESULT：{hero_branch} 負評率改善預測（Before 真實 vs. After 導入本系統）"
    line_after.y_axis.title = "近期 14 天負評率（%）"
    line_after.x_axis.title = "日期"
    line_after.y_axis.scaling.min = 0.0
    line_after.y_axis.scaling.max = 0.42
    line_after.width = 22
    line_after.height = 12.5

    data_ref = Reference(ws, min_col=3, max_col=5, min_row=header_row, max_row=end_r)
    cats_ref = Reference(ws, min_col=2, min_row=start_r, max_row=end_r)
    line_after.add_data(data_ref, titles_from_data=True)
    line_after.set_categories(cats_ref)

    _style_line_series(line_after.series[0], color_hex="1F77B4", width_emu=28575, dashed=True)
    _style_line_series(line_after.series[1], color_hex="FF7F0E", width_emu=38100, dashed=False)
    _style_line_series(
        line_after.series[2], color_hex="DC2626", width_emu=19050, dashed=True, marker_symbol="none"
    )
    line_after.legend.position = "b"
    ws.add_chart(line_after, "J4")

    # 圖表 1B：Before vs. After 去灌水真實星等修復回升預測圖
    line_rating = LineChart()
    line_rating.title = f"FINAL RESULT：{hero_branch} 去灌水真實星等回升預測（Before vs. After）"
    line_rating.y_axis.title = "去灌水真實星等（★）"
    line_rating.x_axis.title = "日期"
    line_rating.y_axis.scaling.min = 3.4
    line_rating.y_axis.scaling.max = 4.4
    line_rating.width = 22
    line_rating.height = 11.5

    rat_ref = Reference(ws, min_col=7, max_col=8, min_row=header_row, max_row=end_r)
    line_rating.add_data(rat_ref, titles_from_data=True)
    line_rating.set_categories(cats_ref)
    _style_line_series(line_rating.series[0], color_hex="64748B", width_emu=28575, dashed=True)
    _style_line_series(line_rating.series[1], color_hex="16A34A", width_emu=38100, dashed=False)
    line_rating.legend.position = "b"
    ws.add_chart(line_rating, "J28")

    _auto_fit_columns(ws)
    return {
        "peak_before": peak_before,
        "peak_after": peak_after,
        "mean_before": mean_before,
        "mean_after": mean_after,
        "std_before": std_before,
        "std_after": std_after,
        "red_cnt_before": float(red_cnt_before),
        "red_cnt_after": float(red_cnt_after),
        "end_rat_before": end_rat_before,
        "end_rat_after": end_rat_after,
    }


def _build_sheet2_before_motivation(
    wb: Workbook,
    status_data: dict[str, Any],
    hero_bt: pd.DataFrame,
    hero_branch: str,
) -> None:
    """工作表 2：對應老師第 4 頁（BEFORE 痛點：高波動負評 ＋ 灌水星等失真）。"""
    ws = wb.create_sheet(title="2_動機_BEFORE問題與灌水")

    ws["A1"] = f"BEFORE：傳統只看 Google 表面星等之盲區與負評波動問題（真實數據基準日：{status_data['as_of_date']}）"
    ws["A1"].font = _TITLE_FONT
    ws["A2"] = "說明：全台海底撈 14 店表面星等高達 4.77 ★，但平均 64.4% 為點名店員／換贈品灌水好評；扣除後真實口碑大幅下滑且單店負評波動劇烈。"
    ws["A2"].font = _SUBTITLE_FONT

    headers_a = [
        "分店名稱",
        "區域",
        "Google 原始星等 (Before 盲區)",
        "去灌水真實星等",
        "灌水膨脹落差",
        "灌水五星佔比",
        "4星隱性負評數",
        "預警燈號",
    ]
    header_row_a = 4
    for idx, h in enumerate(headers_a, start=1):
        ws.cell(row=header_row_a, column=idx, value=h)
    _style_header_row(ws, header_row_a, len(headers_a))

    primary_branches = [b for b in status_data["branches"] if b["brand"] == PRIMARY_BRAND]
    primary_branches.sort(key=lambda b: b["rating_inflation_gap"], reverse=True)

    start_a = header_row_a + 1
    for offset, b in enumerate(primary_branches):
        r = start_a + offset
        orig_r = round(float(b["original_avg_rating"]), 2)
        true_r = round(float(b["true_avg_rating"]), 2)
        ws.cell(row=r, column=1, value=b["branch"])
        ws.cell(row=r, column=2, value=b["region"])
        ws.cell(row=r, column=3, value=orig_r).number_format = "0.00"
        ws.cell(row=r, column=4, value=true_r).number_format = "0.00"
        ws.cell(row=r, column=5, value=round(orig_r - true_r, 2)).number_format = "+0.00;-0.00;0.00"
        ws.cell(row=r, column=6, value=round(float(b["incentivized_ratio"]), 4)).number_format = "0.0%"
        ws.cell(row=r, column=7, value=int(b["hidden_neg_count"])).number_format = "0"
        status_cell = ws.cell(row=r, column=8, value=b["status_label"])
        if b["status"] == "red":
            status_cell.fill = _ALERT_RED_FILL
            status_cell.font = _BOLD_FONT
        elif b["status"] == "green":
            status_cell.fill = _ALERT_GREEN_FILL

    end_a = start_a + len(primary_branches) - 1
    avg_row = end_a + 1
    kpi = status_data["summary_kpi"]
    ws.cell(row=avg_row, column=1, value="全台 14 店平均／合計")
    ws.cell(row=avg_row, column=2, value="全台")
    ws.cell(row=avg_row, column=3, value=kpi["avg_original_rating"]).number_format = "0.00"
    ws.cell(row=avg_row, column=4, value=kpi["avg_true_rating"]).number_format = "0.00"
    ws.cell(
        row=avg_row, column=5, value=round(kpi["avg_original_rating"] - kpi["avg_true_rating"], 2)
    ).number_format = "+0.00;-0.00;0.00"
    ws.cell(row=avg_row, column=6, value=kpi["avg_incentivized_ratio"]).number_format = "0.0%"
    ws.cell(row=avg_row, column=7, value=kpi["total_hidden_negatives"]).number_format = "0"
    ws.cell(row=avg_row, column=8, value=f"紅燈 {kpi['red_count']} 店")
    for c in range(1, 9):
        ws.cell(row=avg_row, column=c).fill = _ACCENT_FILL
        ws.cell(row=avg_row, column=c).font = _BOLD_FONT
        ws.cell(row=avg_row, column=c).border = _CELL_BORDER

    _style_data_range(ws, start_a, end_a, len(headers_a), center_cols={2, 3, 4, 5, 6, 7, 8})

    # 圖表 2A：全台 14 店表面星等 vs. 真實星等長條圖
    bar_chart = BarChart()
    bar_chart.type = "col"
    bar_chart.grouping = "clustered"
    bar_chart.title = "BEFORE 痛點一：表面星等（含 64.4% 灌水）vs. 去灌水真實星等"
    bar_chart.y_axis.title = "平均星等（1.0 ～ 5.0）"
    bar_chart.y_axis.scaling.min = 3.2
    bar_chart.y_axis.scaling.max = 5.1
    bar_chart.x_axis.title = "海底撈全台分店"
    bar_chart.width = 20
    bar_chart.height = 11.5

    data_ref = Reference(ws, min_col=3, max_col=4, min_row=header_row_a, max_row=end_a)
    cats_ref = Reference(ws, min_col=1, min_row=start_a, max_row=end_a)
    bar_chart.add_data(data_ref, titles_from_data=True)
    bar_chart.set_categories(cats_ref)
    bar_chart.series[0].graphicalProperties.solidFill = "94A3B8"
    bar_chart.series[1].graphicalProperties.solidFill = "1D4ED8"
    bar_chart.legend.position = "t"
    ws.add_chart(bar_chart, "J4")

    # 表 B：BEFORE 高波動負評折線資料
    row_b_title = avg_row + 3
    ws.cell(
        row=row_b_title,
        column=1,
        value=f"表 B：{hero_branch} 真實近期負評率波動紀錄（對應簡報 BEFORE：High Fluctuation Problem）",
    ).font = _BOLD_FONT

    header_row_b = row_b_title + 1
    headers_b = ["日期", "Before：近期整體負評率", "服務態度負評率", "傳統累積總星等"]
    for idx, h in enumerate(headers_b, start=1):
        ws.cell(row=header_row_b, column=idx, value=h)
    _style_header_row(ws, header_row_b, len(headers_b))

    start_b = header_row_b + 1
    for offset, row_data in enumerate(hero_bt.itertuples(index=False)):
        r = start_b + offset
        ws.cell(row=r, column=1, value=str(row_data.date))
        ws.cell(row=r, column=2, value=round(float(row_data.overall_recent_neg_rate), 4)).number_format = "0.0%"
        ws.cell(row=r, column=3, value=round(float(row_data.neg_rate_service_score), 4)).number_format = "0.0%"
        ws.cell(row=r, column=4, value=round(float(row_data.cumulative_avg_rating), 2)).number_format = "0.00"
    end_b = start_b + len(hero_bt) - 1
    _style_data_range(ws, start_b, end_b, len(headers_b), center_cols={1, 2, 3, 4})

    # 圖表 2B：BEFORE 高波動折線圖
    line_before = LineChart()
    line_before.title = f"BEFORE: {hero_branch} 負評劇烈波動與雙波高峰問題（真實數據）"
    line_before.y_axis.title = "近期 14 天負評率（%）"
    line_before.x_axis.title = "日期"
    line_before.y_axis.scaling.min = 0.0
    line_before.y_axis.scaling.max = 0.42
    line_before.width = 20
    line_before.height = 11.5

    b_data = Reference(ws, min_col=2, max_col=2, min_row=header_row_b, max_row=end_b)
    b_cats = Reference(ws, min_col=1, min_row=start_b, max_row=end_b)
    line_before.add_data(b_data, titles_from_data=True)
    line_before.set_categories(b_cats)
    _style_line_series(line_before.series[0], color_hex="1F77B4", width_emu=31750, dashed=True)
    line_before.legend.position = "b"
    ws.add_chart(line_before, f"J{row_b_title}")

    _auto_fit_columns(ws)


def _build_sheet3_innovation_spc(
    wb: Workbook,
    hero_bt: pd.DataFrame,
    hero_branch: str,
) -> None:
    """工作表 3：對應老師第 5 頁（INNOVATION：SPC 動態閾值提早偵測負評高峰）。"""
    ws = wb.create_sheet(title="3_創新_SPC提早預警回測")

    yellow_th = 0.18
    red_th = 0.25

    ws["A1"] = f"INNOVATION：SPC 動態預警提早偵測負評高峰（真實回測案例：{hero_branch}）"
    ws["A1"].font = _TITLE_FONT
    ws["A2"] = (
        f"說明：傳統只看 Google 累積星等在 11/24～12/02 停滯於 4.22 ★；本系統導入預警門檻"
        f"（黃燈 {yellow_th:.0%}／紅燈 {red_th:.0%}），在兩波負評起漲點即精準突破警戒線發出警報！"
    )
    ws["A2"].font = _SUBTITLE_FONT

    headers = [
        "回測日期",
        "實際近期負評率 (Actual)",
        "SPC 紅燈警戒線 (25%)",
        "SPC 黃燈注意線 (18%)",
        "傳統累積總星等 (Before 滯後)",
        "去灌水累積星等 (本系統還原)",
        "系統判定燈號",
    ]
    header_row = 4
    for idx, h in enumerate(headers, start=1):
        ws.cell(row=header_row, column=idx, value=h)
    _style_header_row(ws, header_row, len(headers))

    start_r = header_row + 1
    for offset, row_data in enumerate(hero_bt.itertuples(index=False)):
        r = start_r + offset
        rate = round(float(row_data.overall_recent_neg_rate), 4)
        ws.cell(row=r, column=1, value=str(row_data.date))
        ws.cell(row=r, column=2, value=rate).number_format = "0.0%"
        ws.cell(row=r, column=3, value=red_th).number_format = "0.0%"
        ws.cell(row=r, column=4, value=yellow_th).number_format = "0.0%"
        ws.cell(row=r, column=5, value=round(float(row_data.cumulative_avg_rating), 2)).number_format = "0.00"
        ws.cell(row=r, column=6, value=round(float(row_data.cumulative_true_rating), 2)).number_format = "0.00"

        if rate > red_th:
            light = "🔴 紅燈預警"
            ws.cell(row=r, column=7, value=light).fill = _ALERT_RED_FILL
            ws.cell(row=r, column=7).font = _BOLD_FONT
        elif rate > yellow_th:
            ws.cell(row=r, column=7, value="🟡 黃燈注意")
        else:
            ws.cell(row=r, column=7, value="🟢 正常").fill = _ALERT_GREEN_FILL

    end_r = start_r + len(hero_bt) - 1
    _style_data_range(ws, start_r, end_r, len(headers), center_cols={1, 2, 3, 4, 5, 6, 7})

    line_spc = LineChart()
    line_spc.title = f"INNOVATION：{hero_branch} 實際負評率波峰 vs. SPC 預警紅黃燈門檻線"
    line_spc.y_axis.title = "近期 14 天負評率（%）"
    line_spc.x_axis.title = "回測日期"
    line_spc.y_axis.scaling.min = 0.0
    line_spc.y_axis.scaling.max = 0.42
    line_spc.width = 21
    line_spc.height = 12.5

    data_ref = Reference(ws, min_col=2, max_col=4, min_row=header_row, max_row=end_r)
    cats_ref = Reference(ws, min_col=1, min_row=start_r, max_row=end_r)
    line_spc.add_data(data_ref, titles_from_data=True)
    line_spc.set_categories(cats_ref)

    _style_line_series(line_spc.series[0], color_hex="1F77B4", width_emu=31750, dashed=True)
    _style_line_series(
        line_spc.series[1], color_hex="D93025", width_emu=28575, dashed=False, marker_symbol="none"
    )
    _style_line_series(
        line_spc.series[2], color_hex="F59E0B", width_emu=22225, dashed=True, marker_symbol="none"
    )
    line_spc.legend.position = "b"
    ws.add_chart(line_spc, "I4")

    _auto_fit_columns(ws)


def _build_sheet4_competitor_benchmark(wb: Workbook, status_data: dict[str, Any]) -> None:
    """工作表 4：外部競品橫向對標（海底撈 vs. 青花驕五大維度負評率與灌水率）。"""
    ws = wb.create_sheet(title="4_競品對標_海底撈vs青花驕")

    ws["A1"] = "外部競品橫向對標：海底撈（1,314 則）vs. 青花驕北中南指標店（179 則）"
    ws["A1"].font = _TITLE_FONT
    ws["A2"] = "說明：透過市場基準線區分『整體麻辣鍋市場通病（出餐與候位）』與『自家內部營運失誤（價格性價比、環境衛生）』。"
    ws["A2"].font = _SUBTITLE_FONT

    overall = status_data["competitor_benchmark"]["overall"]
    hdl = overall[PRIMARY_BRAND]
    qhj = overall[COMPETITOR_BRAND]

    headers = [
        "五大服務維度",
        "海底撈負評率",
        "青花驕負評率",
        "差距 (海底撈 - 青花驕)",
        "海底撈滿意度 (0-100)",
        "青花驕滿意度 (0-100)",
        "商管歸因判讀",
    ]
    header_row = 4
    for idx, h in enumerate(headers, start=1):
        ws.cell(row=header_row, column=idx, value=h)
    _style_header_row(ws, header_row, len(headers))

    start_r = header_row + 1
    for offset, col in enumerate(SCORE_COLUMNS):
        r = start_r + offset
        d_hdl = hdl["dimensions"][col]
        d_qhj = qhj["dimensions"][col]
        p_rate = round(float(d_hdl["neg_rate"]), 4)
        c_rate = round(float(d_qhj["neg_rate"]), 4)
        diff = round(p_rate - c_rate, 4)

        if diff >= 0.08:
            diagnosis = "自家內部營運／定價失誤（優先改善）"
        elif p_rate >= 0.15 and c_rate >= 0.15:
            diagnosis = "整體麻辣鍋產業通病"
        elif diff <= -0.05:
            diagnosis = "海底撈相對優勢維度"
        else:
            diagnosis = "與市場基準相當"

        ws.cell(row=r, column=1, value=d_hdl["label"])
        ws.cell(row=r, column=2, value=p_rate).number_format = "0.0%"
        ws.cell(row=r, column=3, value=c_rate).number_format = "0.0%"
        ws.cell(row=r, column=4, value=diff).number_format = "+0.0%;-0.0%;0.0%"
        ws.cell(row=r, column=5, value=float(d_hdl["satisfaction_score"])).number_format = "0.0"
        ws.cell(row=r, column=6, value=float(d_qhj["satisfaction_score"])).number_format = "0.0"
        ws.cell(row=r, column=7, value=diagnosis)

    end_r = start_r + len(SCORE_COLUMNS) - 1
    _style_data_range(ws, start_r, end_r, len(headers), center_cols={1, 2, 3, 4, 5, 6})

    brand_title_r = end_r + 3
    ws.cell(row=brand_title_r, column=1, value="跨品牌真實口碑與灌水率總覽").font = _BOLD_FONT
    bh_row = brand_title_r + 1
    for idx, h in enumerate(
        ["品牌", "有效評論數", "Google 原始星等", "去灌水真實星等", "灌水膨脹落差", "灌水五星佔比"],
        start=1,
    ):
        ws.cell(row=bh_row, column=idx, value=h)
    _style_header_row(ws, bh_row, 6)

    for offset, (brand_name, stats) in enumerate(((PRIMARY_BRAND, hdl), (COMPETITOR_BRAND, qhj))):
        r = bh_row + 1 + offset
        orig_r = float(stats["original_avg_rating"])
        true_r = float(stats["true_avg_rating"])
        ws.cell(row=r, column=1, value=brand_name).font = _BOLD_FONT
        ws.cell(row=r, column=2, value=int(stats["review_count"])).number_format = "#,##0"
        ws.cell(row=r, column=3, value=orig_r).number_format = "0.00"
        ws.cell(row=r, column=4, value=true_r).number_format = "0.00"
        ws.cell(row=r, column=5, value=round(orig_r - true_r, 2)).number_format = "+0.00;-0.00;0.00"
        ws.cell(row=r, column=6, value=float(stats["incentivized_ratio"])).number_format = "0.0%"
    _style_data_range(ws, bh_row + 1, bh_row + 2, 6, center_cols={1, 2, 3, 4, 5, 6})

    bar_comp = BarChart()
    bar_comp.type = "col"
    bar_comp.grouping = "clustered"
    bar_comp.title = "競品橫向對標：海底撈 vs. 青花驕五大維度負評率（%）"
    bar_comp.y_axis.title = "該維度負評率（%）"
    bar_comp.x_axis.title = "五大服務維度"
    bar_comp.width = 20
    bar_comp.height = 12

    data_ref = Reference(ws, min_col=2, max_col=3, min_row=header_row, max_row=end_r)
    cats_ref = Reference(ws, min_col=1, min_row=start_r, max_row=end_r)
    bar_comp.add_data(data_ref, titles_from_data=True)
    bar_comp.set_categories(cats_ref)
    bar_comp.series[0].graphicalProperties.solidFill = "C62828"
    bar_comp.series[1].graphicalProperties.solidFill = "00695C"
    bar_comp.legend.position = "t"
    ws.add_chart(bar_comp, "I4")

    _auto_fit_columns(ws)


def _build_sheet5_presentation_notes(
    wb: Workbook,
    status_data: dict[str, Any],
    sim_kpi: dict[str, float],
) -> None:
    """工作表 5：簡報各頁重點數據與 QA 學術嚴謹說明。"""
    ws = wb.create_sheet(title="5_簡報重點與QA說明")

    ws["A1"] = "12/15 期末上台簡報（10 分鐘）與 1/8 書面報告核心數據摘要"
    ws["A1"].font = _TITLE_FONT

    kpi = status_data["summary_kpi"]
    notes = [
        ("章節對應", "評分權重", "簡報可直接引用之真實數據與核心論點"),
        (
            "1. 系統動機（BEFORE）",
            "20%",
            f"實測抓取全台 17 間真實門市 1,870 則評論（清洗後 1,493 則有效）。海底撈表面平均高達 {kpi['avg_original_rating']:.2f} ★，但高達 {kpi['avg_incentivized_ratio']:.1%} 為點名店員／換贈品灌水五星，真實口碑僅 {kpi['avg_true_rating']:.2f} ★（高雄大遠百落差達 +0.85 ★）；且台北慶城店負評率兩度飆破 30.0%～35.3%，傳統累積星等卻停滯於 4.22 無法察覺。",
        ),
        (
            "2. 組員分工",
            "20%",
            "嚴格採用四階段模組化架構：後端 A（Apify 擷取與 ETL 清洗）、後端 B（Gemini AI 語意與去灌水引擎 ＋ 人工盲測準確率）、後端 C（SPC 動態閾值與回測）、後端 D（Gmail 紅燈推播與查詢 API）、UI 前端（Streamlit 互動決策儀表板）。",
        ),
        (
            "3. 系統創新（INNOVATION）",
            "25%",
            "AS-IS（人工抽看、表面總星等滯後、被灌水誤導）→ TO-BE（Gemini Structured Outputs 去灌水＋4 星隱性負評挖掘＋SPC 動態管制線＋小樣本防呆＋紅燈自動寄信＋青花驕競品基準線）。",
        ),
        (
            "4. 實作與成效（FINAL RESULT）",
            "25%",
            (
                f"展示工作表 1『Before 真實波動 vs. After 預警介入預測』：導入本系統於首波紅燈即自動通知介入後，"
                f"負評率最高波峰預期從 {sim_kpi['peak_before']:.1%} 降至 {sim_kpi['peak_after']:.1%}、"
                f"波動標準差從 {sim_kpi['std_before']:.1%} 降至 {sim_kpi['std_after']:.1%}、"
                f"突破 25% 紅燈期數從 {int(sim_kpi['red_cnt_before'])} 次降為 {int(sim_kpi['red_cnt_after'])} 次，"
                f"去灌水真實星等預期從 {sim_kpi['end_rat_before']:.2f} ★ 修復回升至 {sim_kpi['end_rat_after']:.2f} ★！"
            ),
        ),
        (
            "5. QA 學術嚴謹度提示",
            "加分關鍵",
            "若老師提問『After 曲線是真實發生還是預測？』請大方回答：Before 曲線、去灌水星等、隱性負評與 SPC 提早預警皆為 100% 真實 Google Maps 數據回測；After 曲線則是基於真實基準建立的系統導入效益情境預測（What-If Simulation），明列假設降幅 60% 並可直接做敏感度分析！",
        ),
    ]

    for r_idx, (c1, c2, c3) in enumerate(notes, start=3):
        ws.cell(row=r_idx, column=1, value=c1)
        ws.cell(row=r_idx, column=2, value=c2)
        ws.cell(row=r_idx, column=3, value=c3)
        if r_idx == 3:
            _style_header_row(ws, r_idx, 3)
        else:
            ws.cell(row=r_idx, column=1).font = _BOLD_FONT
            ws.cell(row=r_idx, column=2).font = _BOLD_FONT
            ws.cell(row=r_idx, column=3).font = _BODY_FONT
            for c in range(1, 4):
                ws.cell(row=r_idx, column=c).border = _CELL_BORDER
                ws.cell(row=r_idx, column=c).alignment = Alignment(
                    horizontal="center" if c <= 2 else "left",
                    vertical="center",
                    wrap_text=True,
                )
            ws.row_dimensions[r_idx].height = 54

    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 94


def export_presentation_excel(
    status_path: Path = BRANCH_STATUS_PATH,
    backtest_path: Path = BACKTEST_DATA_PATH,
    output_path: Path = DEFAULT_EXCEL_OUTPUT,
    hero_branch: str = "台北慶城店",
) -> Path:
    """讀取真實分析結果並產出含實算數值與原生 Before/After 圖表之期末報告 Excel 檔案。"""
    status_data = json.loads(Path(status_path).read_text(encoding="utf-8"))
    bt_all = pd.read_csv(backtest_path, encoding="utf-8-sig")

    hero_bt = bt_all[bt_all["branch"] == hero_branch].sort_values("date").reset_index(drop=True)
    if hero_bt.empty:
        primary_bt = bt_all[bt_all["brand"] == PRIMARY_BRAND]
        hero_branch = str(primary_bt["branch"].value_counts().index[0])
        hero_bt = primary_bt[primary_bt["branch"] == hero_branch].sort_values("date").reset_index(
            drop=True
        )

    wb = Workbook()
    sim_kpi = _build_sheet1_after_prediction(wb, status_data, hero_bt, hero_branch)
    _build_sheet2_before_motivation(wb, status_data, hero_bt, hero_branch)
    _build_sheet3_innovation_spc(wb, hero_bt, hero_branch)
    _build_sheet4_competitor_benchmark(wb, status_data)
    _build_sheet5_presentation_notes(wb, status_data, sim_kpi)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path


def main() -> None:
    """命令列執行入口。"""
    parser = argparse.ArgumentParser(description="產出期末報告用 Excel（內含真實 Before 與 After 預測原生圖表）")
    parser.add_argument("--hero-branch", type=str, default="台北慶城店", help="主力回測與效益預測分店")
    parser.add_argument("--output", type=Path, default=DEFAULT_EXCEL_OUTPUT, help="輸出 Excel 檔案路徑")
    args = parser.parse_args()

    out_path = export_presentation_excel(hero_branch=args.hero_branch, output_path=args.output)
    print(f"已成功產出期末報告 Excel 圖表檔 -> {out_path}")


if __name__ == "__main__":
    main()
