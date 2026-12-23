"""Market İndirimleri - Obsidian Black & Crimson Red Edition (Streamlit / Google Sheets / Gemini).
Run: streamlit run app-v5.py
"""
import hashlib
import html
import json
import math
import random
import re
import threading
import time
import unicodedata
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Optional

import fitz  # PyMuPDF
import pandas as pd
import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from streamlit_gsheets import GSheetsConnection

# ---------------------------------------------------------------------------
# PAGE CONFIG & CONSTANTS
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Market İndirimleri",
    page_icon="🛒",
    layout="wide",
    initial_sidebar_state="collapsed",
)

LITE = "gemini-3.1-flash-lite"
STRONG = "gemini-3.8-flash"

CATEGORIES = [
    "Tümü",
    "Et ve Balık",
    "Meyve ve Sebze",
    "Süt Ürünleri ve Peynir",
    "Atıştırmalık ve İçecek",
    "Diğer Gıda",
    "Diğer",
]
COLS = [
    "market",
    "folder_date",
    "product_name_tr",
    "original_name",
    "category",
    "deal_price",
    "unit_size",
    "price_per_kg_or_l",
    "priority_score",
    "score_reason_tr",
    "is_liked",
]
MIN_PRICE = 0.10
PARSE_WORKERS = 5
SCORE_WORKERS = 5
SCORE_BATCH = 28
MAX_ATTEMPTS = 2
API_TIMEOUT_MS = 45_000
PARSE_JOB_TIMEOUT = 180.0
SCORE_JOB_TIMEOUT = 180.0
ALL = "Tüm Marketler"
PAGE_LIMIT = 60

SORT_OPTIONS = ["Önemlilik", "Fiyat ↑", "Birim ↑", "Fiyat ↓"]

# Thread-safe cache of the fastest working thinking mode per model
_THINK_LOCK = threading.Lock()
_MODEL_THINK_MODE: dict[str, str] = {}

