"""後端 D：紅燈商譽預警自動寄信推播模組。

使用 Python 內建 smtplib（Gmail App Password + TLS）自動寄送紅燈異常警報信，
內建安全乾跑預覽模式（dry_run），於尚未設定 SMTP 帳密或簡報現場測試時可完整預覽信件內容。
"""

from __future__ import annotations

from dataclasses import dataclass
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import os
import smtplib
from typing import Any

from dotenv import load_dotenv


@dataclass(frozen=True)
class EmailSendResult:
    """警報信寄送結果結構。"""

    sent: bool
    dry_run: bool
    recipients: list[str]
    subject: str
    alert_branch_count: int
    preview_text: str
    preview_html: str
    status_message: str


def build_alert_email_content(
    alert_branches: list[dict[str, Any]],
    as_of_date: str,
    recommendations_by_branch: dict[str, str] | None = None,
) -> tuple[str, str, str]:
    """組裝紅燈／異常預警信之主旨、純文字內容與 HTML 表格內文。"""
    rec_map = recommendations_by_branch or {}
    branch_names = "、".join(f"{b['brand']}{b['branch']}" for b in alert_branches[:3])
    suffix = f" 等 {len(alert_branches)} 店" if len(alert_branches) > 3 else ""
    subject = f"【商譽預警警報】{as_of_date} {branch_names}{suffix} 偵測負評異常"

    text_lines: list[str] = [
        f"總部營運主管 您好（基準日：{as_of_date}）：",
        "",
        f"自動化輿情預警系統於今日偵測到 {len(alert_branches)} 間分店觸發異常預警，重點如下：",
        "",
    ]

    html_rows: list[str] = []
    for branch in alert_branches:
        b_name = f"{branch['brand']} {branch['branch']}"
        status_label = branch["status_label"]
        status_color = "#D93025" if branch["status"] == "red" else "#F29900"

        triggered_desc = "；".join(
            f"{d['dimension_label']} {d['recent_neg_rate']:.1%}（基準 {d['hist_mean']:.1%}，樣本 {d['recent_mentions']} 則）"
            for d in branch.get("triggered_dimensions", [])
        ) or "系統指定測試通知"

        top_pains = "、".join(
            p["pain_point"] for p in branch.get("recent_top_pain_points", [])[:3]
        ) or "無近期痛點"

        text_lines.append(
            f"- {b_name} [{status_label}]\n"
            f"  原始星等 {branch['original_avg_rating']:.2f} vs. 真實星等 {branch['true_avg_rating']:.2f}\n"
            f"  異常維度：{triggered_desc}\n"
            f"  核心痛點：{top_pains}\n"
        )

        rec_text = rec_map.get(branch["branch"], "")
        if rec_text:
            text_lines.append(f"  改善建議：\n{rec_text}\n")

        html_rows.append(
            f"""
            <tr>
              <td style="padding:8px;border:1px solid #ddd;font-weight:bold;">{b_name}</td>
              <td style="padding:8px;border:1px solid #ddd;color:{status_color};font-weight:bold;">{status_label}</td>
              <td style="padding:8px;border:1px solid #ddd;">{branch['original_avg_rating']:.2f} → {branch['true_avg_rating']:.2f}</td>
              <td style="padding:8px;border:1px solid #ddd;">{triggered_desc}</td>
              <td style="padding:8px;border:1px solid #ddd;">{top_pains}</td>
            </tr>
            """
        )

    rec_html_blocks = "".join(
        f"<div style='margin-top:12px;padding:10px;background:#f8f9fa;border-left:4px solid #1a73e8;'>"
        f"<pre style='white-space:pre-wrap;font-family:sans-serif;margin:0;'>{text}</pre></div>"
        for text in rec_map.values()
        if text
    )

    html_body = f"""
    <html>
      <body style="font-family: -apple-system, BlinkMacSystemFont, 'Noto Sans TC', sans-serif; color: #202124;">
        <h2 style="color: #D93025;">連鎖餐飲自動化輿情與商譽預警通知</h2>
        <p>統計基準日：<strong>{as_of_date}</strong>｜異常分店數：<strong>{len(alert_branches)}</strong></p>
        <table style="border-collapse:collapse;width:100%;font-size:14px;">
          <thead>
            <tr style="background:#f1f3f4;text-align:left;">
              <th style="padding:8px;border:1px solid #ddd;">分店</th>
              <th style="padding:8px;border:1px solid #ddd;">燈號狀態</th>
              <th style="padding:8px;border:1px solid #ddd;">原始 → 真實星等</th>
              <th style="padding:8px;border:1px solid #ddd;">異常維度與負評率</th>
              <th style="padding:8px;border:1px solid #ddd;">近期核心痛點</th>
            </tr>
          </thead>
          <tbody>
            {''.join(html_rows)}
          </tbody>
        </table>
        {rec_html_blocks}
        <p style="margin-top:16px;font-size:12px;color:#5f6368;">
          本郵件由連鎖餐飲 Google Maps 自動化輿情與商譽預警系統自動發送。
        </p>
      </body>
    </html>
    """.strip()

    return subject, "\n".join(text_lines), html_body


