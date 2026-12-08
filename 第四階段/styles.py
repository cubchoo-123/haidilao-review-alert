"""儀表板視覺配色常數與版面樣式模組（UI 前端）。"""

from __future__ import annotations

import streamlit as st

# 紅黃綠燈預警色票
STATUS_COLORS: dict[str, str] = {
    "red": "#D93025",
    "yellow": "#F29900",
    "green": "#188038",
}

STATUS_BADGE_EMOJI: dict[str, str] = {
    "red": "🔴 紅燈預警",
    "yellow": "🟡 黃燈注意",
    "green": "🟢 營運正常",
}

# 品牌視覺色票（海底撈：經典紅；青花驕：青花藍綠）
BRAND_COLORS: dict[str, str] = {
    "海底撈": "#C62828",
    "青花驕": "#00695C",
}


def inject_custom_css() -> None:
    """套用精簡清爽的商管決策儀表板自訂樣式。"""
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 1.4rem;
            padding-bottom: 2rem;
        }
        div[data-testid="stMetric"] {
            background-color: var(--secondary-background-color);
            border: 1px solid rgba(128, 128, 128, 0.25);
            border-radius: 10px;
            padding: 12px 16px;
        }
        .alert-banner-red {
            background-color: #FCE8E6;
            border-left: 5px solid #D93025;
            padding: 12px 16px;
            border-radius: 6px;
            margin-bottom: 12px;
            color: #5F1410;
        }
        .alert-banner-yellow {
            background-color: #FEF7E0;
            border-left: 5px solid #F29900;
            padding: 12px 16px;
            border-radius: 6px;
            margin-bottom: 12px;
            color: #5E3C00;
        }
        .alert-banner-green {
            background-color: #E6F4EA;
            border-left: 5px solid #188038;
            padding: 12px 16px;
            border-radius: 6px;
            margin-bottom: 12px;
            color: #0D4722;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