# ---------------------------------------------------------------------------
# MODERN OBSIDIAN BLACK & CRIMSON RED DESIGN SYSTEM (PURE CSS)
# Forces dark scheme, hides Streamlit chrome/banners, skins minimal widgets.
# ---------------------------------------------------------------------------
APP_CSS = """<span class="app-css-anchor"></span><style>
:root {
  color-scheme: dark !important;
  --bg: #08080a;
  --bg-elevated: #111115;
  --bg-card: #111116;
  --bg-card-open: #16161d;
  --bg-inset: #0b0b0e;
  --bg-hover: #1a1a22;
  --border: #24242e;
  --border-strong: #363646;
  --red: #dc2626;
  --red-bright: #ef4444;
  --red-hover: #b91c1c;
  --red-soft: rgba(220, 38, 38, 0.14);
  --red-border: rgba(239, 68, 68, 0.36);
  --red-glow: 0 0 18px rgba(220, 38, 38, 0.30);
  --green: #22c55e;
  --green-soft: rgba(34, 197, 94, 0.13);
  --green-border: rgba(34, 197, 94, 0.34);
  --amber: #f59e0b;
  --amber-soft: rgba(245, 158, 11, 0.12);
  --amber-border: rgba(245, 158, 11, 0.34);
  --rose: #fb7185;
  --rose-soft: rgba(244, 63, 94, 0.12);
  --text: #f4f4f5;
  --text-muted: #a1a1aa;
  --text-dim: #71717a;
  --shadow: 0 6px 24px rgba(0, 0, 0, 0.48);
  --shadow-dock: 0 14px 40px rgba(0, 0, 0, 0.82), 0 0 0 1px rgba(255, 255, 255, 0.05) inset;
  --radius-card: 14px;
  --radius-ctrl: 12px;
}

/* Base Canvas & Scrollbars */
html, body, .stApp,
[data-testid="stAppViewContainer"],
[data-testid="stMain"],
[data-testid="stMainBlockContainer"],
section.main {
  background-color: var(--bg) !important;
  background-image:
    radial-gradient(960px 440px at 10% -6%, rgba(220, 38, 38, 0.12), transparent 60%),
    radial-gradient(760px 380px at 94% 2%, rgba(185, 28, 28, 0.07), transparent 56%) !important;
  background-attachment: fixed !important;
  color: var(--text) !important;
  font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif !important;
  overflow-x: hidden !important;
}

::-webkit-scrollbar { width: 8px; height: 6px; }
::-webkit-scrollbar-track { background: var(--bg); }
::-webkit-scrollbar-thumb { background: #2c2c38; border-radius: 999px; }
::-webkit-scrollbar-thumb:hover { background: var(--red); }

/* -------------------------------------------------------------------------
   HIDE ALL INTERNAL STREAMLIT BANNERS, HEADERS, BADGES & CHROME
   ------------------------------------------------------------------------- */
header,
header[data-testid="stHeader"],
[data-testid="stHeader"],
[data-testid="stToolbar"],
[data-testid="stToolbarActions"],
[data-testid="stMainMenu"],
[data-testid="stDecoration"],
[data-testid="stStatusWidget"],
[data-testid="stConnectionStatus"],
[data-testid="stAppDeployButton"],
[data-testid="manage-app-button"],
[data-testid="stBottom"],
[data-testid="stSidebarCollapsedControl"],
[data-testid="collapsedControl"],
section[data-testid="stSidebar"],
.stDeployButton,
.stAppDeployButton,
[class*="viewerBadge"],
[class*="ViewerBadge"],
[class*="hostedWith"],
[class*="manageApp"],
[class*="profileContainer"],
[class*="profilePreview"],
a[href*="streamlit.io/cloud"],
a[href*="share.streamlit.io"],
#MainMenu,
footer {
  display: none !important;
  visibility: hidden !important;
  height: 0 !important;
  min-height: 0 !important;
  max-height: 0 !important;
  margin: 0 !important;
  padding: 0 !important;
  overflow: hidden !important;
  pointer-events: none !important;
}

/* Remove empty CSS anchor & hidden marker containers cleanly */
div[data-testid="stElementContainer"]:has(.app-css-anchor),
div.element-container:has(.app-css-anchor),
div[data-testid="stElementContainer"]:has(#top-bar-marker),
div.element-container:has(#top-bar-marker),
div[data-testid="stElementContainer"]:has(#toolbar-marker),
div.element-container:has(#toolbar-marker),
div[data-testid="stElementContainer"]:has(#dock-marker),
div.element-container:has(#dock-marker) {
  display: none !important;
  position: absolute !important;
  width: 0 !important;
  height: 0 !important;
  margin: 0 !important;
  padding: 0 !important;
  overflow: hidden !important;
}

/* Page Container */
.block-container,
[data-testid="stMainBlockContainer"],
[data-testid="stAppViewBlockContainer"] {
  max-width: 940px !important;
  padding: 0.75rem 0.9rem 116px !important;
  margin: 0 auto !important;
  box-sizing: border-box !important;
}

/* Tighten default vertical stack gap cleanly */
[data-testid="stMainBlockContainer"] > div > [data-testid="stVerticalBlock"],
[data-testid="stMainBlockContainer"] [data-testid="stVerticalBlock"] {
  gap: 0.52rem;
}

/* Keep collapsed-label toolbar widgets flush */
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker) div[data-testid="stSelectbox"],
div[data-testid="stHorizontalBlock"]:has(#toolbar-marker) div[data-testid="stSelectbox"],
div[data-testid="stHorizontalBlock"]:has(#toolbar-marker) div[data-testid="stTextInput"] {
  margin: 0 !important;
}

/* Global Typography Reset */
.stApp p, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp li {
  color: var(--text);
}
.stApp [data-testid="stCaptionContainer"], .stApp [data-testid="stCaptionContainer"] * {
  color: var(--text-muted) !important;
}

/* -------------------------------------------------------------------------
   PURE HTML/CSS HERO HEADER
   ------------------------------------------------------------------------- */
.hero-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px;
  margin: 0;
  border-radius: 16px;
  background: linear-gradient(135deg, #14141a 0%, #0d0d11 62%, #1d0c10 100%);
  border: 1px solid var(--border);
  box-shadow: var(--shadow);
  position: relative;
  overflow: hidden;
}
.hero-header::before {
  content: "";
  position: absolute;
  top: 0; left: 0; right: 0;
  height: 2px;
  background: linear-gradient(90deg, var(--red) 0%, var(--red-bright) 38%, transparent 90%);
}
.hero-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.hero-logo {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(145deg, var(--red-bright), #991b1b);
  box-shadow: var(--red-glow);
  color: #fff;
  font-size: 1.08rem;
  font-weight: 800;
  letter-spacing: -0.04em;
}
.hero-titles { min-width: 0; }
.hero-title {
  font-size: 1.10rem;
  font-weight: 800;
  letter-spacing: -0.025em;
  color: #fff;
  line-height: 1.15;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hero-title span { color: var(--red-bright); }
.hero-sub {
  font-size: 0.76rem;
  color: var(--text-muted);
  margin-top: 2px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hero-stats {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.stat-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border-radius: 999px;
  background: var(--bg-inset);
  border: 1px solid var(--border);
  font-size: 0.74rem;
  font-weight: 600;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.stat-chip strong { color: #fff; font-weight: 700; }
.stat-chip.hot {
  background: var(--red-soft);
  border-color: var(--red-border);
  color: #fca5a5;
}
.stat-chip.hot strong { color: #fff; }
.stat-chip.liked {
  border-color: rgba(239, 68, 68, 0.25);
  color: #fecaca;
}

/* Status / Unsaved / Filter Strip Banners */
.section-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  border-radius: var(--radius-ctrl);
  background: linear-gradient(90deg, rgba(220, 38, 38, 0.14), rgba(17, 17, 21, 0.92));
  border: 1px solid var(--red-border);
}
.section-banner.warn {
  background: linear-gradient(90deg, rgba(245, 158, 11, 0.14), rgba(17, 17, 21, 0.94));
  border-color: var(--amber-border);
}
.section-banner-title {
  font-size: 0.88rem;
  font-weight: 700;
  color: #fff;
  display: flex;
  align-items: center;
  gap: 8px;
}
.section-banner-title .dot {
  width: 8px; height: 8px; border-radius: 50%;
  background: var(--red-bright);
  box-shadow: 0 0 10px var(--red-bright);
  flex-shrink: 0;
}
.section-banner.warn .section-banner-title .dot {
  background: var(--amber);
  box-shadow: 0 0 10px var(--amber);
}
.section-banner-count {
  font-size: 0.75rem;
  color: #fca5a5;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.section-banner.warn .section-banner-count { color: #fcd34d; }

.results-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 5px 10px;
  border-radius: 10px;
  background: rgba(17, 17, 22, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.05);
  font-size: 0.73rem;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
}
.results-strip strong { color: #f4f4f5; }
.legend-row {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
}
.leg-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 0.71rem;
  color: var(--text-dim);
}
.leg-dot {
  width: 7px; height: 7px; border-radius: 50%;
  display: inline-block;
}
.leg-dot.fire { background: var(--red-bright); box-shadow: 0 0 6px var(--red-bright); }
.leg-dot.good { background: var(--green); }
.leg-dot.mid { background: #a1a1aa; }
.leg-dot.low { background: var(--rose); }

/* Live Job Heartbeat Card */
.job-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 13px;
  border-radius: 12px;
  background: var(--bg-inset);
  border: 1px solid var(--border);
  font-size: 0.81rem;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
}
.job-card strong { color: #fff; }
.job-pulse {
  width: 9px; height: 9px; border-radius: 50%;
  background: var(--red-bright);
  box-shadow: 0 0 0 4px var(--red-soft);
  animation: pulse-dot 1.2s ease-in-out infinite;
  flex-shrink: 0;
}
@keyframes pulse-dot {
  0%, 100% { transform: scale(0.92); opacity: 0.8; }
  50% { transform: scale(1.18); opacity: 1; }
}

/* Empty State Card */
.empty-state {
  text-align: center;
  padding: 36px 20px;
  border-radius: 16px;
  background: var(--bg-elevated);
  border: 1px dashed var(--border-strong);
  margin: 4px 0;
}
.empty-state-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 13px;
  background: var(--red-soft);
  border: 1px solid var(--red-border);
  color: var(--red-bright);
  font-size: 1.22rem;
  font-weight: 700;
  margin-bottom: 10px;
}
.empty-state-title {
  font-size: 0.96rem;
  font-weight: 700;
  color: #fff;
  margin-bottom: 4px;
}
.empty-state-sub {
  font-size: 0.82rem;
  color: var(--text-muted);
  max-width: 430px;
  margin: 0 auto;
  line-height: 1.48;
}

/* Rules Box inside Manage Dialog */
.rules-box {
  background: var(--bg-inset);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 13px 15px;
  margin-top: 6px;
  font-size: 0.82rem;
  line-height: 1.52;
  color: var(--text-muted);
}
.rules-box h4 {
  color: #fff;
  font-size: 0.84rem;
  font-weight: 700;
  margin: 0 0 6px 0;
  display: flex;
  align-items: center;
  gap: 6px;
}
.rules-box h4::before {
  content: "";
  width: 3px;
  height: 13px;
  border-radius: 2px;
  background: var(--red-bright);
  display: inline-block;
}
.rules-box ul { margin: 0 0 11px 0; padding-left: 16px; }
.rules-box ul:last-child { margin-bottom: 0; }
.rules-box li { color: var(--text-muted); margin-bottom: 3px; }
.rules-box code {
  background: rgba(220, 38, 38, 0.14);
  border: 1px solid rgba(239, 68, 68, 0.28);
  color: #fca5a5;
  padding: 1px 6px;
  border-radius: 6px;
  font-size: 0.77rem;
}

/* -------------------------------------------------------------------------
   TOP CONTROLS ROW (Market Dropdown + Date Navigation)
   ------------------------------------------------------------------------- */
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker) {
  display: flex !important;
  flex-flow: row nowrap !important;
  align-items: center !important;
  justify-content: space-between !important;
  gap: 8px !important;
  width: 100% !important;
  margin: 0 !important;
}
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker) > div:first-child {
  flex: 1 1 0 !important;
  min-width: 0 !important;
  max-width: 360px !important;
}
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker) > div:last-child {
  flex: 0 0 auto !important;
  min-width: 0 !important;
  width: auto !important;
}
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker) [data-testid="stVerticalBlock"] {
  gap: 0 !important;
}

/* Inner Date Navigator */
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) {
  display: flex !important;
  flex-flow: row nowrap !important;
  align-items: center !important;
  justify-content: flex-end !important;
  gap: 5px !important;
  width: auto !important;
  margin: 0 !important;
}
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) > div:first-child,
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) > div:last-child {
  flex: 0 0 40px !important;
  min-width: 40px !important;
  width: 40px !important;
}
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) > div:nth-child(2) {
  flex: 0 0 auto !important;
  min-width: 0 !important;
  width: auto !important;
}
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) div[data-testid="stElementContainer"],
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) div[data-testid="stMarkdown"],
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) div[data-testid="stMarkdownContainer"],
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) div[data-testid="stButton"] {
  margin: 0 !important;
  padding: 0 !important;
}
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) div[data-testid="stMarkdownContainer"] p {
  margin: 0 !important;
  padding: 0 !important;
}
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) button {
  width: 40px !important;
  height: 42px !important;
  min-height: 42px !important;
  padding: 0 !important;
  margin: 0 !important;
  border-radius: var(--radius-ctrl) !important;
  background: var(--bg-elevated) !important;
  border: 1px solid var(--border) !important;
  color: var(--text) !important;
  font-size: 0.85rem !important;
  line-height: 1 !important;
  display: flex !important;
  align-items: center !important;
  justify-content: center !important;
  transition: border-color 0.15s ease, background 0.15s ease !important;
}
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) button:hover:not(:disabled) {
  border-color: var(--red-bright) !important;
  background: var(--red-soft) !important;
  color: #fff !important;
}
div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) button:disabled {
  opacity: 0.34 !important;
  color: var(--text-dim) !important;
}
.date-pill {
  height: 42px;
  box-sizing: border-box;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 0 13px;
  border-radius: var(--radius-ctrl);
  background: var(--bg-elevated);
  border: 1px solid var(--border);
  color: #fff;
  font-size: 0.83rem;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  line-height: 1;
}
.date-dot {
  width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; display: inline-block;
}
.date-dot.ok {
  background: var(--green);
  box-shadow: 0 0 0 3px var(--green-soft), 0 0 8px rgba(34, 197, 94, 0.55);
}
.date-dot.empty {
  background: var(--red-bright);
  box-shadow: 0 0 0 3px var(--red-soft), 0 0 8px rgba(239, 68, 68, 0.55);
}

/* -------------------------------------------------------------------------
   SEARCH + SORT TOOLBAR ROW
   ------------------------------------------------------------------------- */
div[data-testid="stHorizontalBlock"]:has(#toolbar-marker) {
  display: flex !important;
  flex-flow: row nowrap !important;
  align-items: center !important;
  gap: 8px !important;
  width: 100% !important;
  margin: 0 !important;
}
div[data-testid="stHorizontalBlock"]:has(#toolbar-marker) > div:first-child {
  flex: 1 1 0 !important;
  min-width: 0 !important;
}
div[data-testid="stHorizontalBlock"]:has(#toolbar-marker) > div:last-child {
  flex: 0 0 136px !important;
  min-width: 136px !important;
  width: 136px !important;
}
div[data-testid="stHorizontalBlock"]:has(#toolbar-marker) [data-testid="stVerticalBlock"] {
  gap: 0 !important;
}

/* -------------------------------------------------------------------------
   NATIVE STREAMLIT WIDGETS — OBSIDIAN & CRIMSON SKIN
   ------------------------------------------------------------------------- */
div[data-testid="stTextInput"] div[data-baseweb="input"],
div[data-testid="stTextInput"] div[data-baseweb="base-input"],
div[data-testid="stDateInput"] div[data-baseweb="input"],
div[data-testid="stDateInput"] div[data-baseweb="base-input"] {
  background: var(--bg-elevated) !important;
  border-color: var(--border) !important;
  border-radius: var(--radius-ctrl) !important;
  color: var(--text) !important;
  min-height: 42px !important;
}
div[data-testid="stTextInput"] div[data-baseweb="input"] {
  border: 1px solid var(--border) !important;
  transition: border-color 0.15s ease, box-shadow 0.15s ease !important;
}
div[data-testid="stTextInput"] div[data-baseweb="input"]:focus-within,
div[data-testid="stDateInput"] div[data-baseweb="input"]:focus-within {
  border-color: var(--red-bright) !important;
  box-shadow: 0 0 0 3px var(--red-soft) !important;
}
div[data-testid="stTextInput"] input,
div[data-testid="stDateInput"] input {
  background: transparent !important;
  color: var(--text) !important;
  font-size: 0.88rem !important;
  caret-color: var(--red-bright) !important;
}
div[data-testid="stTextInput"] input::placeholder { color: var(--text-dim) !important; }

/* Selectbox Trigger */
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div {
  background: var(--bg-elevated) !important;
  border: 1px solid var(--border) !important;
  border-radius: var(--radius-ctrl) !important;
  color: var(--text) !important;
  min-height: 42px !important;
  transition: border-color 0.15s ease, box-shadow 0.15s ease !important;
}
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div:hover {
  border-color: var(--border-strong) !important;
}
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div:focus-within {
  border-color: var(--red-bright) !important;
  box-shadow: 0 0 0 3px var(--red-soft) !important;
}
div[data-testid="stSelectbox"] div[data-baseweb="select"] span,
div[data-testid="stSelectbox"] div[data-baseweb="select"] input,
div[data-testid="stSelectbox"] div[data-baseweb="select"] [data-testid="stSelectboxVirtualDropdown"] {
  color: var(--text) !important;
}
div[data-testid="stSelectbox"] svg { fill: var(--text-muted) !important; color: var(--text-muted) !important; }

/* BaseWeb Portals & Tooltips */
div[data-baseweb="popover"],
div[data-baseweb="popover"] > div,
ul[data-baseweb="menu"],
div[role="listbox"],
div[data-testid="stTooltipContent"] {
  background: #131319 !important;
  border: 1px solid var(--border-strong) !important;
  border-radius: 12px !important;
  color: var(--text) !important;
  box-shadow: 0 16px 40px rgba(0, 0, 0, 0.78) !important;
}
ul[data-baseweb="menu"] li,
div[role="listbox"] li,
li[role="option"] {
  background: transparent !important;
  color: var(--text) !important;
  font-size: 0.87rem !important;
  border-radius: 8px !important;
  margin: 2px 4px !important;
}
li[role="option"]:hover,
li[role="option"][aria-selected="true"] {
  background: var(--red-soft) !important;
  color: #fff !important;
}
div[data-baseweb="calendar"],
div[data-baseweb="calendar"] * {
  background-color: #131319 !important;
  color: var(--text) !important;
}
div[data-baseweb="calendar"] [aria-selected="true"] {
  background-color: var(--red) !important;
  color: #fff !important;
  border-radius: 999px !important;
}

/* Category Pills */
div[data-testid="stPills"] { margin: 0 !important; width: 100% !important; }
div[data-testid="stPills"] > div { gap: 6px !important; }
div[data-testid="stPills"] button {
  background: var(--bg-elevated) !important;
  border: 1px solid var(--border) !important;
  color: var(--text-muted) !important;
  border-radius: 999px !important;
  padding: 0.30rem 0.80rem !important;
  min-height: 33px !important;
  font-size: 0.79rem !important;
  font-weight: 600 !important;
  transition: all 0.14s ease !important;
  white-space: nowrap !important;
}
div[data-testid="stPills"] button:hover {
  border-color: var(--red-border) !important;
  color: #fff !important;
  background: var(--bg-hover) !important;
}
div[data-testid="stPills"] button[data-testid="stBaseButton-pillsActive"],
div[data-testid="stPills"] button[kind="pillsActive"],
div[data-testid="stPills"] button[aria-pressed="true"],
div[data-testid="stPills"] button[aria-checked="true"],
div[data-testid="stPills"] button[data-active="true"] {
  background: linear-gradient(135deg, var(--red-bright), var(--red)) !important;
  border-color: var(--red-bright) !important;
  color: #fff !important;
  box-shadow: 0 3px 14px rgba(220, 38, 38, 0.38) !important;
}
div[data-testid="stPills"] button[data-testid="stBaseButton-pillsActive"] *,
div[data-testid="stPills"] button[kind="pillsActive"] *,
div[data-testid="stPills"] button[aria-pressed="true"] *,
div[data-testid="stPills"] button[aria-checked="true"] * {
  color: #fff !important;
}

/* Global Buttons */
div[data-testid="stButton"] button {
  border-radius: var(--radius-ctrl) !important;
  border: 1px solid var(--border) !important;
  background: var(--bg-elevated) !important;
  color: var(--text) !important;
  font-weight: 600 !important;
  transition: background 0.14s ease, border-color 0.14s ease, transform 0.1s ease !important;
}
div[data-testid="stButton"] button:hover:not(:disabled) {
  border-color: var(--red-bright) !important;
  background: var(--bg-hover) !important;
  color: #fff !important;
}
div[data-testid="stButton"] button:active:not(:disabled) { transform: scale(0.97); }
div[data-testid="stButton"] button:disabled {
  opacity: 0.40 !important;
  color: var(--text-dim) !important;
}
div[data-testid="stButton"] button[kind="primary"],
div[data-testid="stButton"] button[data-testid="stBaseButton-primary"],
div[data-testid="stFormSubmitButton"] button {
  background: linear-gradient(135deg, var(--red-bright), var(--red)) !important;
  border: 1px solid var(--red-bright) !important;
  color: #fff !important;
  box-shadow: 0 4px 16px rgba(220, 38, 38, 0.32) !important;
}
div[data-testid="stButton"] button[kind="primary"]:hover:not(:disabled),
div[data-testid="stButton"] button[data-testid="stBaseButton-primary"]:hover:not(:disabled) {
  background: linear-gradient(135deg, #f87171, var(--red-hover)) !important;
  border-color: #f87171 !important;
}
div[data-testid="stButton"] button[kind="primary"] *,
div[data-testid="stButton"] button[data-testid="stBaseButton-primary"] * {
  color: #fff !important;
}

/* -------------------------------------------------------------------------
   PURE HTML/CSS DEAL CARDS + ALIGNED HEART BUTTON
   ------------------------------------------------------------------------- */
div[data-testid="stHorizontalBlock"]:has(details.deal-card) {
  display: flex !important;
  flex-flow: row nowrap !important;
  align-items: flex-start !important;
  gap: 7px !important;
  width: 100% !important;
  margin: 0 !important;
}
div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:first-child {
  flex: 1 1 0 !important;
  min-width: 0 !important;
  width: auto !important;
}
div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child {
  flex: 0 0 48px !important;
  min-width: 48px !important;
  width: 48px !important;
}
div[data-testid="stHorizontalBlock"]:has(details.deal-card) [data-testid="stVerticalBlock"],
div[data-testid="stHorizontalBlock"]:has(details.deal-card) [data-testid="stElementContainer"],
div[data-testid="stHorizontalBlock"]:has(details.deal-card) [data-testid="stMarkdown"],
div[data-testid="stHorizontalBlock"]:has(details.deal-card) [data-testid="stMarkdownContainer"],
div[data-testid="stHorizontalBlock"]:has(details.deal-card) [data-testid="stButton"] {
  margin: 0 !important;
  padding: 0 !important;
  gap: 0 !important;
}
div[data-testid="stHorizontalBlock"]:has(details.deal-card) [data-testid="stMarkdownContainer"] p {
  margin: 0 !important;
}

details.deal-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  overflow: hidden;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.34);
  transition: border-color 0.15s ease, background 0.15s ease, box-shadow 0.15s ease;
  box-sizing: border-box;
  width: 100%;
}
details.deal-card:hover {
  border-color: var(--border-strong);
  background: #14141b;
}
details.deal-card[open] {
  border-color: rgba(239, 68, 68, 0.44);
  background: var(--bg-card-open);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.52);
}
details.deal-card.is-hot { border-left: 3px solid var(--red-bright); }
details.deal-card.is-liked { border-color: rgba(239, 68, 68, 0.38); }
details.deal-card > summary.deal-summary {
  list-style: none;
  cursor: pointer;
  min-height: 60px;
  padding: 9px 11px;
  box-sizing: border-box;
  display: flex;
  align-items: center;
  gap: 10px;
  user-select: none;
}
details.deal-card > summary.deal-summary::-webkit-details-marker { display: none; }
details.deal-card > summary.deal-summary::marker { display: none; content: ""; }

.d-score {
  flex: 0 0 46px;
  height: 36px;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 0.78rem;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
  border: 1px solid var(--border);
  background: var(--bg-inset);
  color: var(--text-dim);
}
.d-score.fire {
  background: linear-gradient(145deg, var(--red-bright), #991b1b);
  border-color: #f87171;
  color: #fff;
  box-shadow: 0 0 14px rgba(220, 38, 38, 0.40);
}
.d-score.good {
  background: var(--green-soft);
  border-color: var(--green-border);
  color: #4ade80;
}
.d-score.mid {
  background: rgba(161, 161, 170, 0.09);
  border-color: rgba(161, 161, 170, 0.24);
  color: #d4d4d8;
}
.d-score.low {
  background: var(--rose-soft);
  border-color: rgba(244, 63, 94, 0.28);
  color: var(--rose);
}

.d-main {
  flex: 1 1 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.d-title {
  font-size: 0.90rem;
  font-weight: 700;
  color: #fff;
  line-height: 1.24;
  overflow-wrap: anywhere;
}
.d-sub {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  font-size: 0.72rem;
  color: var(--text-muted);
  line-height: 1.15;
}
.d-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 6px;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.045);
  border: 1px solid rgba(255, 255, 255, 0.08);
  color: var(--text-muted);
  font-weight: 600;
  white-space: nowrap;
}
.d-pill.unit {
  background: var(--red-soft);
  border-color: rgba(239, 68, 68, 0.26);
  color: #fca5a5;
  font-variant-numeric: tabular-nums;
}
.d-pill.mkt { color: #e4e4e7; }

.d-right {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 8px;
}
.d-price {
  font-size: 0.97rem;
  font-weight: 800;
  color: #fff;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  letter-spacing: -0.02em;
}
.d-price.hot { color: #f87171; }
.d-chev {
  width: 16px; height: 16px;
  display: inline-flex; align-items: center; justify-content: center;
  color: var(--text-dim); font-size: 1.06rem; line-height: 1;
  transition: transform 0.18s ease, color 0.16s ease;
}
details.deal-card[open] .d-chev { transform: rotate(90deg); color: var(--red-bright); }

.deal-body {
  padding: 10px 12px 12px 12px;
  border-top: 1px solid var(--border);
  background: rgba(8, 8, 10, 0.56);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.d-orig { font-size: 0.78rem; color: var(--text-muted); font-style: italic; }
.d-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.d-tag {
  font-size: 0.72rem; font-weight: 600;
  padding: 3px 8px; border-radius: 999px;
  background: var(--bg-elevated);
  border: 1px solid var(--border);
  color: #d4d4d8;
  font-variant-numeric: tabular-nums;
}
.d-tag.unit { background: var(--red-soft); border-color: var(--red-border); color: #fecaca; }
.d-tag.liked { background: rgba(220, 38, 38, 0.22); border-color: var(--red-bright); color: #fff; }
.d-reason {
  padding: 8px 11px;
  border-radius: 10px;
  font-size: 0.81rem;
  line-height: 1.40;
  color: #f4f4f5;
  background: var(--bg-elevated);
  border: 1px solid var(--border);
  border-left: 3px solid var(--text-dim);
}
.d-reason.fire { border-left-color: var(--red-bright); background: rgba(220, 38, 38, 0.10); }
.d-reason.good { border-left-color: var(--green); background: rgba(34, 197, 94, 0.08); }
.d-reason.low { border-left-color: var(--rose); background: rgba(244, 63, 94, 0.09); }
.d-reason.none { color: var(--text-dim); font-style: italic; }

/* Aligned Heart Button (exact 60px matching collapsed summary) */
div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child button {
  width: 48px !important;
  height: 60px !important;
  min-height: 60px !important;
  padding: 0 !important;
  margin: 0 !important;
  border-radius: var(--radius-card) !important;
  font-size: 1.24rem !important;
  line-height: 1 !important;
  display: flex !important;
  align-items: center !important;
  justify-content: center !important;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.34) !important;
}
div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child button[kind="secondary"],
div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child button[data-testid="stBaseButton-secondary"] {
  background: var(--bg-card) !important;
  border: 1px solid var(--border) !important;
  color: var(--text-dim) !important;
}
div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child button[kind="secondary"]:hover,
div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child button[data-testid="stBaseButton-secondary"]:hover {
  border-color: var(--red-bright) !important;
  background: var(--red-soft) !important;
  color: var(--red-bright) !important;
}
div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child button[kind="primary"],
div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child button[data-testid="stBaseButton-primary"] {
  background: linear-gradient(145deg, var(--red-bright), #991b1b) !important;
  border: 1px solid #f87171 !important;
  color: #fff !important;
  box-shadow: 0 4px 16px rgba(220, 38, 38, 0.38) !important;
}

/* -------------------------------------------------------------------------
   FIXED FLOATING BOTTOM GLASS DOCK (STABLE 5-ICON BAR)
   ------------------------------------------------------------------------- */
div[data-testid="stHorizontalBlock"]:has(#dock-marker) {
  position: fixed !important;
  left: 50% !important;
  transform: translateX(-50%) !important;
  bottom: calc(16px + env(safe-area-inset-bottom, 0px)) !important;
  z-index: 999999 !important;
  display: flex !important;
  flex-flow: row nowrap !important;
  align-items: center !important;
  justify-content: center !important;
  width: max-content !important;
  max-width: calc(100vw - 24px) !important;
  height: 60px !important;
  min-height: 60px !important;
  box-sizing: border-box !important;
  padding: 6px 8px !important;
  margin: 0 !important;
  gap: 7px !important;
  background: rgba(13, 13, 17, 0.92) !important;
  backdrop-filter: blur(18px) !important;
  -webkit-backdrop-filter: blur(18px) !important;
  border: 1px solid rgba(239, 68, 68, 0.28) !important;
  border-radius: 999px !important;
  box-shadow: var(--shadow-dock) !important;
}
div[data-testid="stHorizontalBlock"]:has(#dock-marker) > div {
  flex: 0 0 46px !important;
  min-width: 46px !important;
  width: 46px !important;
  height: 46px !important;
  min-height: 46px !important;
  margin: 0 !important;
  padding: 0 !important;
  display: flex !important;
  align-items: center !important;
  justify-content: center !important;
}
div[data-testid="stHorizontalBlock"]:has(#dock-marker) [data-testid="stVerticalBlock"],
div[data-testid="stHorizontalBlock"]:has(#dock-marker) [data-testid="stElementContainer"],
div[data-testid="stHorizontalBlock"]:has(#dock-marker) [data-testid="stButton"] {
  margin: 0 !important;
  padding: 0 !important;
  gap: 0 !important;
  width: 46px !important;
  height: 46px !important;
  display: flex !important;
  align-items: center !important;
  justify-content: center !important;
}
div[data-testid="stHorizontalBlock"]:has(#dock-marker) button {
  width: 46px !important;
  height: 46px !important;
  min-height: 46px !important;
  padding: 0 !important;
  margin: 0 !important;
  border-radius: 50% !important;
  border: 1px solid rgba(255, 255, 255, 0.08) !important;
  background: rgba(255, 255, 255, 0.06) !important;
  color: #f4f4f5 !important;
  display: flex !important;
  align-items: center !important;
  justify-content: center !important;
  font-size: 1.18rem !important;
  line-height: 1 !important;
  transition: transform 0.14s ease, background 0.15s ease, border-color 0.15s ease !important;
}
div[data-testid="stHorizontalBlock"]:has(#dock-marker) button p,
div[data-testid="stHorizontalBlock"]:has(#dock-marker) button span {
  margin: 0 !important;
  line-height: 1 !important;
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  color: inherit !important;
}
div[data-testid="stHorizontalBlock"]:has(#dock-marker) button:hover:not(:disabled) {
  background: rgba(220, 38, 38, 0.22) !important;
  border-color: var(--red-bright) !important;
  transform: translateY(-2px) !important;
  color: #fff !important;
}
div[data-testid="stHorizontalBlock"]:has(#dock-marker) button[kind="primary"],
div[data-testid="stHorizontalBlock"]:has(#dock-marker) button[data-testid="stBaseButton-primary"] {
  background: linear-gradient(145deg, var(--red-bright), var(--red)) !important;
  border-color: #f87171 !important;
  color: #fff !important;
  box-shadow: 0 0 20px rgba(220, 38, 38, 0.56) !important;
}
div[data-testid="stHorizontalBlock"]:has(#dock-marker) button:disabled {
  opacity: 0.28 !important;
}

/* -------------------------------------------------------------------------
   DIALOGS, TABS, UPLOADER, ALERTS, EXPANDERS, PROGRESS, TOASTS
   ------------------------------------------------------------------------- */
div[data-testid="stModal"] > div > div,
div[data-testid="stDialog"] > div > div,
div[role="dialog"],
div[data-baseweb="modal"] [role="dialog"] {
  background: #101015 !important;
  border: 1px solid var(--border-strong) !important;
  border-top: 2px solid var(--red-bright) !important;
  border-radius: 18px !important;
  color: var(--text) !important;
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.86) !important;
}
div[role="dialog"] button[aria-label="Close"] { color: var(--text-muted) !important; }
div[role="dialog"] button[aria-label="Close"]:hover {
  color: var(--red-bright) !important;
  background: var(--red-soft) !important;
}

/* Tabs */
div[data-baseweb="tab-list"] {
  background: transparent !important;
  border-bottom: 1px solid var(--border) !important;
  gap: 8px !important;
}
button[data-baseweb="tab"] {
  background: transparent !important;
  color: var(--text-muted) !important;
  font-weight: 600 !important;
}
button[data-baseweb="tab"][aria-selected="true"] { color: #fff !important; }
div[data-baseweb="tab-highlight"] { background-color: var(--red-bright) !important; }

/* File Uploader (full dark skin including inner Browse button & uploaded chip) */
div[data-testid="stFileUploaderDropzone"] {
  background: var(--bg-inset) !important;
  border: 1.5px dashed rgba(239, 68, 68, 0.40) !important;
  border-radius: 14px !important;
  color: var(--text) !important;
}
div[data-testid="stFileUploaderDropzone"]:hover {
  border-color: var(--red-bright) !important;
  background: rgba(220, 38, 38, 0.06) !important;
}
div[data-testid="stFileUploaderDropzone"] button {
  background: var(--bg-elevated) !important;
  border: 1px solid var(--border-strong) !important;
  color: #fff !important;
  border-radius: 10px !important;
}
div[data-testid="stFileUploaderDropzone"] button:hover {
  border-color: var(--red-bright) !important;
  background: var(--red-soft) !important;
}
div[data-testid="stFileUploaderFile"] {
  background: var(--bg-elevated) !important;
  border: 1px solid var(--border) !important;
  border-radius: 10px !important;
  padding: 6px 10px !important;
}
div[data-testid="stFileUploaderFile"] * { color: var(--text) !important; }
div[data-testid="stFileUploaderDeleteBtn"] button { color: var(--text-muted) !important; }
div[data-testid="stFileUploaderDeleteBtn"] button:hover { color: var(--red-bright) !important; }

/* Radio & Checkbox */
div[data-testid="stRadio"] label,
div[data-testid="stCheckbox"] label { color: var(--text) !important; }
div[data-baseweb="radio"] div[aria-checked="true"],
input[type="radio"]:checked,
input[type="checkbox"]:checked { accent-color: var(--red-bright) !important; }

/* Alerts & Expanders */
div[data-testid="stAlert"] {
  background: var(--bg-elevated) !important;
  border: 1px solid var(--border) !important;
  border-left: 3px solid var(--red-bright) !important;
  border-radius: 12px !important;
  color: var(--text) !important;
}
div[data-testid="stAlert"] * { color: var(--text) !important; }
div[data-testid="stExpander"] details {
  background: var(--bg-elevated) !important;
  border: 1px solid var(--red-border) !important;
  border-radius: 12px !important;
}
div[data-testid="stExpander"] summary { color: #fca5a5 !important; font-weight: 600 !important; }
div[data-testid="stExpander"] [data-testid="stExpanderDetails"] {
  background: var(--bg-inset) !important;
  border-top: 1px solid var(--border) !important;
}

/* Progress Bar */
div[data-testid="stProgress"] [role="progressbar"],
div[data-testid="stProgressBar"] > div > div {
  background: #1f1f28 !important;
  border-radius: 999px !important;
}
div[data-testid="stProgress"] [role="progressbar"] > div,
div[data-testid="stProgressBar"] > div > div > div {
  background: linear-gradient(90deg, var(--red), var(--red-bright)) !important;
  border-radius: 999px !important;
}

/* Toasts */
div[data-testid="stToast"] {
  background: #14141b !important;
  border: 1px solid var(--red-border) !important;
  border-left: 3px solid var(--red-bright) !important;
  border-radius: 12px !important;
  color: #fff !important;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.74) !important;
}

/* Dataframe */
div[data-testid="stDataFrame"] {
  border: 1px solid var(--border) !important;
  border-radius: 12px !important;
  overflow: hidden !important;
}

/* Accessibility focus rings */
button:focus-visible, summary:focus-visible {
  outline: 2px solid var(--red-bright) !important;
  outline-offset: 2px !important;
}

/* -------------------------------------------------------------------------
   MOBILE POLISH (<= 640px)
   ------------------------------------------------------------------------- */
@media (max-width: 640px) {
  .block-container,
  [data-testid="stMainBlockContainer"],
  [data-testid="stAppViewBlockContainer"] {
    padding: 0.55rem 0.50rem 110px !important;
  }
  .hero-header {
    flex-direction: column;
    align-items: flex-start;
    padding: 11px 13px;
    gap: 8px;
  }
  .hero-logo { width: 34px; height: 34px; font-size: 0.95rem; }
  .hero-title { font-size: 0.99rem; }
  .hero-stats { width: 100%; justify-content: flex-start; flex-wrap: wrap; }
  .date-pill { padding: 0 9px; font-size: 0.77rem; gap: 6px; }
  div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) > div:first-child,
  div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) > div:last-child {
    flex: 0 0 36px !important; min-width: 36px !important; width: 36px !important;
  }
  div[data-testid="stHorizontalBlock"]:has(.date-pill):not(:has(#top-bar-marker)) button {
    width: 36px !important;
  }
  div[data-testid="stHorizontalBlock"]:has(#toolbar-marker) > div:last-child {
    flex: 0 0 116px !important; min-width: 116px !important; width: 116px !important;
  }
  div[data-testid="stPills"] > div,
  div[data-testid="stPills"] div[data-baseweb="button-group"],
  div[data-testid="stPills"] div[role="group"] {
    flex-wrap: nowrap !important;
    overflow-x: auto !important;
    -webkit-overflow-scrolling: touch !important;
    padding-bottom: 4px !important;
    scrollbar-width: none !important;
  }
  div[data-testid="stPills"] > div::-webkit-scrollbar,
  div[data-testid="stPills"] div[data-baseweb="button-group"]::-webkit-scrollbar,
  div[data-testid="stPills"] div[role="group"]::-webkit-scrollbar { display: none !important; }
  .results-strip { padding: 5px 8px; }
  .legend-row { gap: 7px; }
  details.deal-card > summary.deal-summary { padding: 8px 9px; gap: 8px; min-height: 58px; }
  .d-score { flex: 0 0 42px; height: 34px; font-size: 0.74rem; }
  .d-title { font-size: 0.85rem; }
  .d-price { font-size: 0.90rem; }
  div[data-testid="stHorizontalBlock"]:has(details.deal-card) { gap: 6px !important; }
  div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child {
    flex: 0 0 44px !important; min-width: 44px !important; width: 44px !important;
  }
  div[data-testid="stHorizontalBlock"]:has(details.deal-card) > div:last-child button {
    width: 44px !important; height: 58px !important; min-height: 58px !important; font-size: 1.15rem !important;
  }
  div[data-testid="stHorizontalBlock"]:has(#dock-marker) {
    bottom: calc(12px + env(safe-area-inset-bottom, 0px)) !important;
    height: 56px !important; min-height: 56px !important;
    padding: 5px 7px !important; gap: 5px !important;
  }
  div[data-testid="stHorizontalBlock"]:has(#dock-marker) > div,
  div[data-testid="stHorizontalBlock"]:has(#dock-marker) [data-testid="stVerticalBlock"],
  div[data-testid="stHorizontalBlock"]:has(#dock-marker) [data-testid="stElementContainer"],
  div[data-testid="stHorizontalBlock"]:has(#dock-marker) [data-testid="stButton"],
  div[data-testid="stHorizontalBlock"]:has(#dock-marker) button {
    width: 44px !important; min-width: 44px !important;
    height: 44px !important; min-height: 44px !important;
    flex: 0 0 44px !important;
  }
}
</style>"""