def send_alert_email(
    alert_branches: list[dict[str, Any]],
    as_of_date: str,
    recipients: list[str] | None = None,
    recommendations_by_branch: dict[str, str] | None = None,
    dry_run: bool | None = None,
    smtp_factory: Any = smtplib.SMTP,
) -> EmailSendResult:
    """透過 Gmail SMTP 發送異常預警信（若未設定帳密或 dry_run=True 則執行安全模擬預覽）。"""
    load_dotenv()

    if not alert_branches:
        return EmailSendResult(
            sent=False,
            dry_run=True,
            recipients=[],
            subject="",
            alert_branch_count=0,
            preview_text="",
            preview_html="",
            status_message="目前無符合預警條件的分店，未發送警報信。",
        )

    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_password = os.getenv("SMTP_APP_PASSWORD", "").strip()

    env_recipients = [
        addr.strip()
        for addr in os.getenv("ALERT_RECIPIENTS", "").split(",")
        if addr.strip()
    ]
    resolved_recipients = recipients or env_recipients or ["hq_manager@example.com"]

    has_smtp_creds = (
        bool(smtp_user)
        and bool(smtp_password)
        and smtp_user != "your_gmail_account@gmail.com"
        and smtp_password != "your_16_char_app_password"
    )

    # 若未明確指定 dry_run，缺少真實 SMTP 帳密時自動切換為安全預覽模式
    effective_dry_run = (not has_smtp_creds) if dry_run is None else dry_run

    subject, text_body, html_body = build_alert_email_content(
        alert_branches=alert_branches,
        as_of_date=as_of_date,
        recommendations_by_branch=recommendations_by_branch,
    )

    if effective_dry_run:
        return EmailSendResult(
            sent=False,
            dry_run=True,
            recipients=resolved_recipients,
            subject=subject,
            alert_branch_count=len(alert_branches),
            preview_text=text_body,
            preview_html=html_body,
            status_message=(
                f"【模擬寄信成功（Dry-Run）】已產生 {len(alert_branches)} 間異常分店之警報信內容，"
                f"收件人：{', '.join(resolved_recipients)}。（填入 .env Gmail App Password 即可寄出真實郵件）"
            ),
        )

    if not has_smtp_creds:
        raise EnvironmentError(
            "已指定真實寄信模式（dry_run=False），但 .env 尚未設定有效的 SMTP_USER 與 SMTP_APP_PASSWORD。"
        )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = ", ".join(resolved_recipients)
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtp_factory(smtp_host, smtp_port, timeout=15) as server:
        server.starttls()
        server.login(smtp_user, smtp_password)
        server.send_message(msg)

    return EmailSendResult(
        sent=True,
        dry_run=False,
        recipients=resolved_recipients,
        subject=subject,
        alert_branch_count=len(alert_branches),
        preview_text=text_body,
        preview_html=html_body,
        status_message=(
            f"已成功透過 Gmail SMTP 寄送 {len(alert_branches)} 間異常分店之預警信至："
            f"{', '.join(resolved_recipients)}"
        ),
    )