st.markdown(APP_CSS, unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# PYDANTIC SCHEMAS (used for strict Gemini JSON output)
# ---------------------------------------------------------------------------
class Meta(BaseModel):
    market: str
    folder_date: str


class Deal(BaseModel):
    product_name_tr: str
    original_name: str
    category: str
    deal_price: float
    unit_size: str = ""
    price_per_kg_or_l: str = ""


class Deals(BaseModel):
    deals: list[Deal]


class Score(BaseModel):
    row_index: int
    priority_score: int = Field(ge=1, le=10)
    score_reason_tr: str


class Scores(BaseModel):
    scores: list[Score]


# ---------------------------------------------------------------------------
# PURE HELPERS: DATES, MARKETS, CATEGORIES, UNIT PRICES
# ---------------------------------------------------------------------------
KNOWN_BRAND_COUNTRIES = {
    "lidl": "NL",
    "aldi": "NL",
    "albert heijn": "NL",
    "ah": "NL",
    "jumbo": "NL",
    "plus": "NL",
    "dirk": "NL",
    "nettorama": "NL",
    "jan linders": "NL",
    "hoogvliet": "NL",
    "dekamarkt": "NL",
    "vomar": "NL",
    "coop": "NL",
    "spar": "NL",
    "edeka": "DE",
    "rewe": "DE",
    "kaufland": "DE",
    "netto": "DE",
    "penny": "DE",
    "dm": "DE",
    "rossmann": "DE",
}

ALDI_SUD_RE = re.compile(
    r"(?i)^aldi[\s\-_]*(?:süd|sud|sued)(?:\s+(?:deutschland|nederland|nl|de|be))?$"
)


def parse_date(s) -> Optional[date]:
    if isinstance(s, date) and not isinstance(s, datetime):
        return s
    if isinstance(s, datetime):
        return s.date()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(str(s).strip(), fmt).date()
        except ValueError:
            continue
    return None


def dmy(d: date) -> str:
    return d.strftime("%d-%m-%Y")


def norm_category(s) -> str:
    s = str(s or "").strip().lower()
    for c in CATEGORIES[1:]:
        if s == c.lower():
            return c
    for term, category in [
        ("meat", "Et ve Balık"),
        ("balık", "Et ve Balık"),
        ("balik", "Et ve Balık"),
        ("et", "Et ve Balık"),
        ("meyve", "Meyve ve Sebze"),
        ("sebze", "Meyve ve Sebze"),
        ("produce", "Meyve ve Sebze"),
        ("dairy", "Süt Ürünleri ve Peynir"),
        ("peynir", "Süt Ürünleri ve Peynir"),
        ("süt", "Süt Ürünleri ve Peynir"),
        ("snack", "Atıştırmalık ve İçecek"),
        ("içecek", "Atıştırmalık ve İçecek"),
        ("icecek", "Atıştırmalık ve İçecek"),
        ("gıda", "Diğer Gıda"),
        ("gida", "Diğer Gıda"),
        ("diğer", "Diğer"),
        ("diger", "Diğer"),
    ]:
        if s == term or re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", s):
            return category
    return "Diğer Gıda"


def market_name(s, existing_markets: Optional[list[str]] = None) -> str:
    clean = re.sub(r"\s+", " ", str(s or "")).strip()
    if not clean or clean.lower() == ALL.lower():
        return "Bilinmeyen Market"

    # Explicit user rule: Aldi Süd (any spelling/country suffix) is always Aldi NL.
    # Applied BEFORE existing_markets check so legacy "Aldi Süd" rows unify cleanly.
    if ALDI_SUD_RE.match(clean):
        return "Aldi NL"

    if existing_markets:
        for km in existing_markets:
            if km.lower() == clean.lower() and not ALDI_SUD_RE.match(km):
                return km

    brands_re = "|".join(
        sorted((re.escape(k) for k in KNOWN_BRAND_COUNTRIES), key=len, reverse=True)
    )
    m = re.match(
        rf"(?i)^({brands_re})(?:[\s\-_]+(?:süd|sud|sued|nord|deutschland|nederland))?(?:\s+(NL|DE|BE))?$",
        clean,
    )
    if m:
        raw_brand = m.group(1).lower()
        brand = "Albert Heijn" if raw_brand == "ah" else raw_brand.title()
        if raw_brand == "dm":
            brand = "dm"
        country = (m.group(2) or KNOWN_BRAND_COUNTRIES[raw_brand]).upper()
        if not m.group(2):
            cl = clean.lower()
            if "deutschland" in cl or "nord" in cl:
                country = "DE"
            elif "nederland" in cl or raw_brand == "aldi":
                country = "NL"
        normalized = f"{brand} {country}"
    else:
        normalized = clean

    if existing_markets:
        for km in existing_markets:
            if km.lower() == normalized.lower() and not ALDI_SUD_RE.match(km):
                return km
    return normalized


def price_number(s) -> Optional[float]:
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        n = float(s)
        return n if math.isfinite(n) and n > 0 else None
    text = str(s or "").replace("€", "").replace("EUR", "").replace(" ", "").strip()
    if not text or text.lower() in ("nan", "none"):
        return None
    if "," in text and "." in text:
        text = (
            text.replace(".", "").replace(",", ".")
            if text.rfind(",") > text.rfind(".")
            else text.replace(",", "")
        )
    else:
        text = text.replace(",", ".")
    try:
        n = float(text)
        return n if math.isfinite(n) and n > 0 else None
    except ValueError:
        return None


def _unit_factor_and_kind(u: str) -> tuple[int, str]:
    factor = 1000 if u in ("g", "gr", "ml") else 100 if u == "cl" else 10 if u == "dl" else 1
    kind = "kg" if u in ("kg", "kilo", "g", "gr") else "L"
    return factor, kind


def normalized_unit_price(deal_price, unit_size, printed) -> tuple[Optional[float], str]:
    """Return (EUR per kg/L, unit). Printed per-unit price takes precedence (handles drained weight)."""
    unit_re = r"kilo|kg|liter|litre|ltr|lt|gr|g|ml|cl|dl|l"
    p = str(printed or "").lower().replace(" ", "")

    if p and p not in ("nan", "none"):
        m = re.search(rf"€?(\d+(?:[.,]\d+)?)€?(?:/|per|p\.)(\d+(?:[.,]\d+)?)?({unit_re})\b", p)
        if m:
            v = price_number(m.group(1))
            q = price_number(m.group(2)) if m.group(2) else 1.0
            if v and q:
                factor, kind = _unit_factor_and_kind(m.group(3))
                val = round(v / q * factor, 2)
                if 0.02 <= val <= 250:
                    return val, kind

        m2 = re.search(rf"(\d+(?:[.,]\d+)?)?({unit_re})[:=]?(?:€(\d+(?:[.,]\d+)?)|(\d+(?:[.,]\d+)?)€)", p)
        if m2:
            q = price_number(m2.group(1)) if m2.group(1) else 1.0
            v = price_number(m2.group(3) or m2.group(4))
            if v and q:
                factor, kind = _unit_factor_and_kind(m2.group(2))
                val = round(v / q * factor, 2)
                if 0.02 <= val <= 250:
                    return val, kind

    s = str(unit_size or "").lower().strip()
    if not s or s in ("nan", "none"):
        return None, ""
    if re.search(r"(?:kg|kilo|g|gr|ml|cl|dl|l)\s*[-–]\s*\d", s) or re.search(
        rf"\d\s*[-–]\s*\d+(?:[.,]\d+)?\s*(?:{unit_re})\b", s
    ):
        return None, ""

    m = re.search(rf"\(\s*(\d+(?:[.,]\d+)?)\s*({unit_re})\s*\)", s)
    multiplier = 1
    if not m:
        m = re.search(rf"(?:(\d+)\s*[x×*]\s*)?(\d+(?:[.,]\d+)?)\s*({unit_re})\b", s)
        if not m:
            return None, ""
        multiplier = int(m.group(1) or 1)
        qty, unit = price_number(m.group(2)), m.group(3)
    else:
        qty, unit = price_number(m.group(1)), m.group(2)

    dp = price_number(deal_price)
    if not dp or not qty or multiplier < 1:
        return None, ""
    factor, kind = _unit_factor_and_kind(unit)
    value = round(dp * factor / (qty * multiplier), 2)
    if not 0.02 <= value <= 250:
        return None, ""
    return value, kind


# ---------------------------------------------------------------------------
# FAST DATAFRAME NORMALIZATION (precomputes unit price, search blob & dates)
# ---------------------------------------------------------------------------
INTERNAL_COLS = ["_date", "_unit_val", "_unit_kind", "_unit_txt", "_search"]


def normalize_df(raw: pd.DataFrame) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=COLS + INTERNAL_COLS)
    df = raw.copy()
    for c in COLS:
        if c not in df.columns:
            df[c] = ""
    df = df[COLS].copy()

    # Robust price parsing (handles European comma strings safely)
    df["deal_price"] = df["deal_price"].map(price_number)
    df["priority_score"] = pd.to_numeric(df["priority_score"], errors="coerce")
    df.loc[(df["priority_score"] < 1) | (df["priority_score"] > 10), "priority_score"] = float("nan")

    for c in (
        "market",
        "folder_date",
        "product_name_tr",
        "original_name",
        "category",
        "unit_size",
        "price_per_kg_or_l",
        "score_reason_tr",
    ):
        df[c] = df[c].fillna("").astype(str).str.strip().replace({"nan": "", "None": ""})

    df["is_liked"] = df["is_liked"].astype(str).str.strip().str.lower().isin(
        ["true", "1", "1.0", "yes", "evet"]
    )
    df["market"] = df["market"].map(market_name)
    df["category"] = df["category"].map(norm_category)

    df = df[df["deal_price"].notna() & df["deal_price"].ge(MIN_PRICE)].reset_index(drop=True)
    df["deal_price"] = df["deal_price"].astype(float).round(2)

    # Precompute expensive fields ONCE per load/refresh
    df["_date"] = df["folder_date"].map(parse_date)
    unit_pairs = [
        normalized_unit_price(p, us, pr)
        for p, us, pr in zip(df["deal_price"], df["unit_size"], df["price_per_kg_or_l"])
    ]
    df["_unit_val"] = [u[0] for u in unit_pairs]
    df["_unit_kind"] = [u[1] for u in unit_pairs]
    df["_unit_txt"] = [
        f"€{u[0]:.2f}/{u[1]}" if u[0] is not None else "" for u in unit_pairs
    ]
    df["_search"] = (
        df["product_name_tr"].str.lower()
        + " "
        + df["original_name"].str.lower()
        + " "
        + df["market"].str.lower()
        + " "
        + df["score_reason_tr"].str.lower()
    )
    return df


# ---------------------------------------------------------------------------
# GOOGLE SHEETS & GEMINI CLIENTS (WITH HARD TIMEOUTS)
# ---------------------------------------------------------------------------
@st.cache_resource
def gsheets():
    return st.connection("gsheets", type=GSheetsConnection)


@st.cache_resource
def gemini():
    api_key = st.secrets["GEMINI_API_KEY"]
    try:
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=API_TIMEOUT_MS),
        )
    except Exception:
        return genai.Client(api_key=api_key)


@st.cache_data(ttl=300, show_spinner=False)
def read_sheet() -> pd.DataFrame:
    raw = gsheets().read(worksheet="deals", ttl=0)
    return normalize_df(raw)


def _df_for_sheet(df: pd.DataFrame) -> pd.DataFrame:
    out = df[COLS].copy()
    out["deal_price"] = out["deal_price"].map(price_number)
    out = out[out["deal_price"].notna() & out["deal_price"].ge(MIN_PRICE)].copy()
    out["deal_price"] = out["deal_price"].astype(float).round(2)
    out["priority_score"] = pd.to_numeric(out["priority_score"], errors="coerce").apply(
        lambda x: int(max(1, min(10, round(x)))) if pd.notna(x) else ""
    )
    out["is_liked"] = out["is_liked"].astype(bool)
    out["market"] = out["market"].map(market_name)
    out["category"] = out["category"].map(norm_category)
    for c in (
        "folder_date",
        "product_name_tr",
        "original_name",
        "unit_size",
        "price_per_kg_or_l",
        "score_reason_tr",
    ):
        out[c] = out[c].fillna("").astype(str).str.strip().replace({"nan": "", "None": ""})
    return out


def save_sheet(df: pd.DataFrame) -> pd.DataFrame:
    out = _df_for_sheet(df)
    last_err = None
    for attempt in range(2):
        try:
            gsheets().update(worksheet="deals", data=out)
            read_sheet.clear()
            return out
        except Exception as e:
            last_err = e
            if attempt == 0:
                time.sleep(1.2)
    raise last_err


def refresh():
    read_sheet.clear()
    st.session_state.df = read_sheet().copy()
    st.session_state.dirty = set()
    st.session_state.unsaved_scores = False


# ---------------------------------------------------------------------------
# FAST, NON-HANGING, LENIENT-PARSING GEMINI WRAPPER
# ---------------------------------------------------------------------------
def _extract_json_block(text: str) -> str:
    s = str(text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end > start:
        return s[start : end + 1]
    return s


def _salvage_deals_json(raw_text: str) -> list[dict]:
    """Rescues valid deal objects even if 1 item in a page fails strict Pydantic typing."""
    try:
        data = json.loads(_extract_json_block(raw_text))
    except Exception:
        return []
    items = data.get("deals") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        p = price_number(item.get("deal_price"))
        name_tr = str(item.get("product_name_tr") or "").strip()
        if p is None or p < MIN_PRICE or not name_tr:
            continue
        out.append(
            {
                "product_name_tr": name_tr,
                "original_name": str(item.get("original_name") or "").strip() or name_tr,
                "category": norm_category(item.get("category")),
                "deal_price": round(p, 2),
                "unit_size": str(item.get("unit_size") or "").strip(),
                "price_per_kg_or_l": str(item.get("price_per_kg_or_l") or "").strip(),
            }
        )
    return out


def _salvage_scores_json(raw_text: str) -> list[tuple[int, int, str]]:
    """Rescues valid (row_index, priority_score, reason) tuples even if 1 score is out of range."""
    try:
        data = json.loads(_extract_json_block(raw_text))
    except Exception:
        return []
    items = data.get("scores") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(float(item.get("row_index")))
            sc = float(item.get("priority_score"))
            if not math.isfinite(sc):
                continue
            sc_int = max(1, min(10, int(round(sc))))
            reason = str(item.get("score_reason_tr") or "").strip()
            out.append((idx, sc_int, reason))
        except Exception:
            continue
    return out


def _thinking_cfg_for(mode: str):
    if mode == "minimal":
        return types.ThinkingConfig(thinking_level="minimal")
    if mode == "budget0":
        return types.ThinkingConfig(thinking_budget=0)
    if mode == "low":
        return types.ThinkingConfig(thinking_level="low")
    return None


def _thinking_candidates(model: str) -> list[str]:
    with _THINK_LOCK:
        cached = _MODEL_THINK_MODE.get(model)
    base = ["minimal", "budget0", "low", "none"] if model == STRONG else ["minimal", "budget0", "none"]
    if cached and cached in base:
        return [cached] + [m for m in base if m != cached]
    return base


def _is_thinking_error(err_text: str) -> bool:
    u = err_text.upper()
    return ("THINK" in u) and any(x in u for x in ("400", "INVALID_ARGUMENT", "UNSUPPORTED", "NOT SUPPORTED", "UNKNOWN"))


def _is_transient_error(err_text: str) -> bool:
    u = err_text.upper()
    return any(
        x in u
        for x in (
            "429",
            "500",
            "502",
            "503",
            "504",
            "UNAVAILABLE",
            "TIMEOUT",
            "TIMED OUT",
            "DEADLINE_EXCEEDED",
            "RESOURCE_EXHAUSTED",
            "OVERLOADED",
            "BOŞ MODEL",
            "CONNECTION",
        )
    )


def call_ai_raw(
    model: str,
    contents,
    schema,
    max_tokens: int = 8192,
    deadline: Optional[float] = None,
) -> str:
    """Fast Gemini call with zero/minimal thinking, adaptive fallback, and strict deadline."""
    last_err = None
    modes = _thinking_candidates(model)

    for attempt in range(MAX_ATTEMPTS):
        if deadline is not None and time.monotonic() >= deadline - 1.0:
            raise TimeoutError("İşlem süre sınırı aşıldı")

        mode_idx = 0
        while mode_idx < len(modes):
            if deadline is not None and time.monotonic() >= deadline - 1.0:
                raise TimeoutError("İşlem süre sınırı aşıldı")
            mode = modes[mode_idx]
            try:
                cfg_kwargs = {
                    "response_mime_type": "application/json",
                    "response_schema": schema,
                    "temperature": 0.0,
                    "max_output_tokens": max_tokens,
                }
                tc = _thinking_cfg_for(mode)
                if tc is not None:
                    cfg_kwargs["thinking_config"] = tc
                cfg = types.GenerateContentConfig(**cfg_kwargs)
                response = gemini().models.generate_content(
                    model=model,
                    contents=contents,
                    config=cfg,
                )
                try:
                    raw_text = response.text
                except Exception:
                    raw_text = None
                if not raw_text:
                    raise ValueError("Boş model yanıtı")
                with _THINK_LOCK:
                    _MODEL_THINK_MODE[model] = mode
                return raw_text
            except Exception as e:
                last_err = e
                err_str = str(e)
                if _is_thinking_error(err_str) and mode_idx + 1 < len(modes):
                    mode_idx += 1
                    continue
                if not _is_transient_error(err_str) or attempt == MAX_ATTEMPTS - 1:
                    raise last_err
                sleep_s = min(4.0, 1.4 * (attempt + 1) + random.random() * 0.6)
                if deadline is not None:
                    sleep_s = min(sleep_s, max(0.0, deadline - time.monotonic() - 1.5))
                if sleep_s > 0:
                    time.sleep(sleep_s)
                break
    raise last_err or RuntimeError("Model çağrısı başarısız")


def call_ai(model: str, contents, schema, max_tokens: int = 8192, deadline: Optional[float] = None):
    raw = call_ai_raw(model, contents, schema, max_tokens=max_tokens, deadline=deadline)
    return schema.model_validate_json(_extract_json_block(raw))


# ---------------------------------------------------------------------------
# PDF PARSING (PARALLEL, NON-HANGING, WITH HEARTBEAT)
# ---------------------------------------------------------------------------
def page_jpeg(page: fitz.Page, width: int = 1350) -> bytes:
    scale = min(width / max(page.rect.width, 1), 2200 / max(page.rect.height, 1))
    return page.get_pixmap(
        matrix=fitz.Matrix(scale, scale),
        colorspace=fitz.csRGB,
        alpha=False,
    ).tobytes("jpeg", jpg_quality=78)


def detect_meta(pdf: bytes, markets: list[str]) -> tuple[str, date, int]:
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        if not len(doc):
            raise ValueError("PDF boş")
        images = [
            types.Part.from_bytes(data=page_jpeg(doc[i], 1000), mime_type="image/jpeg")
            for i in range(min(2, len(doc)))
        ]
        n = len(doc)
    prompt = (
        f"Identify supermarket, NL/DE country, and flyer START date DD-MM-YYYY. "
        f"Today {dmy(date.today())}. Known markets: {markets}. "
        f"Note: Treat 'Aldi Süd', 'Aldi-Süd', 'Aldi Sud', 'Aldi Sued' as 'Aldi NL'. "
        f"Never return the ending date."
    )
    deadline = time.monotonic() + 55.0
    result = call_ai(LITE, images + [prompt], Meta, max_tokens=512, deadline=deadline)
    dt = parse_date(result.folder_date) or date.today()
    if abs((dt - date.today()).days) > 180:
        dt = min(
            (
                dt.replace(year=y)
                for y in (date.today().year - 1, date.today().year, date.today().year + 1)
                if not (dt.month == 2 and dt.day == 29 and y % 4)
            ),
            key=lambda x: abs((x - date.today()).days),
        )
    return market_name(result.market, markets), dt, n


EXTRACT_PROMPT = """Read ALL actual paid supermarket offers on the supplied flyer page, including food and non-food.
CRITICAL: Return only products with a clearly visible final CASH price of at least EUR 0.10. Never infer or invent a price.
Skip coupon-only, loyalty points, stamps, free with points, deposit/Pfand, zero-price rewards, 'gratis' without a payable offer, crossed-out regular prices, and items without explicit cash price.
For multi-buy offers record TOTAL paid amount and TOTAL quantity (2 voor €5 for 500g packs => 5.00, 2x500g).
1+1 gratis: only if a clear paid cash price is printed; total quantity 2x.
Extract the exact Dutch/German original name, short Turkish translation, and category.
Categories: Et ve Balık; Meyve ve Sebze; Süt Ürünleri ve Peynir; Atıştırmalık ve İçecek; Diğer Gıda; Diğer.
Use empty string for unknown quantity or unit price. Never treat a number from another product as this product's price.
For printed per 100g/100ml unit price convert to per kg/L. Never include free coupons as paid products."""


def _heartbeat_html(label: str, done: int, total: int, elapsed: float, ok: int, errs: int) -> str:
    return (
        '<div class="job-card">'
        '<span style="display:inline-flex;align-items:center;gap:8px;">'
        '<span class="job-pulse"></span>'
        f'<span><strong>{html.escape(label)}</strong> • {done}/{total}</span>'
        '</span>'
        f'<span>{ok} ok • {errs} hata • {elapsed:.0f} sn</span>'
        '</div>'
    )


def extract_pdf(pdf: bytes, progress, status_box) -> tuple[list[dict], list[str]]:
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        pages = [page_jpeg(doc[i]) for i in range(len(doc))]
    total_pages = max(1, len(pages))
    t0 = time.monotonic()
    deadline = t0 + PARSE_JOB_TIMEOUT

    def work(i: int):
        try:
            raw = call_ai_raw(
                LITE,
                [types.Part.from_bytes(data=pages[i], mime_type="image/jpeg"), EXTRACT_PROMPT],
                Deals,
                max_tokens=10000,
                deadline=deadline,
            )
            try:
                parsed = Deals.model_validate_json(_extract_json_block(raw))
                deals = [d.model_dump() for d in parsed.deals]
            except Exception:
                deals = _salvage_deals_json(raw)
                if not deals:
                    raise ValueError("Sayfa JSON yanıtı ayrıştırılamadı")
            return i, deals, None
        except Exception as e:
            return i, [], str(e)[:120]

    results: dict[int, list[dict]] = {}
    failures: list[str] = []
    done = 0
    ok_deals = 0

    pool = ThreadPoolExecutor(max_workers=min(PARSE_WORKERS, total_pages))
    try:
        future_map = {pool.submit(work, i): i for i in range(len(pages))}
        pending = set(future_map.keys())
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                for fut in pending:
                    page_idx = future_map[fut]
                    failures.append(f"Sayfa {page_idx + 1}: süre sınırı aşıldı")
                    fut.cancel()
                break
            finished, pending = wait(pending, timeout=min(1.0, max(0.2, remaining)), return_when=FIRST_COMPLETED)
            for fut in finished:
                page_idx = future_map[fut]
                done += 1
                try:
                    i, deals, err = fut.result()
                except Exception as e:
                    i, deals, err = page_idx, [], str(e)[:120]
                results[i] = deals
                ok_deals += len(deals)
                if err:
                    failures.append(f"Sayfa {i + 1}: {err}")
            elapsed = time.monotonic() - t0
            progress.progress(min(1.0, done / total_pages), text=f"PDF okunuyor: {done}/{len(pages)} sayfa")
            status_box.markdown(
                _heartbeat_html("Sayfa Tarama", done, len(pages), elapsed, ok_deals, len(failures)),
                unsafe_allow_html=True,
            )
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    rows = []
    for i in sorted(results):
        for d in results[i]:
            price = price_number(d.get("deal_price"))
            name_tr = str(d.get("product_name_tr", "")).strip()
            if price is None or price < MIN_PRICE or not name_tr:
                continue
            unit_sz = str(d.get("unit_size", "")).strip()
            val, unit = normalized_unit_price(price, unit_sz, d.get("price_per_kg_or_l", ""))
            rows.append(
                {
                    "product_name_tr": name_tr,
                    "original_name": str(d.get("original_name", "")).strip() or name_tr,
                    "category": norm_category(d.get("category")),
                    "deal_price": round(price, 2),
                    "unit_size": unit_sz,
                    "price_per_kg_or_l": f"€{val:.2f}/{unit}" if val is not None else "",
                }
            )
    return rows, failures


# ---------------------------------------------------------------------------
# MULTILINGUAL SIMILARITY & FAST CANDIDATE PRECOMPUTATION
# ---------------------------------------------------------------------------
SYNONYMS = {
    "gehakt": "kıyma",
    "hackfleisch": "kıyma",
    "hack": "kıyma",
    "rundergehakt": "dana kıyma",
    "rind": "dana",
    "rund": "dana",
    "rundvlees": "dana",
    "beef": "dana",
    "kalb": "dana",
    "schwein": "domuz",
    "varken": "domuz",
    "pork": "domuz",
    "hähnchen": "tavuk",
    "huhn": "tavuk",
    "kip": "tavuk",
    "chicken": "tavuk",
    "pute": "hindi",
    "puten": "hindi",
    "aardappel": "patates",
    "aardappelen": "patates",
    "kartoffeln": "patates",
    "kartoffel": "patates",
    "apfel": "elma",
    "appel": "elma",
    "banane": "muz",
    "banaan": "muz",
    "tomaten": "domates",
    "tomaat": "domates",
    "gurke": "salatalık",
    "komkommer": "salatalık",
    "augurken": "turşu",
    "augurk": "turşu",
    "cornichons": "turşu",
    "pickles": "turşu",
    "essiggurken": "turşu",
    "eieren": "yumurta",
    "eier": "yumurta",
    "ei": "yumurta",
    "eierdoos": "yumurta",
    "milch": "süt",
    "melk": "süt",
    "kaas": "peynir",
    "käse": "peynir",
    "joghurt": "yoğurt",
    "yoghurt": "yoğurt",
    "chocolade": "çikolata",
    "schokolade": "çikolata",
    "chocola": "çikolata",
    "cola": "kola",
    "halb": "yarım",
    "half": "yarım",
    "halfomhalf": "karışık",
    "gemengd": "karışık",
    "gemischtes": "karışık",
    "gemengdgehakt": "karışık kıyma",
}
STOPWORDS = {
    "de", "het", "een", "der", "die", "das", "und", "mit", "van", "voor", "zum", "aus",
    "fresh", "frisch", "vers", "super", "actie", "angebot", "bio", "kg", "gram", "g",
    "ml", "liter", "l", "pack", "pak", "stuk", "stuks",
}


def tokens(s) -> set[str]:
    s = unicodedata.normalize("NFKC", str(s or "").lower()).replace("ß", "ss")
    s = re.sub(r"\d+(?:[.,]\d+)?\s*(?:kg|g|ml|cl|l)\b", " ", s)
    raw = re.findall(r"[^\W\d_]+", s, flags=re.UNICODE)
    out: set[str] = set()
    for w in raw:
        if len(w) <= 1 or w in STOPWORDS:
            continue
        mapped = SYNONYMS.get(w, w)
        for part in mapped.split():
            if len(part) > 1 and part not in STOPWORDS:
                out.add(part)
    return out


def _token_similarity(x: set[str], x_key: str, y: set[str], y_key: str) -> float:
    if not x or not y:
        return 0.0
    overlap = len(x & y) / min(len(x), len(y))
    fuzzy = SequenceMatcher(None, x_key, y_key).ratio()
    return 0.7 * overlap + 0.3 * fuzzy


def build_candidate_index(df: pd.DataFrame) -> dict:
    records = {}
    by_cat_unit: dict[tuple[str, str], list[int]] = {}
    has_precomputed = "_unit_val" in df.columns and "_unit_kind" in df.columns
    for i, r in df.iterrows():
        if has_precomputed:
            p, u = r["_unit_val"], r["_unit_kind"]
            if pd.isna(p):
                p = None
        else:
            p, u = normalized_unit_price(r["deal_price"], r["unit_size"], r["price_per_kg_or_l"])
        toks = tokens(f"{r['product_name_tr']} {r['original_name']}")
        t_key = " ".join(sorted(toks))
        rec = {
            "idx": i,
            "market": r["market"],
            "folder_date": r["folder_date"],
            "date": r["_date"],
            "cat": r["category"],
            "name_tr": r["product_name_tr"],
            "orig": r["original_name"],
            "price": p,
            "unit": u,
            "toks": toks,
            "tok_key": t_key,
        }
        records[i] = rec
        if p is not None and u in ("kg", "L"):
            by_cat_unit.setdefault((r["category"], u), []).append(i)
    return {"records": records, "by_cat_unit": by_cat_unit}


def candidate_context_fast(cand_index: dict, idx: int, limit: int = 5) -> str:
    row = cand_index["records"][idx]
    price, unit = row["price"], row["unit"]
    if price is None or unit not in ("kg", "L"):
        return "Birim fiyat yok."
    x, x_key = row["toks"], row["tok_key"]
    matches = []
    for j in cand_index["by_cat_unit"].get((row["cat"], unit), ()):
        if j == idx:
            continue
        other = cand_index["records"][j]
        if not (x & other["toks"]):
            continue
        sim = _token_similarity(x, x_key, other["toks"], other["tok_key"])
        if sim < 0.56:
            continue
        matches.append((sim, abs(other["price"] - price), other))
    matches.sort(key=lambda t: (-t[0], t[1]))
    lines = []
    for sim, _, other in matches[:limit]:
        direction = (
            "GELECEK"
            if row["date"] and other["date"] and other["date"] > row["date"]
            else "önceki/aynı"
        )
        lines.append(
            f"{other['market']} {other['folder_date']}({direction}): {other['name_tr']} €{other['price']:.2f}/{unit}"
        )
    return " | ".join(lines) if lines else "Benzer ürün yok."


# ---------------------------------------------------------------------------
# AUTO-FILTER & BULLETPROOF PARALLEL SCORING (LOCAL 1..N ID MAPPING)
# ---------------------------------------------------------------------------
def auto_filter(row) -> Optional[str]:
    if bool(row["is_liked"]):
        return None
    name = f"{row['product_name_tr']} {row['original_name']}".lower()
    if re.search(r"turşu|tursu|augurk|pickle|cornichon|essiggurk|yumurta|eieren|\beier\b|\bei\b", name):
        return None
    cat = row["category"]
    price = float(row["deal_price"])
    if "_unit_val" in row.index and "_unit_kind" in row.index:
        unit_price = None if pd.isna(row["_unit_val"]) else float(row["_unit_val"])
        unit = str(row["_unit_kind"] or "")
    else:
        unit_price, unit = normalized_unit_price(price, row["unit_size"], row["price_per_kg_or_l"])

    if cat == "Diğer":
        if price < 15 and re.search(
            r"\b(tişört|shirt|broek|pantolon|jeans|kazak|trui|pullover|hoodie|mont|jas|jacke|"
            r"sock|çorap|sokken|ayakkabı|schoen|schuh|ceket|elbise|jurk|kleid|sweater|fleece|"
            r"underwear|ondergoed|boxer|pijama|pyjama)\b",
            name,
        ):
            return None
        return "Otomatik: gıda dışı"
    if unit_price is None:
        return None
    if cat == "Et ve Balık" and unit == "kg" and unit_price > 14:
        return "Otomatik: et €14/kg üzerinde"
    if cat == "Meyve ve Sebze" and unit == "kg" and unit_price > 2:
        return "Otomatik: meyve/sebze €2/kg üzerinde"
    if (
        cat == "Atıştırmalık ve İçecek"
        and unit == "L"
        and re.search(r"\b(kola|cola|pepsi|fanta|sprite|gazoz|soda|limonade|limonata|ice tea|ijsthee|eistee)\b", name)
        and unit_price > 0.5
    ):
        return "Otomatik: içecek €0.50/L üzerinde"
    if (
        cat == "Süt Ürünleri ve Peynir"
        and unit == "L"
        and re.search(r"\b(süt|melk|milch|yoğurt|yoghurt|yogurt|joghurt|ayran|kefir)\b", name)
        and not re.search(
            r"peynir|kaas|käse|boter|butter|çikolata|chocola|schokolade|kokos|soja|haver|badem", name
        )
        and unit_price > 1
    ):
        return "Otomatik: süt/yoğurt €1/L üzerinde"
    return None


PREFERENCES = """Evaluate NL/DE grocery flyer deals (1=bad, 10=excellent). Be concise and direct.
Prioritize cheap staples, eggs, pickles, chocolate, meat, fruits, vegetables.
Targets: pork ~€6/kg (<€8 good); meat <€10/kg; vegetables <€1/kg (special up to €2/kg); potatoes <=€0.30/kg exceptional; cola <=€0.50/L; milk <=€1/L.
Compare similar products across supermarkets and flyer weeks. Future offers matter (recommend waiting if cheaper next week). Do NOT compare pork to beef, premium cuts to mince, or unrelated varieties. If a cheaper comparable exists, name its market and €/kg or €/L in score_reason_tr (max 10 Turkish words). Favor liked items only when unusually cheap."""


def _map_local_scores(
    parsed_items: list[tuple[int, int, str]],
    local_to_df: dict[int, int],
) -> dict[int, tuple[int, str]]:
    """Safely maps model-returned 1..N (or exact 0..N-1) local IDs back to DataFrame indices."""
    n = len(local_to_df)
    if not parsed_items or n == 0:
        return {}
    returned_key_set = {k for k, _, _ in parsed_items}
    # Check unambiguous 0-based {0..N-1} BEFORE partial 1-based matching to prevent off-by-one shifts
    if len(returned_key_set) == n and returned_key_set == set(range(0, n)):
        return {local_to_df[k + 1]: (sc, r) for k, sc, r in parsed_items}
    valid_one_based = {k: (sc, r) for k, sc, r in parsed_items if k in local_to_df}
    if valid_one_based:
        return {local_to_df[k]: v for k, v in valid_one_based.items()}
    return {}


def _is_splittable_error(err_text: str) -> bool:
    u = err_text.upper()
    non_splittable = (
        "429", "401", "403", "404", "RESOURCE_EXHAUSTED",
        "DEADLINE_EXCEEDED", "SÜRE SINIRI", "PERMISSION", "API_KEY", "NOT_FOUND",
    )
    return not any(x in u for x in non_splittable)


def score_dataframe(
    df: pd.DataFrame,
    active: date,
    all_dates: bool,
    only_unscored: bool,
    use_strong: bool,
    progress,
    status_box,
):
    out = df.copy()
    out["priority_score"] = pd.to_numeric(out["priority_score"], errors="coerce")
    out["category"] = out["category"].map(norm_category)

    if not all_dates:
        start, end = active - timedelta(days=14), active + timedelta(days=13)
        eligible = out.index[out["_date"].apply(lambda d: d is not None and start <= d <= end)].tolist()
    else:
        eligible = out.index.tolist()
    if only_unscored:
        eligible = [i for i in eligible if pd.isna(out.at[i, "priority_score"])]

    if not eligible:
        progress.progress(1.0, text="Puanlanacak ürün bulunamadı.")
        return out, {"ai": 0, "auto": 0, "failed": {}, "target": 0, "eligible": 0}

    auto_ids: set[int] = set()
    targets: list[int] = []
    for i in eligible:
        if "_unit_txt" in out.columns and not str(out.at[i, "price_per_kg_or_l"]).strip():
            ut = str(out.at[i, "_unit_txt"] or "")
            if ut:
                out.at[i, "price_per_kg_or_l"] = ut
        reason = auto_filter(out.loc[i])
        if reason:
            out.at[i, "priority_score"] = 5.0
            out.at[i, "score_reason_tr"] = reason
            auto_ids.add(i)
        else:
            targets.append(i)

    if not targets:
        progress.progress(1.0, text=f"Kural filtresi tamamlandı ({len(auto_ids)} otomatik puanlandı).")
        return out, {"ai": 0, "auto": len(auto_ids), "failed": {}, "target": 0, "eligible": len(eligible)}

    cand_index = build_candidate_index(out)
    by_cat: dict[str, list[int]] = {}
    for i in targets:
        cat = str(out.at[i, "category"])
        if cat not in CATEGORIES[1:]:
            cat = "Diğer Gıda"
            out.at[i, "category"] = cat
        by_cat.setdefault(cat, []).append(i)

    groups: list[tuple[str, list[int]]] = []
    for cat in CATEGORIES[1:]:
        cat_ids = by_cat.get(cat, [])
        if not cat_ids:
            continue
        cat_ids.sort(key=lambda i: cand_index["records"][i]["tok_key"])
        groups.extend((cat, cat_ids[k : k + SCORE_BATCH]) for k in range(0, len(cat_ids), SCORE_BATCH))

    t0 = time.monotonic()
    deadline = t0 + SCORE_JOB_TIMEOUT

    def worker(cat: str, ids: list[int]):
        model = STRONG if (use_strong and cat in ("Et ve Balık", "Meyve ve Sebze")) else LITE
        successes: dict[int, tuple[int, str]] = {}
        errors: dict[int, str] = {}

        def run_part(part: list[int], depth: int):
            if not part:
                return
            if time.monotonic() >= deadline - 1.5:
                for idx in part:
                    errors[idx] = "Süre sınırı aşıldı"
                return

            local_to_df = {k: idx for k, idx in enumerate(part, 1)}
            lines = []
            for local_id, df_idx in local_to_df.items():
                r = out.loc[df_idx]
                ut = str(r["_unit_txt"]) if "_unit_txt" in out.columns else ""
                lines.append(
                    f"item_id={local_id} | {r['market']} | {r['folder_date']} | "
                    f"{r['product_name_tr']} / {r['original_name']} | "
                    f"€{float(r['deal_price']):.2f} {r['unit_size']} | {ut}\n"
                    f"  Benzer: {candidate_context_fast(cand_index, df_idx)}"
                )
            prompt = (
                PREFERENCES
                + f"\n\nReturn EXACTLY {len(part)} items in JSON field 'scores'. "
                + f"For every item, set row_index equal to its exact integer item_id (1 to {len(part)}).\n\n"
                + "\n".join(lines)
            )
            try:
                raw = call_ai_raw(model, [prompt], Scores, max_tokens=6000, deadline=deadline)
                try:
                    parsed = Scores.model_validate_json(_extract_json_block(raw))
                    tuples = [(int(s.row_index), int(s.priority_score), str(s.score_reason_tr).strip()) for s in parsed.scores]
                except Exception:
                    tuples = _salvage_scores_json(raw)
                mapped = _map_local_scores(tuples, local_to_df)
                successes.update(mapped)

                missing = [idx for idx in part if idx not in successes]
                if missing:
                    if depth < 2 and len(part) > 1 and time.monotonic() < deadline - 4.0:
                        if len(missing) == len(part):
                            mid = len(part) // 2
                            run_part(part[:mid], depth + 1)
                            run_part(part[mid:], depth + 1)
                        else:
                            run_part(missing, depth + 1)
                    else:
                        for idx in missing:
                            errors[idx] = "Model ürüne eşleşen puan döndürmedi"
            except Exception as e:
                err_msg = str(e)[:120]
                if depth < 2 and len(part) > 1 and _is_splittable_error(err_msg) and time.monotonic() < deadline - 4.0:
                    mid = len(part) // 2
                    run_part(part[:mid], depth + 1)
                    run_part(part[mid:], depth + 1)
                else:
                    for idx in part:
                        if idx not in successes:
                            errors[idx] = err_msg

        run_part(ids, 0)
        return successes, errors

    ai_scored_ids: set[int] = set()
    failures: dict[int, str] = {}
    done_groups = 0
    total_groups = max(1, len(groups))

    pool = ThreadPoolExecutor(max_workers=min(SCORE_WORKERS, total_groups))
    try:
        future_map = {pool.submit(worker, cat, ids): ids for cat, ids in groups}
        pending = set(future_map.keys())
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                for fut in pending:
                    for idx in future_map[fut]:
                        if idx not in ai_scored_ids:
                            failures[idx] = "Süre sınırı aşıldı"
                    fut.cancel()
                break
            finished, pending = wait(pending, timeout=min(1.0, max(0.2, remaining)), return_when=FIRST_COMPLETED)
            for fut in finished:
                done_groups += 1
                group_ids = future_map[fut]
                try:
                    scored_map, err_map = fut.result()
                except Exception as e:
                    scored_map, err_map = {}, {idx: str(e)[:120] for idx in group_ids}
                for idx, (score, reason) in scored_map.items():
                    out.at[idx, "priority_score"] = float(score)
                    out.at[idx, "score_reason_tr"] = reason
                    ai_scored_ids.add(idx)
                for idx, err_msg in err_map.items():
                    if idx not in ai_scored_ids:
                        failures[idx] = err_msg
            elapsed = time.monotonic() - t0
            progress.progress(
                min(1.0, done_groups / total_groups),
                text=f"Puanlanıyor: {done_groups}/{len(groups)} grup",
            )
            status_box.markdown(
                _heartbeat_html(
                    "AI Puanlama",
                    done_groups,
                    len(groups),
                    elapsed,
                    len(ai_scored_ids) + len(auto_ids),
                    len(failures),
                ),
                unsafe_allow_html=True,
            )
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    for idx in targets:
        if idx not in ai_scored_ids and idx not in failures:
            failures[idx] = "İşlem tamamlanamadı"

    return out, {
        "ai": len(ai_scored_ids),
        "auto": len(auto_ids),
        "failed": failures,
        "target": len(targets),
        "eligible": len(eligible),
    }


# ---------------------------------------------------------------------------
# VIEW & PURE HTML/CSS COMPONENT BUILDERS
# ---------------------------------------------------------------------------
def active_view(df: pd.DataFrame, market: str, day: date):
    if df.empty:
        return df.copy(), {}
    chosen = df if market == ALL else df[df["market"] == market]
    active = {}
    for m, grp in chosen.groupby("market"):
        dates = [d for d in grp["_date"].dropna().unique() if 0 <= (day - d).days < 7]
        if dates:
            active[m] = max(dates)
    if not active:
        return chosen.iloc[0:0].copy(), {}
    mask = chosen.apply(lambda r: r["market"] in active and r["_date"] == active[r["market"]], axis=1)
    return chosen[mask].copy(), active


def _score_tier(score_val) -> tuple[str, str]:
    if pd.isna(score_val):
        return "none", "—"
    s = int(round(float(score_val)))
    if s >= 9:
        return "fire", f"{s}/10"
    if s >= 7:
        return "good", f"{s}/10"
    if s >= 5:
        return "mid", f"{s}/10"
    return "low", f"{s}/10"


def build_hero_html(subtitle: str, deal_count: int, hot_count: int, liked_count: int) -> str:
    return (
        '<div class="hero-header">'
        '<div class="hero-brand">'
        '<div class="hero-logo">M</div>'
        '<div class="hero-titles">'
        '<div class="hero-title">MARKET <span>İNDİRİMLERİ</span></div>'
        f'<div class="hero-sub">{html.escape(subtitle)}</div>'
        '</div>'
        '</div>'
        '<div class="hero-stats">'
        f'<span class="stat-chip"><strong>{deal_count}</strong> ürün</span>'
        f'<span class="stat-chip hot"><strong>{hot_count}</strong> fırsat (8+)</span>'
        f'<span class="stat-chip liked">♥︎ <strong>{liked_count}</strong></span>'
        '</div>'
        '</div>'
    )


def build_results_strip_html(shown_count: int, total_count: int, sort_mode: str) -> str:
    return (
        '<div class="results-strip">'
        f'<span><strong>{shown_count}</strong> / {total_count} ürün • Sıra: <strong>{html.escape(sort_mode)}</strong></span>'
        '<span class="legend-row">'
        '<span class="leg-item"><span class="leg-dot fire"></span>9–10</span>'
        '<span class="leg-item"><span class="leg-dot good"></span>7–8</span>'
        '<span class="leg-item"><span class="leg-dot mid"></span>5–6</span>'
        '<span class="leg-item"><span class="leg-dot low"></span>1–4</span>'
        '</span>'
        '</div>'
    )


def build_empty_html(icon: str, title: str, subtitle: str) -> str:
    return (
        '<div class="empty-state">'
        f'<div class="empty-state-icon">{html.escape(icon)}</div>'
        f'<div class="empty-state-title">{html.escape(title)}</div>'
        f'<div class="empty-state-sub">{html.escape(subtitle)}</div>'
        '</div>'
    )


def build_deal_card_html(row: pd.Series) -> str:
    """Single-line escaped pure HTML <details> deal card (zero Markdown quirks, instant expand)."""
    score_val = row["priority_score"]
    tier, score_txt = _score_tier(score_val)
    is_hot = pd.notna(score_val) and float(score_val) >= 8
    is_liked = bool(row["is_liked"])

    name_tr = html.escape(str(row["product_name_tr"] or "").strip(), quote=True)
    orig = html.escape(str(row["original_name"] or "").strip(), quote=True)
    market = html.escape(str(row["market"] or "").strip(), quote=True)
    fdate = html.escape(str(row["folder_date"] or "").strip(), quote=True)
    cat = html.escape(str(row["category"] or "").strip(), quote=True)
    unit_sz = html.escape(str(row["unit_size"] or "").strip(), quote=True)
    price_txt = f"€{float(row['deal_price']):.2f}"
    ut = html.escape(str(row["_unit_txt"] or "").strip(), quote=True) if "_unit_txt" in row.index else ""
    reason_raw = str(row["score_reason_tr"] or "").strip()

    card_cls = "deal-card"
    if is_hot:
        card_cls += " is-hot"
    if is_liked:
        card_cls += " is-liked"

    sub_pills = [f'<span class="d-pill mkt">{market}</span>']
    if unit_sz:
        sub_pills.append(f'<span class="d-pill">{unit_sz}</span>')
    if ut:
        sub_pills.append(f'<span class="d-pill unit">{ut}</span>')

    body_tags = [
        f'<span class="d-tag">{market}</span>',
        f'<span class="d-tag">{fdate}</span>',
        f'<span class="d-tag">{cat}</span>',
    ]
    if ut:
        body_tags.append(f'<span class="d-tag unit">{ut}</span>')
    if is_liked:
        body_tags.append('<span class="d-tag liked">♥︎ Takip listesinde</span>')

    if reason_raw:
        r_cls = f"d-reason {tier}" if tier in ("fire", "good", "low") else "d-reason"
        reason_html = f'<div class="{r_cls}">{html.escape(reason_raw, quote=True)}</div>'
    else:
        reason_html = '<div class="d-reason none">Henüz puanlanmadı — puanlamak için aşağıdaki ✨ butonuna basın.</div>'

    price_cls = "d-price hot" if is_hot else "d-price"

    return (
        f'<details class="{card_cls}">'
        '<summary class="deal-summary">'
        f'<span class="d-score {tier}">{score_txt}</span>'
        '<div class="d-main">'
        f'<div class="d-title">{name_tr}</div>'
        f'<div class="d-sub">{"".join(sub_pills)}</div>'
        '</div>'
        '<div class="d-right">'
        f'<span class="{price_cls}">{price_txt}</span>'
        '<span class="d-chev">›</span>'
        '</div>'
        '</summary>'
        '<div class="deal-body">'
        + (f'<div class="d-orig">{orig}</div>' if orig else "")
        + f'<div class="d-tags">{"".join(body_tags)}</div>'
        + reason_html
        + '</div>'
        '</details>'
    )


def _safe_full_rerun():
    try:
        st.rerun(scope="app")
    except TypeError:
        st.rerun()


# ---------------------------------------------------------------------------
# SESSION STATE INITIALIZATION
# ---------------------------------------------------------------------------
for key, default in {
    "dirty": set(),
    "unsaved_scores": False,
    "liked_view": False,
    "show_all": False,
    "upload_stage": 0,
    "upload_hash": "",
    "upload_info": None,
    "upload_job": None,
    "score_job": None,
    "score_error": None,
    "report": None,
    "toast": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

if "df" not in st.session_state:
    try:
        refresh()
        st.session_state.load_error = None
    except Exception as e:
        st.session_state.df = normalize_df(pd.DataFrame(columns=COLS))
        st.session_state.load_error = str(e)

if "day" not in st.session_state:
    all_dates = st.session_state.df["_date"].dropna().tolist()
    st.session_state.day = (
        date.today()
        if any(0 <= (date.today() - d).days < 7 for d in all_dates)
        else (max(all_dates) if all_dates else date.today())
    )

if st.session_state.toast:
    st.toast(st.session_state.toast)
    st.session_state.toast = None

if st.session_state.get("load_error"):
    st.error("Google Sheets okunamadı: " + st.session_state.load_error)
    if st.button("Yeniden dene", key="retry_sheets_load", type="primary"):
        try:
            refresh()
            st.session_state.load_error = None
            st.rerun()
        except Exception as e:
            st.error(str(e))
    st.stop()

df = st.session_state.df

# ---------------------------------------------------------------------------
# DIALOGS
# ---------------------------------------------------------------------------
@st.dialog("Broşür Yükle (PDF)")
def upload_dialog():
    uploaded = st.file_uploader("PDF broşürü seçin", type=["pdf"], key="pdf_upload")
    if uploaded is None:
        st.session_state.upload_stage = 0
        return
    pdf = uploaded.getvalue()
    file_hash = hashlib.sha256(pdf).hexdigest()[:16]
    if st.session_state.upload_hash != file_hash:
        st.session_state.upload_hash = file_hash
        st.session_state.upload_stage = 0
        st.session_state.upload_info = None

    known_markets = sorted(df["market"].dropna().unique().tolist()) if not df.empty else []

    if st.session_state.upload_stage == 0:
        if st.button("1. Market ve Tarihi Bul", key="up_step1", type="primary", use_container_width=True):
            try:
                with st.spinner("Kapak analiz ediliyor..."):
                    market, dt, pages = detect_meta(pdf, known_markets)
                st.session_state.upload_info = (market, dt, pages)
                st.session_state.upload_stage = 1
                st.rerun(scope="fragment")
            except Exception as e:
                st.error(str(e))
        return

    market, dt, pages = st.session_state.upload_info
    st.caption(f"{pages} sayfa tespit edildi. Bilgileri kontrol edin (Aldi Süd → Aldi NL otomatik):")
    c1, c2 = st.columns([1.2, 1.0])
    with c1:
        market_input = st.text_input("Market", value=market, key=f"up_mkt_{file_hash}")
    with c2:
        date_input = st.date_input("Broşür başlangıcı", value=dt, format="DD-MM-YYYY", key=f"up_dt_{file_hash}")

    final_market = market_name(market_input, known_markets)
    if market_input.strip() and market_input.strip().lower() != final_market.lower():
        st.caption(f"Kaydedilecek market adı: **{final_market}**")

    dup_df = (
        df[(df["market"].str.lower() == final_market.lower()) & (df["folder_date"] == dmy(date_input))]
        if not df.empty
        else df
    )
    if not dup_df.empty:
        st.warning(f"{final_market} ({dmy(date_input)}) için zaten {len(dup_df)} ürün kayıtlı.")
        mode = st.radio(
            "Bu broşür zaten mevcut",
            ["Mevcut broşürü değiştir", "Yeni ürünleri ekle"],
            index=0,
            key=f"up_dup_{file_hash}",
        )
    else:
        mode = "Yeni ürünleri ekle"

    b1, b2 = st.columns([1, 2])
    with b1:
        if st.button("Yeniden Tara", key="up_rescan", use_container_width=True):
            st.session_state.upload_stage = 0
            st.session_state.upload_info = None
            st.rerun(scope="fragment")
    with b2:
        if st.button("2. Ürünleri Çıkar ve Kaydet", key="up_step2", type="primary", use_container_width=True):
            st.session_state.upload_stage = 2
            st.session_state.upload_job = (pdf, final_market, date_input, mode)
            st.rerun()


@st.dialog("Broşür İşleniyor", dismissible=False)
def processing_dialog():
    # Pop job immediately so an error or connection blip can NEVER cause an infinite loop
    job = st.session_state.upload_job
    st.session_state.upload_job = None
    st.session_state.upload_stage = 0
    if not job:
        st.rerun()
        return

    pdf, final_market, dt, mode = job
    progress = st.progress(0, text="PDF paralel okunuyor...")
    status_box = st.empty()
    try:
        extracted, failures = extract_pdf(pdf, progress, status_box)
        if not extracted:
            st.error("Hiçbir ücretli ürün okunamadı. " + "; ".join(failures[:3]))
            if st.button("Kapat", key="proc_back", type="primary"):
                st.rerun()
            return
        rows = pd.DataFrame(
            [
                {
                    **x,
                    "market": market_name(final_market),
                    "folder_date": dmy(dt),
                    "priority_score": None,
                    "score_reason_tr": "",
                    "is_liked": False,
                }
                for x in extracted
            ]
        )

        def _row_key(r_mkt, r_dt, r_orig, r_unit, r_price):
            p_num = price_number(r_price)
            p_str = f"{round(p_num, 2):.2f}" if p_num is not None else str(r_price)
            return (
                str(r_mkt).strip().lower(),
                str(r_dt).strip(),
                str(r_orig).strip().lower(),
                str(r_unit).strip().lower(),
                p_str,
            )

        rows["_dk"] = [
            _row_key(r.market, r.folder_date, r.original_name, r.unit_size, r.deal_price)
            for r in rows.itertuples()
        ]
        rows = rows.drop_duplicates(subset=["_dk"], keep="first")

        base = st.session_state.df[COLS].copy()
        norm_mkt = market_name(final_market)
        if mode == "Mevcut broşürü değiştir":
            base = base[~((base["market"].str.lower() == norm_mkt.lower()) & (base["folder_date"] == dmy(dt)))]
        else:
            existing = {
                _row_key(r.market, r.folder_date, r.original_name, r.unit_size, r.deal_price)
                for r in base.itertuples()
            }
            rows = rows[~rows["_dk"].isin(existing)]
        rows = rows.drop(columns=["_dk"])

        combined = normalize_df(pd.concat([base, rows], ignore_index=True))
        save_sheet(combined)
        st.session_state.df = combined
        st.session_state.dirty = set()
        st.session_state.unsaved_scores = False
        st.session_state.day = dt
        st.session_state.upload_hash = ""
        st.session_state.upload_info = None
        st.session_state.toast = f"{len(rows)} ürün kaydedildi ({norm_mkt})." + (
            f" ({len(failures)} sayfa okunamadı)" if failures else ""
        )
        st.rerun()
    except Exception as e:
        st.error(f"İşlem başarısız: {e}")
        if st.button("Kapat", key="proc_close", type="primary"):
            st.rerun()


@st.dialog("Puanlamayı Başlat")
def score_dialog():
    scope = st.radio("Tarih kapsamı", ["Aktif pencere (±2 hafta)", "Tüm broşürler"], horizontal=True, key="sc_scope")
    mode = st.radio("Ürünler", ["Sadece puanlanmamışlar", "Tümünü yeniden puanla"], horizontal=True, key="sc_mode")
    speed = st.radio(
        "Model hızı (Thinking kapalı/minimum)",
        ["Hızlı (Tümü Flash-Lite — önerilen)", "Dengeli (Et & Sebze: 3.8 Flash)"],
        index=0,
        key="sc_speed",
    )
    only_unscored = mode == "Sadece puanlanmamışlar"
    all_dates = scope == "Tüm broşürler"
    use_strong = speed.startswith("Dengeli")

    subset = (
        df
        if all_dates
        else df[
            df["_date"].apply(
                lambda d: d is not None
                and st.session_state.day - timedelta(days=14) <= d <= st.session_state.day + timedelta(days=13)
            )
        ]
    )
    if only_unscored:
        subset = subset[subset["priority_score"].isna()]
    auto_cnt = sum(1 for _, r in subset.iterrows() if auto_filter(r) is not None) if not subset.empty else 0
    ai_cnt = len(subset) - auto_cnt

    if subset.empty:
        st.warning(
            "Seçili filtrede puanlanacak ürün yok. 'Tüm broşürler' veya 'Tümünü yeniden puanla' seçeneğini deneyin."
        )
    else:
        st.info(
            f"**{len(subset)} ürün** seçildi ({auto_cnt} otomatik 5/10, {ai_cnt} AI puanlaması). "
            f"Tahmini süre: {'~10–30 sn' if ai_cnt <= 80 else '~30–75 sn'}."
        )
    if st.button("Onayla ve Puanla", key="sc_go", type="primary", disabled=subset.empty, use_container_width=True):
        st.session_state.score_error = None
        st.session_state.score_job = (all_dates, only_unscored, use_strong)
        st.rerun()


@st.dialog("Puanlama Devam Ediyor", dismissible=False)
def scoring_dialog():
    # Pop job FIRST so a rerun/error can NEVER trigger an infinite loop
    job = st.session_state.score_job
    st.session_state.score_job = None
    if not job:
        st.rerun()
        return

    all_dates, only_unscored, use_strong = job
    progress = st.progress(0, text="Hazırlanıyor...")
    status_box = st.empty()
    try:
        scored, report = score_dataframe(
            st.session_state.df,
            st.session_state.day,
            all_dates,
            only_unscored,
            use_strong,
            progress,
            status_box,
        )
        scored_norm = normalize_df(scored)

        # Keep scores in session state IMMEDIATELY so they are never lost
        st.session_state.df = scored_norm
        st.session_state.report = report

        total_done = report["ai"] + report["auto"]
        if report["eligible"] > 0 and total_done == 0 and report["failed"]:
            first_errs = "; ".join(list(dict.fromkeys(report["failed"].values()))[:2])
            st.session_state.score_error = f"Hiçbir ürün puanlanamadı: {first_errs}"
            st.rerun()
            return

        expected_scores = int(scored_norm["priority_score"].notna().sum())
        try:
            save_sheet(scored_norm)
            persisted = False
            observed_scores = 0
            for check_try in range(2):
                if check_try > 0:
                    time.sleep(1.2)
                    read_sheet.clear()
                verify_df = read_sheet()
                observed_scores = int(verify_df["priority_score"].notna().sum())
                if observed_scores >= expected_scores:
                    st.session_state.df = verify_df.copy()
                    persisted = True
                    break
            if persisted:
                st.session_state.dirty = set()
                st.session_state.unsaved_scores = False
                st.session_state.toast = (
                    f"{report['ai']} AI + {report['auto']} otomatik puanlandı ve kaydedildi."
                    + (f" ({len(report['failed'])} başarısız)" if report["failed"] else "")
                )
            else:
                st.session_state.unsaved_scores = True
                st.session_state.score_error = (
                    f"Puanlar ekrana uygulandı fakat Google Sheets doğrulaması eksik döndü "
                    f"({observed_scores}/{expected_scores}). 'Kaydet' butonuyla tekrar yazabilirsiniz."
                )
        except Exception as save_err:
            st.session_state.unsaved_scores = True
            st.session_state.score_error = (
                f"Puanlar ekrana uygulandı fakat Google Sheets kaydı başarısız: {save_err}. "
                f"Alttaki 'Kaydet' butonuyla tekrar deneyebilirsiniz."
            )
        st.rerun()
    except Exception as e:
        st.session_state.score_error = str(e)
        st.rerun()


@st.dialog("Broşür Yönetimi & Kurallar")
def manage_dialog():
    tab_flyers, tab_rules = st.tabs(["Broşürler", "Kurallar"])
    with tab_flyers:
        if st.button("Google Sheets'ten Yenile", key="mgr_refresh", use_container_width=True):
            try:
                refresh()
                st.session_state.toast = "Veriler güncellendi."
                st.rerun()
            except Exception as e:
                st.error(str(e))
        if df.empty:
            st.info("Kayıtlı broşür yok.")
        else:
            summary = (
                df.groupby(["market", "folder_date"], as_index=False)
                .agg(
                    Ürün=("deal_price", "size"),
                    Puanlı=("priority_score", lambda s: int(s.notna().sum())),
                    Beğeni=("is_liked", lambda s: int(s.sum())),
                )
            )
            summary["_dt"] = summary["folder_date"].map(lambda x: parse_date(x) or date.min)
            summary = summary.sort_values(["_dt", "market"], ascending=[False, True]).drop(columns=["_dt"])
            st.dataframe(summary, hide_index=True, use_container_width=True)
            options = [f"{r.market} | {r.folder_date}" for r in summary.itertuples()]
            choice = st.selectbox("Silinecek broşür", options, key="mgr_del_sel")
            confirmed = st.checkbox("Seçili broşürü kalıcı olarak sil", key="mgr_del_chk")
            if st.button("Broşürü Sil", key="mgr_del_btn", type="primary", disabled=not confirmed, use_container_width=True):
                m, d = choice.split(" | ", 1)
                try:
                    kept = normalize_df(df[~((df["market"] == m) & (df["folder_date"] == d))].copy())
                    save_sheet(kept)
                    st.session_state.df = kept
                    st.session_state.dirty = set()
                    st.session_state.unsaved_scores = False
                    rem_dates = kept["_date"].dropna().tolist()
                    st.session_state.day = max(rem_dates) if rem_dates else date.today()
                    rem_mkts = set(kept["market"].dropna().unique().tolist())
                    if st.session_state.get("market_select", ALL) not in rem_mkts:
                        st.session_state["market_select"] = ALL
                    st.session_state.toast = f"{m} ({d}) silindi."
                    st.rerun()
                except Exception as e:
                    st.error(str(e))
    with tab_rules:
        st.markdown(
            '<div class="rules-box">'
            '<h4>Modeller, Hız &amp; Zaman Aşımı</h4>'
            '<ul>'
            f'<li>PDF Okuma: <code>{LITE}</code> ({PARSE_WORKERS} paralel sayfa, düşünme kapalı/min)</li>'
            f'<li>Puanlama (Varsayılan Hızlı): <code>{LITE}</code> ({SCORE_WORKERS} paralel grup, batch {SCORE_BATCH})</li>'
            f'<li>Puanlama (Opsiyonel Dengeli): Et &amp; Sebze <code>{STRONG}</code></li>'
            f'<li>Süre güvenliği: HTTP <code>{API_TIMEOUT_MS // 1000}s</code>, iş sınırı <code>{int(SCORE_JOB_TIMEOUT)}s</code> (takılma yok)</li>'
            f'<li>Market eşlemesi: <code>Aldi Süd</code> → <code>Aldi NL</code></li>'
            f'<li>Minimum fiyat eşiği: <code>€{MIN_PRICE:.2f}</code></li>'
            '</ul>'
            '<h4>Otomatik 5/10 Ön Filtre</h4>'
            '<ul>'
            '<li>Beğenilen ürünler, <strong>turşu</strong> ve <strong>yumurta</strong> asla elenmez</li>'
            '<li><code>Diğer</code>: €15 altı kıyafetler hariç tümü</li>'
            '<li><code>Et ve Balık</code>: &gt; €14/kg</li>'
            '<li><code>Meyve ve Sebze</code>: &gt; €2/kg</li>'
            '<li>Gazlı içecekler: &gt; €0.50/L</li>'
            '<li>Süt &amp; yoğurt (peynir/tereyağı hariç): &gt; €1.00/L</li>'
            '</ul>'
            '</div>',
            unsafe_allow_html=True,
        )


# ---------------------------------------------------------------------------
# PERSISTENT ERRORS / WARNINGS / UNSAVED BANNER
# ---------------------------------------------------------------------------
if st.session_state.get("score_error"):
    with st.expander("Puanlama / kayıt uyarısı", expanded=True):
        st.error(st.session_state.score_error)
        if st.button("Uyarıyı kapat", key="dismiss_score_err"):
            st.session_state.score_error = None
            st.rerun()

if st.session_state.report and st.session_state.report.get("failed"):
    with st.expander(f"{len(st.session_state.report['failed'])} ürün puanlanamadı", expanded=True):
        for i, err in list(st.session_state.report["failed"].items())[:40]:
            label = df.at[i, "product_name_tr"] if i in df.index else str(i)
            st.write(f"- {label}: {err}")
        if st.button("Uyarıyı kapat", key="dismiss_report"):
            st.session_state.report = None
            st.rerun()

# ---------------------------------------------------------------------------
# TOP HERO HEADER & CONTROLS
# ---------------------------------------------------------------------------
markets = sorted(df["market"].dropna().unique().tolist()) if not df.empty else []
liked_total = int(df["is_liked"].sum()) if not df.empty else 0

if st.session_state.liked_view:
    hero_sub = "Beğenilen ürünler — tüm haftalarda fiyat takibi"
    hero_base = df[df["is_liked"]]
    selected = ALL
    hero_flyers = {}
else:
    if st.session_state.get("market_select", ALL) not in ([ALL] + markets):
        st.session_state["market_select"] = ALL
    selected_probe = st.session_state.get("market_select", ALL)
    hero_base, hero_flyers = active_view(df, selected_probe, st.session_state.day)
    if hero_flyers:
        hero_sub = f"{len(hero_flyers)} aktif broşür • {dmy(st.session_state.day)}"
    else:
        hero_sub = f"Seçili tarihte aktif broşür yok • {dmy(st.session_state.day)}"
    selected = selected_probe

hot_total = int((hero_base["priority_score"] >= 8).sum()) if not hero_base.empty else 0
st.markdown(build_hero_html(hero_sub, len(hero_base), hot_total, liked_total), unsafe_allow_html=True)

# Subtle unsaved alert strip
unsaved_count = len(st.session_state.dirty)
if unsaved_count or st.session_state.get("unsaved_scores"):
    msg = (
        "Kaydedilmemiş puanlar var — Google Sheets'e yazmak için alttaki Kaydet butonuna basın"
        if st.session_state.get("unsaved_scores")
        else f"{unsaved_count} kaydedilmemiş beğeni değişikliği var"
    )
    st.markdown(
        '<div class="section-banner warn">'
        f'<span class="section-banner-title"><span class="dot"></span>{html.escape(msg)}</span>'
        '<span class="section-banner-count">Bekliyor</span>'
        '</div>',
        unsafe_allow_html=True,
    )

# Row 1: Market Selector + Date Navigator
left, right = st.columns([1.2, 1.2], vertical_alignment="center")
with left:
    st.markdown('<span id="top-bar-marker"></span>', unsafe_allow_html=True)
    selected = st.selectbox(
        "Market",
        [ALL] + markets,
        key="market_select",
        label_visibility="collapsed",
        disabled=not markets or st.session_state.liked_view,
    )
with right:
    nav = df if (selected == ALL or df.empty) else df[df["market"] == selected]
    dates = sorted(nav["_date"].dropna().unique().tolist()) if not nav.empty else []
    prev_dates = [d for d in dates if d < st.session_state.day]
    next_dates = [d for d in dates if d > st.session_state.day]
    _, valid_flyers = (
        (hero_base, hero_flyers)
        if (not st.session_state.liked_view and selected == selected_probe)
        else active_view(df, selected, st.session_state.day)
    )
    dot_cls = "ok" if valid_flyers else "empty"
    dot_title = "Aktif broşür var" if valid_flyers else "Aktif broşür yok"

    c1, c2, c3 = st.columns([1, 3, 1], vertical_alignment="center")
    with c1:
        if st.button("◀", key="nav_prev", disabled=not prev_dates or st.session_state.liked_view):
            st.session_state.day = prev_dates[-1]
            st.session_state.show_all = False
            st.rerun()
    with c2:
        st.markdown(
            f'<div class="date-pill" title="{dot_title}">'
            f'{dmy(st.session_state.day)}<span class="date-dot {dot_cls}"></span></div>',
            unsafe_allow_html=True,
        )
    with c3:
        if st.button("▶", key="nav_next", disabled=not next_dates or st.session_state.liked_view):
            st.session_state.day = next_dates[0]
            st.session_state.show_all = False
            st.rerun()

# Track outer dock dirty flag so fragment only full-reruns on 0 <-> 1 transition
has_dirty = bool(st.session_state.dirty) or bool(st.session_state.get("unsaved_scores"))
st.session_state["_dock_has_dirty"] = has_dirty


# ---------------------------------------------------------------------------
# FRAGMENT: FAST SEARCH, SORT, CATEGORY PILLS & DEAL CARDS
# ---------------------------------------------------------------------------
def toggle_like(i: int):
    state = st.session_state
    if i not in state.df.index:
        return
    state.df.at[i, "is_liked"] = not bool(state.df.at[i, "is_liked"])
    if i in state.dirty:
        state.dirty.remove(i)
    else:
        state.dirty.add(i)


@st.fragment
def catalog_fragment(view_market: str, active_day: date, is_liked_view: bool):
    cur_df = st.session_state.df
    cur_dirty = bool(st.session_state.dirty) or bool(st.session_state.get("unsaved_scores"))
    if cur_dirty != st.session_state.get("_dock_has_dirty", False):
        _safe_full_rerun()
        return

    if is_liked_view:
        view = cur_df[cur_df["is_liked"]].copy()
        st.markdown(
            '<div class="section-banner">'
            '<span class="section-banner-title"><span class="dot"></span>Beğenilen Ürünler</span>'
            f'<span class="section-banner-count">{len(view)} ürün takip ediliyor</span>'
            '</div>',
            unsafe_allow_html=True,
        )
        if view.empty:
            st.markdown(
                build_empty_html(
                    "♡",
                    "Henüz beğenilen ürün yok",
                    "İndirim kartlarının yanındaki kalp butonuna basarak takip listenizi oluşturabilirsiniz.",
                ),
                unsafe_allow_html=True,
            )
            return
    else:
        view, active = active_view(cur_df, view_market, active_day)
        if cur_df.empty:
            st.markdown(
                build_empty_html(
                    "↑",
                    "Henüz broşür yüklenmedi",
                    "Aşağıdaki yükleme butonuna basarak ilk haftalık PDF broşürünüzü ekleyin.",
                ),
                unsafe_allow_html=True,
            )
            return
        if not active:
            st.markdown(
                build_empty_html(
                    "!",
                    "Bu tarihte aktif broşür yok",
                    "Üstteki ◀ / ▶ oklarını kullanarak yüklü haftalara geçebilir veya yeni PDF yükleyebilirsiniz.",
                ),
                unsafe_allow_html=True,
            )
            return

    total_before_filter = len(view)

    s_col, sort_col = st.columns([4, 1.4], vertical_alignment="center")
    with s_col:
        st.markdown('<span id="toolbar-marker"></span>', unsafe_allow_html=True)
        query = (
            st.text_input(
                "Ürün Ara",
                placeholder="Ürün, market veya gerekçe ara...",
                label_visibility="collapsed",
                key="search_box",
            )
            .strip()
            .lower()
        )
    with sort_col:
        sort_mode = st.selectbox(
            "Sırala",
            SORT_OPTIONS,
            index=0,
            label_visibility="collapsed",
            key="sort_mode",
        )

    category = (
        st.pills("Kategori", CATEGORIES, default="Tümü", label_visibility="collapsed", key="cat_pills")
        if not is_liked_view
        else "Tümü"
    )
    if not category:
        category = "Tümü"

    sig = (view_market, active_day, query, category, sort_mode, is_liked_view)
    if st.session_state.get("filter_sig") != sig:
        st.session_state.filter_sig = sig
        st.session_state.show_all = False

    if category != "Tümü":
        view = view[view["category"] == category]
    if query:
        view = view[view["_search"].str.contains(query, regex=False, na=False)]

    # Default sort is "Önemlilik" (priority_score desc, deal_price asc, unit price asc)
    if sort_mode == "Fiyat ↑":
        view = view.sort_values(
            ["deal_price", "priority_score", "_unit_val"],
            ascending=[True, False, True],
            na_position="last",
        )
    elif sort_mode == "Fiyat ↓":
        view = view.sort_values(
            ["deal_price", "priority_score"],
            ascending=[False, False],
            na_position="last",
        )
    elif sort_mode == "Birim ↑":
        view = view.sort_values(
            ["_unit_val", "deal_price", "priority_score"],
            ascending=[True, True, False],
            na_position="last",
        )
    else:
        view = view.sort_values(
            ["priority_score", "deal_price", "_unit_val"],
            ascending=[False, True, True],
            na_position="last",
        )

    st.markdown(build_results_strip_html(len(view), total_before_filter, sort_mode), unsafe_allow_html=True)

    if view.empty:
        st.markdown(
            build_empty_html("∅", "Eşleşen ürün bulunamadı", "Arama terimini veya kategori filtresini değiştirmeyi deneyin."),
            unsafe_allow_html=True,
        )
        return

    limit = len(view) if st.session_state.show_all else PAGE_LIMIT
    for i, r in view.iloc[:limit].iterrows():
        a, b = st.columns([7, 1], vertical_alignment="top")
        with a:
            st.markdown(build_deal_card_html(r), unsafe_allow_html=True)
        with b:
            liked = bool(r["is_liked"])
            st.button(
                "♥︎" if liked else "♡",
                key=f"like_{i}",
                type="primary" if liked else "secondary",
                on_click=toggle_like,
                args=(i,),
                help="Beğeniyi kaldır" if liked else "Beğen ve takip et",
            )
    if len(view) > limit:
        if st.button(f"Tümünü Göster (+{len(view) - limit} ürün)", key="btn_show_all", use_container_width=True):
            st.session_state.show_all = True
            st.rerun(scope="fragment")


catalog_fragment(selected, st.session_state.day, st.session_state.liked_view)


# ---------------------------------------------------------------------------
# FLOATING BOTTOM GLASS ACTION DOCK (FIXED 5-ICON BAR — ZERO LAYOUT JUMP)
# ---------------------------------------------------------------------------
dock_cols = st.columns(5, vertical_alignment="center")
with dock_cols[0]:
    st.markdown('<span id="dock-marker"></span>', unsafe_allow_html=True)
    save_help = (
        f"Değişiklikleri kaydet ({len(st.session_state.dirty)} beğeni)"
        if not st.session_state.get("unsaved_scores")
        else "Puanları Google Sheets'e tekrar kaydet"
    )
    if st.button(
        ":material/save:",
        key="dock_save",
        type="primary" if has_dirty else "secondary",
        disabled=not has_dirty,
        help=save_help if has_dirty else "Kaydedilecek değişiklik yok",
    ):
        try:
            save_sheet(st.session_state.df)
            st.session_state.dirty = set()
            st.session_state.unsaved_scores = False
            st.session_state.score_error = None
            st.session_state.toast = "Değişiklikler kaydedildi."
            st.rerun()
        except Exception as e:
            st.error(str(e))

with dock_cols[1]:
    if st.button(":material/upload_file:", key="dock_upload", help="Broşür yükle (PDF)"):
        upload_dialog()

with dock_cols[2]:
    if st.button(":material/auto_awesome:", key="dock_score", help="Fiyatları puanla", disabled=df.empty):
        score_dialog()

with dock_cols[3]:
    if st.button(":material/tune:", key="dock_manage", help="Broşür yönetimi & kurallar"):
        manage_dialog()

with dock_cols[4]:
    if st.button(
        ":material/arrow_back:" if st.session_state.liked_view else ":material/favorite:",
        key="dock_liked",
        type="primary" if st.session_state.liked_view else "secondary",
        help="Ana ekrana dön" if st.session_state.liked_view else "Beğenilen ürünler",
    ):
        st.session_state.liked_view = not st.session_state.liked_view
        st.session_state.show_all = False
        st.rerun()

# Processing dialogs run in a clean rerun after confirmation widgets unmount
if st.session_state.get("upload_job") and st.session_state.upload_stage == 2:
    processing_dialog()
elif st.session_state.get("score_job"):
    scoring_dialog()
