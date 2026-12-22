import hashlib
import json
import random
import re
import time
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Set, Tuple

import fitz  # PyMuPDF
import pandas as pd
import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel, Field, ValidationError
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

# Models (Parsing vs Scoring)
PARSE_MODEL_NAME = "gemini-3.1-flash-lite"
SCORE_MODEL_NAME = "gemini-3.8-flash"

# PDF Rendering & Batching
IMAGE_TARGET_WIDTH = 1400
IMAGE_MAX_HEIGHT = 2400
JPEG_QUALITY = 78
PARSE_BATCH_SIZE = 2  # 2 sayfa/istek: çıktı kesilme (truncation) ve 503 riskini azaltır
SCORE_MAX_CHUNK_SIZE = 40  # Daha küçük gruplar 503/504 yoğunluk ve zaman aşımını azaltır
SCORE_MIN_SPLIT_SIZE = 12  # Yoğunlukta başarısız olan grup bu sınıra kadar ikiye bölünür
MAX_OUTPUT_TOKENS = 8192

# Retry, Backoff & Fallback Configuration
MAX_RETRIES = 6
RETRY_BASE_DELAY_SECONDS = 5
RETRY_MAX_DELAY_SECONDS = 60
INTER_GROUP_DELAY_SECONDS = 1.5  # Gruplar arası kısa nefes payı (429/503 riskini azaltır)
SCORE_FALLBACK_MODEL_NAME = PARSE_MODEL_NAME

# UI Constants
ALL_MARKETS_LABEL = "Tüm Marketler"
INITIAL_RENDER_LIMIT = 60
SCORE_FILTER_OPTIONS = ["Tümü", "8+ 🔥", "7+ ⭐", "6+", "Puanlanmamış"]

CATEGORIES = [
    "Tümü",
    "Et ve Balık",
    "Meyve ve Sebze",
    "Süt Ürünleri ve Peynir",
    "Atıştırmalık ve İçecek",
    "Diğer Gıda",
    "Diğer",
]
VALID_PRODUCT_CATEGORIES = [c for c in CATEGORIES if c != "Tümü"]

SHEET_COLUMNS = [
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

# Pre-filter Thresholds (tek noktadan yönetim)
CLOTHING_MAX_PRICE_EUR = 15.0
MEAT_MAX_EUR_PER_KG = 14.0
PRODUCE_MAX_EUR_PER_KG = 2.0
FIZZY_MAX_EUR_PER_L = 0.50
MILK_YOGURT_MAX_EUR_PER_L = 1.00

SCORING_PREFERENCES = """
- FOCUS ALMOST EXCLUSIVELY ON FOOD & GROCERIES (especially meat, chicken, fish, fruits, vegetables, eggs, pickles/turşu, dairy/cheese, snacks/chocolate, cheap cola/drinks).
- CLOTHING / APPAREL under €15 (kıyafet, tişört, pantolon, kazak, mont, çorap, iç çamaşırı, ayakkabı, vb.): allowed through pre-filter if price < €15. Evaluate if it is a genuinely good bargain for clothing.
- IMPORTANT FAVORITES:
  * Pickles / turşu (augurken, zure bommen, pickles, turşu, cornichons, Essiggurken, etc.): Partner loves pickles! Score good pickle deals high (7-10).
  * Eggs / yumurta (eieren, Eier, yumurta): Very important staple! Score good egg deals high (7-10).
- FOCUS ON HIGH-DEMAND "GRAB-IT-FAST" DEALS (gerçekten ucuza düşen temel ürünler).
- STRICT CROSS-MARKET & CROSS-WEEK COMPARISON (MOST IMPORTANT RULE):
  * Before scoring ANY item, actively compare it with the same or very similar product across markets (Aldi vs Lidl vs AH, NL vs DE) and weeks in the list.
  * Treat synonymous Turkish/NL/DE terms as the same product (e.g., "yarı yarıya kıyma" = "karışık kıyma", "salatalık turşusu" = "kornişon turşu", "domuz pirzola" = "domuz kotlet").
  * Example: If Aldi has half-and-half minced meat at €6/kg and Lidl has it at €8/kg, Aldi MUST get high (8-10) and Lidl MUST be penalized LOW (2-4, "Aldi'de €6/kg, pahalı").
  * ALWAYS name the cheaper competitor and its unit/deal price in `score_reason_tr` when a cheaper alternative exists.
- Reference price targets:
  * General meat: below €10/kg (above €14/kg is already pre-filtered out).
  * Pork (domuz eti): lower than €8/kg; optimal near €6/kg (give high score if near €6/kg).
  * Fruits & vegetables: ideally < €1.00/kg; acceptable up to €1.20/kg (above €2/kg is already pre-filtered out).
  * Special fruits/vegetables (tomatoes, kiwi, kaki, etc.): acceptable up to €2.00/kg.
  * Potatoes (patates): must be very cheap, €0.30/kg at most.
  * Fizzy drinks / cola: target €0.50/L or below (brand doesn't matter for cola).
  * Milk / yogurt: target €1.00/L or below.
- Judge whether the price is a REAL deal or normal regular price using NL/DE supermarket knowledge.
- Cheap chocolate bars are important! Score good chocolate deals generously.
- For liked items (listed separately), focus on the TYPE of product regardless of brand: give high score (8-10) ONLY when its price drops noticeably compared to other weeks/markets.
- Keep `score_reason_tr` concise (max 8-10 words in Turkish).
"""

# ---------------------------------------------------------------------------
# KEYWORD LISTS (WORD-BOUNDARY & FALSE-POSITIVE SAFE)
# ---------------------------------------------------------------------------
FAVORITE_ALWAYS_KEEP_RE = re.compile(
    r"\b("
    r"turşu\w*|tursu\w*|augurk\w*|zure\s+bom\w*|cornichon\w*|pickle\w*|"
    r"essiggurk\w*|gewürzgurk\w*|salzgurk\w*|"
    r"yumurta\w*|eieren|scharrelei\w*|freilandei\w*|bodenhaltung\w*|"
    r"kippen\s*ei\w*|ei|eier"
    r")\b",
    re.IGNORECASE,
)

# Careful: 'mont' must NOT match 'montaj', 'thermo' must NOT match 'thermos'/'thermostat'
CLOTHING_RE = re.compile(
    r"\b("
    r"kıyafet\w*|tişört\w*|t-?shirt\w*|shirt\w*|polo\w*|gömlek\w*|hemd\w*|overhemd\w*|"
    r"bluz\w*|blouse\w*|bluse\w*|pantolon\w*|broek\w*|hose\w*|jeans|spijkerbroek\w*|kot|"
    r"şort\w*|shorts?|bermuda\w*|sportbroek\w*|jogging\w*|trainingspak\w*|"
    r"kazak\w*|trui\w*|pullover\w*|sweater\w*|sweatshirt\w*|hoodie\w*|hırka\w*|cardigan\w*|"
    r"fleece\w*|vest|weste\w*|ceket\w*|mont(?:u|un|a|ta|da|lar|ları)?|kaban\w*|jas|jasje\w*|jacke\w*|mantel\w*|"
    r"elbise\w*|jurk\w*|kleid\w*|etek\w*|rok|rock|"
    r"çorap\w*|sok|sokken|kous\w*|socke\w*|strumpf\w*|"
    r"iç\s+çamaşır\w*|boxer\w*|slip\w*|onderbroek\w*|ondergoed\w*|unterwäsche\w*|"
    r"unterhose\w*|sütyen\w*|bh|beha|atlet\w*|hemdje\w*|"
    r"pijama\w*|pyjama\w*|schlafanzug\w*|tayt\w*|legging\w*|"
    r"termal\s+(?:içlik|tayt|çorap|üst|alt|tişört|mont)|"
    r"thermo(?:shirt\w*|broek\w*|legging\w*|onder\w*|sok\w*|kleding|wäsche|hose\w*|jacke\w*|socke\w*)|"
    r"mayo\w*|bikini\w*|badpak\w*|zwembroek\w*|badehose\w*|"
    r"ayakkabı\w*|schoen\w*|schuh\w*|sneaker\w*|laars\w*|stiefel\w*|terlik\w*|"
    r"pantoffel\w*|hausschuh\w*|slipper\w*|"
    r"bere|şapka\w*|muts\w*|mütze\w*|eldiven\w*|handschoen\w*|handschuh\w*|"
    r"atkı\w*|sjaal\w*|schal\w*|kemer\w*|riem\w*|gürtel\w*"
    r")\b",
    re.IGNORECASE,
)

# Word boundaries prevent 'cola' from falsely matching Dutch 'chocola' / 'chocolade'!
FIZZY_RE = re.compile(
    r"\b("
    r"kola|cola|fanta|sprite|soda|gazoz|gazlı\s+içecek|limonata|limonade|"
    r"pepsi|7\s?-?\s?up|mirinda|schweppes|mezzomix|spezi|sinalco|fritz|"
    r"enerji\s+içece\w*|energy\s*drink|red\s*bull|monster|"
    r"ice\s*tea|icetea|ijsthee|eistee|lipton|fuze\s*tea|"
    r"sinas|cassis|tonic|bitter\s+lemon|prik\w*|sprudel"
    r")\b",
    re.IGNORECASE,
)

FIZZY_EXCLUDE_RE = re.compile(
    r"\b(chocola\w*|çikolata\w*|schokolad\w*|snoep\w*|şeker\w*|cake|kek|koek\w*|bisküvi\w*|ijs|dondurma)\b",
    re.IGNORECASE,
)

MILK_YOGURT_RE = re.compile(
    r"\b("
    r"süt|melk|milch|yoğurt|yogurt|yoghurt|joghurt|kefir|ayran|"
    r"buttermilk|karnemelk|kwark|quark|skyr|volle\s+melk|halfvolle\s+melk|magere\s+melk|"
    r"h-milch|vollmilch|fettarme\s+milch"
    r")\b",
    re.IGNORECASE,
)

MILK_YOGURT_EXCLUDE_RE = re.compile(
    r"\b("
    r"peynir\w*|kaas|käse|tereyağ\w*|boter|butter|krema|slagroom|sahne|"
    r"çikolata\w*|chocola\w*|schokolad\w*|kahve\w*|koffie\w*|kaffee\w*|"
    r"hindistan\s*cevizi|kokos\w*|badem|amandel\w*|mandel\w*|yulaf|haver\w*|hafer\w*|"
    r"soya|soja\w*|toz|poeder|pulver|pasta|cake|kek|bisküvi|koek\w*|pudding|puding|ijs|dondurma"
    r")\b",
    re.IGNORECASE,
)

MARKET_ALIAS_MAP = {
    "ah": "Albert Heijn NL",
    "albert heijn": "Albert Heijn NL",
    "lidl": "Lidl",
    "aldi": "Aldi",
    "jumbo": "Jumbo NL",
    "plus": "PLUS NL",
    "dirk": "Dirk NL",
    "nettorama": "Nettorama NL",
    "jan linders": "Jan Linders NL",
    "edeka": "EDEKA DE",
    "rewe": "REWE DE",
    "kaufland": "Kaufland DE",
    "netto": "Netto DE",
    "penny": "Penny DE",
}

CATEGORY_NORMALIZE_MAP = {
    "et ve balık": "Et ve Balık",
    "et": "Et ve Balık",
    "balık": "Et ve Balık",
    "meat": "Et ve Balık",
    "meyve ve sebze": "Meyve ve Sebze",
    "meyve": "Meyve ve Sebze",
    "sebze": "Meyve ve Sebze",
    "süt ürünleri ve peynir": "Süt Ürünleri ve Peynir",
    "süt ürünleri": "Süt Ürünleri ve Peynir",
    "peynir": "Süt Ürünleri ve Peynir",
    "dairy": "Süt Ürünleri ve Peynir",
    "atıştırmalık ve içecek": "Atıştırmalık ve İçecek",
    "atıştırmalık": "Atıştırmalık ve İçecek",
    "içecek": "Atıştırmalık ve İçecek",
    "snacks": "Atıştırmalık ve İçecek",
    "diğer gıda": "Diğer Gıda",
    "gıda": "Diğer Gıda",
    "diğer": "Diğer",
    "kıyafet": "Diğer",
    "non-food": "Diğer",
}

# ---------------------------------------------------------------------------
# MODERN MOBILE-FIRST CSS (DARK & LIGHT THEME COMPATIBLE)
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
    header[data-testid="stHeader"],
    div[data-testid="stToolbar"],
    div[data-testid="stDecoration"],
    div[data-testid="stStatusWidget"],
    div[data-testid="manage-app-button"],
    div[data-testid="stBottom"],
    .stDeployButton,
    [class*="viewerBadge"],
    #MainMenu,
    footer {
        display: none !important;
        visibility: hidden !important;
        height: 0 !important;
        pointer-events: none !important;
    }

    div[data-testid="stElementContainer"]:has(span.layout-marker),
    div.element-container:has(span.layout-marker) {
        display: none !important;
        margin: 0 !important;
        padding: 0 !important;
        height: 0 !important;
        min-height: 0 !important;
    }

    .block-container {
        padding-top: 0.7rem !important;
        padding-bottom: 136px !important;
        padding-left: 0.75rem !important;
        padding-right: 0.75rem !important;
        max-width: 960px !important;
        margin: 0 auto !important;
        box-sizing: border-box !important;
    }

    /* Top Bar */
    div[data-testid="stHorizontalBlock"]:has(#top-bar-marker) {
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        justify-content: space-between !important;
        gap: 8px !important;
        width: 100% !important;
        margin: 0 0 0.45rem 0 !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#top-bar-marker) > div:first-child {
        flex: 1 1 auto !important;
        min-width: 0 !important;
        max-width: 280px !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#top-bar-marker) > div:last-child {
        flex: 0 0 auto !important;
        min-width: 0 !important;
        width: auto !important;
        display: flex !important;
        align-items: center !important;
        justify-content: flex-end !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) {
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        justify-content: flex-end !important;
        gap: 3px !important;
        width: auto !important;
        height: 38px !important;
        margin: 0 !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) > div {
        width: auto !important;
        min-width: 0 !important;
        flex: 0 0 auto !important;
        height: 38px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) button {
        width: 34px !important;
        height: 38px !important;
        min-height: 38px !important;
        padding: 0 !important;
        border-radius: 10px !important;
        font-size: 0.85rem !important;
        line-height: 1 !important;
    }

    .date-pill {
        font-weight: 600;
        font-size: 0.82rem;
        white-space: nowrap;
        height: 38px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
        padding: 0 10px;
        border-radius: 10px;
        background: rgba(128, 128, 128, 0.12);
        border: 1px solid rgba(128, 128, 128, 0.2);
    }
    .status-dot {
        display: inline-block;
        width: 9px;
        height: 9px;
        border-radius: 50%;
        flex-shrink: 0;
    }

    /* Compact Metric Strip */
    .stats-strip {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin: 0.15rem 0 0.55rem 0;
        align-items: center;
    }
    .stat-chip {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 600;
        background: rgba(128, 128, 128, 0.11);
        border: 1px solid rgba(128, 128, 128, 0.18);
        white-space: nowrap;
    }
    .stat-chip.good {
        background: rgba(46, 204, 113, 0.14);
        border-color: rgba(46, 204, 113, 0.35);
    }
    .stat-chip.warn {
        background: rgba(243, 156, 18, 0.14);
        border-color: rgba(243, 156, 18, 0.35);
    }

    /* Modern Deal Cards */
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) {
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: flex-start !important;
        gap: 6px !important;
        width: 100% !important;
        margin-bottom: 0.18rem !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) > div:first-child {
        flex: 1 1 auto !important;
        min-width: 0 !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) > div:last-child {
        flex: 0 0 44px !important;
        min-width: 44px !important;
        width: 44px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) details {
        border-radius: 12px !important;
        border: 1px solid rgba(128, 128, 128, 0.22) !important;
        background: rgba(128, 128, 128, 0.05) !important;
        transition: border-color 0.15s ease, background 0.15s ease !important;
        overflow: hidden !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) details:hover {
        border-color: rgba(128, 128, 128, 0.42) !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) details summary {
        padding: 0.55rem 0.7rem !important;
        font-size: 0.91rem !important;
        line-height: 1.32 !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) > div:last-child div[data-testid="stButton"] {
        margin: 0 !important;
        width: 44px !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) > div:last-child button {
        padding: 0 !important;
        margin: 0 !important;
        height: 44px !important;
        min-height: 44px !important;
        width: 44px !important;
        border-radius: 12px !important;
        border: 1px solid rgba(128, 128, 128, 0.18) !important;
        background: rgba(128, 128, 128, 0.05) !important;
        font-size: 1.12rem !important;
        line-height: 1 !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }

    div[data-testid="stPills"] {
        margin-bottom: 0.2rem !important;
    }
    div[data-testid="stPills"] button {
        border-radius: 999px !important;
        font-size: 0.78rem !important;
        padding: 0.22rem 0.65rem !important;
        min-height: 30px !important;
    }

    .deal-meta-row {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin: 2px 0 8px 0;
        font-size: 0.78rem;
    }
    .deal-tag {
        padding: 2px 8px;
        border-radius: 999px;
        background: rgba(128, 128, 128, 0.14);
        font-weight: 500;
    }
    .deal-tag.unit {
        background: rgba(52, 152, 219, 0.16);
        font-weight: 600;
    }
    .deal-orig {
        font-size: 0.80rem;
        opacity: 0.72;
        margin-bottom: 4px;
    }

    /* Floating Bottom-Right Glass Action Bar */
    div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) {
        position: fixed !important;
        bottom: calc(64px + env(safe-area-inset-bottom, 0px)) !important;
        right: 14px !important;
        z-index: 999999 !important;
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        justify-content: center !important;
        width: auto !important;
        height: 54px !important;
        background: rgba(24, 24, 30, 0.90) !important;
        backdrop-filter: blur(12px) !important;
        -webkit-backdrop-filter: blur(12px) !important;
        border: 1px solid rgba(255, 255, 255, 0.14) !important;
        padding: 0 7px !important;
        margin: 0 !important;
        border-radius: 999px !important;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.42) !important;
        gap: 5px !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) > div {
        width: 42px !important;
        min-width: 42px !important;
        height: 42px !important;
        flex: 0 0 42px !important;
        padding: 0 !important;
        margin: 0 !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) div[data-testid="stVerticalBlock"],
    div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) div[data-testid="stButton"] {
        gap: 0 !important;
        margin: 0 !important;
        padding: 0 !important;
        width: 42px !important;
        height: 42px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) button {
        border-radius: 999px !important;
        padding: 0 !important;
        margin: 0 !important;
        width: 42px !important;
        height: 42px !important;
        min-height: 42px !important;
        border: none !important;
        background: rgba(255, 255, 255, 0.08) !important;
        color: #ffffff !important;
        line-height: 1 !important;
        font-size: 1.15rem !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        transition: transform 0.12s ease, background 0.15s ease !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) button:hover {
        background: rgba(255, 255, 255, 0.18) !important;
        transform: translateY(-1px) !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) button[kind="primary"] {
        background: #2ecc71 !important;
        color: #111 !important;
    }

    @media (min-width: 768px) {
        .block-container {
            padding-top: 1.1rem !important;
            padding-bottom: 96px !important;
        }
        div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) {
            bottom: 24px !important;
            right: 28px !important;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# PYDANTIC SCHEMAS FOR GEMINI
# ---------------------------------------------------------------------------
class FolderMeta(BaseModel):
    market: str = Field(
        description="Normalized market name INCLUDING country code, e.g. 'Lidl NL', 'Lidl DE', 'Aldi NL', 'Aldi DE', 'Albert Heijn NL'"
    )
    folder_date: str = Field(
        description="START date of the flyer validity period in DD-MM-YYYY format"
    )

class ExtractedDeal(BaseModel):
    product_name_tr: str = Field(description="Short clear Turkish product name")
    original_name: str = Field(
        description="Original Dutch or German product name from the flyer"
    )
    category: str = Field(
        description="Must be one of: Et ve Balık, Meyve ve Sebze, Süt Ürünleri ve Peynir, Atıştırmalık ve İçecek, Diğer Gıda, Diğer"
    )
    deal_price: float = Field(description="Final offer price in Euros (> 0)")
    unit_size: str = Field(
        description="Weight, volume or count (include bundle multiplier if multi-buy, e.g. '500g', '2x500g', '6x330ml', '1L', '10lu')"
    )
    price_per_kg_or_l: str = Field(
        description="Normalized price per kg or L (e.g. '€8.99/kg', '€0.49/L'), NOT per 100g. Empty string if N/A."
    )

class DealBatch(BaseModel):
    deals: List[ExtractedDeal]

class ScoredItem(BaseModel):
    row_index: int
    priority_score: int = Field(ge=1, le=10)
    score_reason_tr: str = Field(
        description="Concise Turkish reason (max 8-10 words), mentioning cheaper competitor & price if applicable"
    )

class ScoreBatch(BaseModel):
    scores: List[ScoredItem]

# ---------------------------------------------------------------------------
# PURE HELPERS: DATES, NORMALIZATION & ACCURATE UNIT-PRICE MATH
# ---------------------------------------------------------------------------
def parse_dmy(date_str: str) -> Optional[date]:
    s = str(date_str or "").strip()
    if not s or s.lower() == "nan":
        return None
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None

def format_dmy(dt: date) -> str:
    return dt.strftime("%d-%m-%Y")

def fix_folder_date(raw_date: str, today: Optional[date] = None) -> str:
    """Safely normalizes flyer start date, handling missing years & Dec->Jan rollover."""
    if today is None:
        today = date.today()
    parsed = parse_dmy(raw_date)
    if parsed is None:
        return format_dmy(today)
    if parsed.year < today.year - 1:
        try:
            parsed = parsed.replace(year=today.year)
        except ValueError:
            parsed = date(today.year, 2, 28)
    diff = (parsed - today).days
    if diff < -180:
        try:
            cand = parsed.replace(year=parsed.year + 1)
            if abs((cand - today).days) < abs(diff):
                parsed = cand
        except ValueError:
            parsed = date(parsed.year + 1, 2, 28)
    elif diff > 180:
        try:
            cand = parsed.replace(year=parsed.year - 1)
            if abs((cand - today).days) < abs(diff):
                parsed = cand
        except ValueError:
            parsed = date(parsed.year - 1, 2, 28)
    return format_dmy(parsed)

def normalize_market_name(raw_market: str, known_markets: List[str]) -> str:
    """Matches existing market casing/aliases and avoids colliding with ALL_MARKETS_LABEL."""
    clean = re.sub(r"\s+", " ", str(raw_market or "")).strip()
    if not clean or clean.lower() == ALL_MARKETS_LABEL.lower():
        return "Bilinmeyen Market"
    for km in known_markets:
        if km.lower() == clean.lower():
            return km
    m_country = re.search(r"\b(NL|DE|BE)\b$", clean, re.IGNORECASE)
    country = m_country.group(1).upper() if m_country else ""
    base = re.sub(r"\s*\b(NL|DE|BE)\b$", "", clean, flags=re.IGNORECASE).strip()
    base_low = base.lower()
    if base_low in MARKET_ALIAS_MAP:
        mapped = MARKET_ALIAS_MAP[base_low]
        if re.search(r"\b(NL|DE|BE)$", mapped):
            brand_only = re.sub(r"\s+(NL|DE|BE)$", "", mapped)
            clean = f"{brand_only} {country}".strip() if country else mapped
        else:
            clean = f"{mapped} {country}".strip() if country else mapped
    else:
        clean = f"{base} {country}".strip() if country else base
    for km in known_markets:
        if km.lower() == clean.lower():
            return km
    return clean

def normalize_category(raw_cat: str) -> str:
    s = re.sub(r"\s+", " ", str(raw_cat or "")).strip()
    if s in VALID_PRODUCT_CATEGORIES:
        return s
    s_low = s.lower()
    if s_low in CATEGORY_NORMALIZE_MAP:
        return CATEGORY_NORMALIZE_MAP[s_low]
    for key, val in CATEGORY_NORMALIZE_MAP.items():
        if key in s_low:
            return val
    return "Diğer Gıda"

def _parse_float_eu(num_str: str) -> Optional[float]:
    s = str(num_str).strip().replace(" ", "")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    else:
        s = s.replace(",", ".")
    try:
        v = float(s)
        return v if v > 0 else None
    except ValueError:
        return None

def _normalize_qty_unit(price_val: float, qty_val: float, raw_unit: str) -> Tuple[Optional[float], str]:
    if not price_val or not qty_val:
        return (None, "")
    if raw_unit in ("kilo", "kg"):
        return (round(price_val / qty_val, 2), "kg")
    if raw_unit in ("gr", "g"):
        kg = qty_val / 1000.0
        return (round(price_val / kg, 2), "kg") if kg > 0 else (None, "")
    if raw_unit in ("liter", "litre", "ltr", "lt", "l"):
        return (round(price_val / qty_val, 2), "L")
    if raw_unit == "dl":
        liters = qty_val / 10.0
        return (round(price_val / liters, 2), "L") if liters > 0 else (None, "")
    if raw_unit == "cl":
        liters = qty_val / 100.0
        return (round(price_val / liters, 2), "L") if liters > 0 else (None, "")
    if raw_unit == "ml":
        liters = qty_val / 1000.0
        return (round(price_val / liters, 2), "L") if liters > 0 else (None, "")
    return (round(price_val / qty_val, 2), "adet")

def parse_unit_price_string(pkg_str: str) -> Tuple[Optional[float], str]:
    """
    Parses printed unit price strings accurately into normalized €/kg or €/L.
    Handles: '€8.99/kg', '€8,99 / kg', '€0.99/100g', '€1.50 per 500 g',
             '2x500g €4.00/kg', '1 kg €9.99', '100g €1.89', 'per 500g €2.50', '€2.50/stuk'.
    """
    if not pkg_str:
        return (None, "")
    s = str(pkg_str).strip().lower()
    if not s or s == "nan":
        return (None, "")

    unit_pat = r"(kilo|kg|gr|g|liter|litre|ltr|lt|l|ml|cl|dl|stuks|stuk|st|adet|pck|pak|pk)"

    # 1. Standard form: '€1.89 / 100g', '€4.00/kg', '1,29/l', '€2.00 / 0,5 kg'
    m1 = re.search(
        rf"€?\s*(\d+(?:[.,]\d+)?)\s*€?\s*(?:/|per)\s*(\d+(?:[.,]\d+)?)?\s*{unit_pat}\b",
        s,
    )
    if m1:
        price_val = _parse_float_eu(m1.group(1))
        qty_val = _parse_float_eu(m1.group(2)) if m1.group(2) else 1.0
        return _normalize_qty_unit(price_val, qty_val, m1.group(3))

    # 2. Quantity before Euro price: '100g €1.89', '1 kg €9.99', 'per 500g €2.50'
    m2 = re.search(
        rf"(\d+(?:[.,]\d+)?)?\s*{unit_pat}\b\s*(?:€\s*(\d+(?:[.,]\d+)?)|(\d+(?:[.,]\d+)?)\s*€)",
        s,
    )
    if m2:
        qty_val = _parse_float_eu(m2.group(1)) if m2.group(1) else 1.0
        price_val = _parse_float_eu(m2.group(3) or m2.group(4))
        return _normalize_qty_unit(price_val, qty_val, m2.group(2))

    # 3. Price immediately before unit without slash: '€8.99 kg', '€1.89 100g'
    m3 = re.search(
        rf"(?:€\s*(\d+(?:[.,]\d+)?)|(\d+(?:[.,]\d+)?)\s*€)\s*(\d+(?:[.,]\d+)?)?\s*{unit_pat}\b",
        s,
    )
    if m3:
        price_val = _parse_float_eu(m3.group(1) or m3.group(2))
        qty_val = _parse_float_eu(m3.group(3)) if m3.group(3) else 1.0
        return _normalize_qty_unit(price_val, qty_val, m3.group(4))

    return (None, "")

def compute_unit_price_from_size(deal_price: float, unit_size: str) -> Tuple[Optional[float], str]:
    """
    Computes €/kg or €/L from deal_price and unit_size when printed unit price is absent.
    Handles multipliers like '2x500g', '6 x 330ml', '1.5L', '75cl', '4x125g (500g)'.
    Skips ambiguous ranges like '500g - 1kg'.
    """
    if not deal_price or deal_price <= 0 or not unit_size:
        return (None, "")
    s = str(unit_size).strip().lower()
    if not s or s == "nan":
        return (None, "")
    if re.search(r"(kg|g|ml|cl|l)\s*[-–]\s*\d", s):
        return (None, "")

    paren_match = re.search(
        r"\(\s*(\d+(?:[.,]\d+)?)\s*(kilo|kg|gr|g|liter|litre|ltr|lt|l|ml|cl|dl)\s*\)",
        s,
    )
    if paren_match:
        mult = 1.0
        qty = _parse_float_eu(paren_match.group(1))
        raw_unit = paren_match.group(2)
    else:
        m = re.search(
            r"(?:(\d+)\s*[x×*]\s*)?(\d+(?:[.,]\d+)?)\s*(kilo|kg|gr|g|liter|litre|ltr|lt|l|ml|cl|dl)\b",
            s,
        )
        if not m:
            return (None, "")
        mult = float(m.group(1)) if m.group(1) else 1.0
        qty = _parse_float_eu(m.group(2))
        raw_unit = m.group(3)

    if not qty or mult <= 0:
        return (None, "")
    total_qty = mult * qty
    unit_price, base_unit = _normalize_qty_unit(deal_price, total_qty, raw_unit)
    if unit_price is None or unit_price > 250.0 or unit_price < 0.02:
        return (None, "")
    return (unit_price, base_unit)

def resolve_unit_price(
    deal_price: float, unit_size: str, price_per_kg_or_l: str
) -> Tuple[Optional[float], str]:
    """
    Returns normalized (unit_price, unit) where unit in {'kg', 'L', 'adet', ''}.
    Trusts printed/normalized price_per_kg_or_l first (handles drained weight on pickles/canned goods),
    and falls back to computing from deal_price / unit_size when blank or unparseable.
    """
    val, unit = parse_unit_price_string(price_per_kg_or_l)
    if val is not None and unit in ("kg", "L"):
        return (val, unit)
    calc_val, calc_unit = compute_unit_price_from_size(deal_price, unit_size)
    if calc_val is not None:
        return (calc_val, calc_unit)
    return (val, unit)

def format_unit_price(val: Optional[float], unit: str) -> str:
    if val is None or not unit:
        return ""
    return f"€{val:.2f}/{unit}"

# ---------------------------------------------------------------------------
# FAST & ACCURATE PYTHON PRE-FILTERING
# ---------------------------------------------------------------------------
def pre_filter_item(row: pd.Series) -> Optional[Tuple[float, str]]:
    """
    Returns (5.0, reason) if item should be auto-filtered without calling Gemini.
    Returns None if item passes and must be scored by Gemini.
    """
    if bool(row.get("is_liked", False)):
        return None

    cat = normalize_category(row.get("category", ""))
    name_tr = str(row.get("product_name_tr", "")).strip()
    orig = str(row.get("original_name", "")).strip()
    full_name = f"{name_tr} {orig}"

    # Favorites (pickles & eggs) NEVER get pre-filtered out, even if misclassified
    if FAVORITE_ALWAYS_KEEP_RE.search(full_name):
        return None

    deal_price = float(row.get("deal_price", 0) or 0)
    unit_val, unit_kind = resolve_unit_price(
        deal_price,
        str(row.get("unit_size", "")),
        str(row.get("price_per_kg_or_l", "")),
    )

    # 1. Non-food ('Diğer'): allow clothing under €15, filter everything else
    if cat == "Diğer":
        if CLOTHING_RE.search(full_name) and 0 < deal_price < CLOTHING_MAX_PRICE_EUR:
            return None
        return (5.0, "Otomatik: gıda dışı")

    # 2. Meat & Fish > €14/kg (only when unit is kg!)
    if cat == "Et ve Balık" and unit_kind == "kg" and unit_val is not None:
        if unit_val > MEAT_MAX_EUR_PER_KG:
            return (5.0, f"Otomatik: et > €{MEAT_MAX_EUR_PER_KG:.0f}/kg (€{unit_val:.2f}/kg)")

    # 3. Fruits & Vegetables > €2/kg (only when unit is kg!)
    if cat == "Meyve ve Sebze" and unit_kind == "kg" and unit_val is not None:
        if unit_val > PRODUCE_MAX_EUR_PER_KG:
            return (5.0, f"Otomatik: sebze/meyve > €{PRODUCE_MAX_EUR_PER_KG:.0f}/kg (€{unit_val:.2f}/kg)")

    # 4. Fizzy drinks / sodas > €0.50/L (word-boundary safe: never matches 'chocola'!)
    if (
        cat == "Atıştırmalık ve İçecek"
        and FIZZY_RE.search(full_name)
        and not FIZZY_EXCLUDE_RE.search(full_name)
        and unit_kind in ("L", "kg")
        and unit_val is not None
        and unit_val > FIZZY_MAX_EUR_PER_L
    ):
        return (5.0, f"Otomatik: içecek > €{FIZZY_MAX_EUR_PER_L:.2f}/L (€{unit_val:.2f}/{unit_kind})")

    # 5. Milk & Yogurt > €1.00/L (excludes cheese, butter, chocolate, plant milks)
    if (
        cat == "Süt Ürünleri ve Peynir"
        and MILK_YOGURT_RE.search(full_name)
        and not MILK_YOGURT_EXCLUDE_RE.search(full_name)
        and unit_kind in ("L", "kg")
        and unit_val is not None
        and unit_val > MILK_YOGURT_MAX_EUR_PER_L
    ):
        return (5.0, f"Otomatik: süt/yoğurt > €{MILK_YOGURT_MAX_EUR_PER_L:.2f}/L (€{unit_val:.2f}/{unit_kind})")

    return None

# ---------------------------------------------------------------------------
# SMART SUB-CLUSTERING FOR SCORING (FAST + HIGH COMPARISON ACCURACY)
# ---------------------------------------------------------------------------
def _sub_bucket_label(cat_name: str, text: str) -> str:
    t = text.lower()
    if cat_name == "Et ve Balık":
        if re.search(r"\b(domuz|varken|schwein|pork|spek|speck|ham|schinken|schnitzel|karbonad|kotelett|sosis|salam|worst|wurst|sucuk|frikandel|frikandell)\b", t):
            return "Domuz & Şarküteri"
        if re.search(r"\b(tavuk|hindi|piliç|kip|hähnchen|huhn|pute|puten|chicken|turkey|kanat|but|filet|fileto)\b", t):
            return "Tavuk & Hindi"
        if re.search(r"\b(balık|somon|ton|karides|midye|vis|fisch|zalm|lachs|tonijn|thunfisch|garnaal|garnelen|kabeljauw|haring)\b", t):
            return "Balık & Deniz"
        if re.search(r"\b(sığır|dana|kuzu|kıyma|biftek|antrikot|rund|rind|kalb|lamm|hack|gehakt|steak|burger|köfte|biefstuk)\b", t):
            return "Kırmızı Et & Kıyma"
        return "Diğer Et"
    if cat_name == "Meyve ve Sebze":
        if re.search(r"\b(patates|aardappel\w*|kartoffel\w*)\b", t):
            return "Patates"
        if re.search(r"\b(elma|muz|portakal|mandalin\w*|armut|üzüm|çilek|kivi|kaki|avokado|mango|ananas|limon|şeftali|erik|kiraz|karpuz|kavun|yaban\s+mersini|böğürtlen|ahududu|nar|appel\w*|apfel\w*|banaan|banane|sinaasappel|orange|mandarijn|mandarine|peer|birne|druiv\w*|traub\w*|aardbei|erdbeer|kiwi|framboos|blauwe\s+bes|heidelbeer|citroen|zitrone)\b", t):
            return "Meyve"
        return "Sebze"
    if cat_name == "Atıştırmalık ve İçecek":
        if FIZZY_RE.search(t) and not FIZZY_EXCLUDE_RE.search(t):
            return "Gazlı & Soğuk İçecek"
        if re.search(r"\b(su|water|wasser|meyve\s+suyu|sap|saft|çay|thee|tee|kahve|koffie|kaffee|bira|bier|şarap|wijn|wein|sütlü\s+içecek)\b", t):
            return "Diğer İçecek"
        if re.search(r"\b(çikolata|chocola\w*|schokolad\w*|milka|kinder|haribo|nutella|oreo|lindt|şeker|snoep|süß|bisküvi|koek\w*|keks\w*|kek|cake|pasta|gofret|wafel|dondurma|ijs|eis|tatlı|kurabiye)\b", t):
            return "Çikolata & Tatlı"
        return "Tuzlu Atıştırmalık"
    if cat_name == "Süt Ürünleri ve Peynir":
        if re.search(r"\b(peynir|kaas|käse|gouda|edam|mozzarella|cheddar|feta|brie|camembert|parmesan|emmental|grated|geraspt)\b", t):
            return "Peynir"
        return "Süt, Yoğurt & Krema"
    if cat_name == "Diğer Gıda":
        if FAVORITE_ALWAYS_KEEP_RE.search(t):
            return "Yumurta & Turşu"
        if re.search(r"\b(konserve|tonijn|fasulye|mısır|salça|sos|saus|soße|yağ|olie|öl|zeytin|olijf|baharat|ketçap|mayonez)\b", t):
            return "Konserve, Yağ & Sos"
        if re.search(r"\b(ekmek|brood|brot|tost|kruvasan|reçel|jam|bal|honing|honig|mısır\s+gevreği|muesli|yulaf|haver|hafer)\b", t):
            return "Kahvaltılık & Ekmek"
        return "Temel & Dondurulmuş Gıda"
    return cat_name

def build_scoring_groups(
    rows_by_cat: Dict[str, List[Tuple[int, str, str]]],
    max_chunk_size: int = SCORE_MAX_CHUNK_SIZE,
) -> List[Tuple[str, List[Tuple[int, str]]]]:
    """
    Input dict: {category: [(row_idx, sort_key_name, formatted_line), ...]}
    Returns ordered list of (group_label, [(row_idx, formatted_line), ...]).
    """
    groups: List[Tuple[str, List[Tuple[int, str]]]] = []
    for cat_name, items in rows_by_cat.items():
        if len(items) <= max_chunk_size:
            sorted_items = sorted(items, key=lambda x: x[1])
            groups.append((cat_name, [(i, line) for i, _, line in sorted_items]))
            continue

        buckets: Dict[str, List[Tuple[int, str, str]]] = {}
        for idx, name_key, line in items:
            sub = _sub_bucket_label(cat_name, name_key)
            buckets.setdefault(sub, []).append((idx, name_key, line))

        for sub_name, sub_items in buckets.items():
            sub_sorted = sorted(sub_items, key=lambda x: x[1])
            label_base = f"{cat_name} › {sub_name}"
            if len(sub_sorted) <= max_chunk_size:
                groups.append((label_base, [(i, line) for i, _, line in sub_sorted]))
            else:
                num_parts = (len(sub_sorted) + max_chunk_size - 1) // max_chunk_size
                for p in range(num_parts):
                    part = sub_sorted[p * max_chunk_size : (p + 1) * max_chunk_size]
                    groups.append(
                        (
                            f"{label_base} ({p + 1}/{num_parts})",
                            [(i, line) for i, _, line in part],
                        )
                    )
    return groups

# ---------------------------------------------------------------------------
# GOOGLE SHEETS & GEMINI CLIENTS
# ---------------------------------------------------------------------------
@st.cache_resource
def get_gsheets_conn():
    return st.connection("gsheets", type=GSheetsConnection)

@st.cache_resource
def get_gemini_client():
    return genai.Client(api_key=st.secrets["GEMINI_API_KEY"])

def _is_retryable_error(err: Exception) -> Tuple[bool, str]:
    msg = str(err).upper()
    if "503" in msg or "UNAVAILABLE" in msg:
        return (True, "Yoğunluk (503)")
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "QUOTA" in msg:
        return (True, "Hız sınırı (429)")
    if "504" in msg or "DEADLINE_EXCEEDED" in msg or "TIMEOUT" in msg:
        return (True, "Zaman aşımı (504)")
    if "500" in msg or "INTERNAL" in msg:
        return (True, "Sunucu hatası (500)")
    if "CONNECTION" in msg or "RESET" in msg or "TEMPORARILY" in msg:
        return (True, "Bağlantı hatası")
    return (False, str(err)[:80])

def _is_truncated_response(resp) -> bool:
    try:
        cands = getattr(resp, "candidates", None) or []
        if not cands:
            return False
        fr = str(getattr(cands[0], "finish_reason", "") or "").upper()
        return "MAX_TOKENS" in fr
    except Exception:
        return False

def _extract_retry_after_seconds(err_msg: str) -> Optional[float]:
    m = re.search(r"retry(?:\s+in)?\s+(\d+(?:\.\d+)?)\s*s", err_msg, re.IGNORECASE)
    if m:
        try:
            return max(2.0, min(float(RETRY_MAX_DELAY_SECONDS), float(m.group(1))))
        except ValueError:
            return None
    return None

def call_gemini_with_retry(
    client,
    model: str,
    contents,
    config,
    progress_bar=None,
    progress_value: float = 0.0,
    label: str = "",
    fallback_model: Optional[str] = None,
    max_retries: int = MAX_RETRIES,
    return_model: bool = False,
):
    """Retries transient Gemini errors with exponential backoff + jitter and optional fallback model."""
    clamped = max(0.0, min(1.0, float(progress_value)))
    models_to_try = [model]
    if fallback_model and fallback_model != model:
        models_to_try.append(fallback_model)

    last_err = None
    for m_idx, active_model in enumerate(models_to_try):
        model_attempts = max_retries if m_idx == 0 else max(3, max_retries // 2)
        for attempt in range(model_attempts + 1):
            try:
                resp = client.models.generate_content(
                    model=active_model,
                    contents=contents,
                    config=config,
                )
                return (resp, active_model) if return_model else resp
            except Exception as e:
                last_err = e
                retryable, short_reason = _is_retryable_error(e)
                if not retryable:
                    raise

                if attempt >= model_attempts:
                    if m_idx + 1 < len(models_to_try):
                        next_model = models_to_try[m_idx + 1]
                        if progress_bar is not None:
                            progress_bar.progress(
                                clamped,
                                text=f"{label} {active_model} yoğun, yedek modele ({next_model}) geçiliyor...",
                            )
                        time.sleep(2.0)
                        break
                    raise

                hinted = _extract_retry_after_seconds(str(e))
                base_wait = (
                    hinted
                    if hinted is not None
                    else min(RETRY_MAX_DELAY_SECONDS, RETRY_BASE_DELAY_SECONDS * (2 ** attempt))
                )
                wait_sec = round(base_wait + random.uniform(0.5, 2.0), 1)
                if progress_bar is not None:
                    progress_bar.progress(
                        clamped,
                        text=(
                            f"{label} {short_reason} [{active_model}], "
                            f"{wait_sec:.0f}s sonra tekrar deneniyor ({attempt + 1}/{model_attempts})..."
                        ),
                    )
                time.sleep(wait_sec)
    raise last_err

@st.cache_data(ttl=300, show_spinner=False)
def _read_sheet_cached() -> pd.DataFrame:
    """
    Reads deals worksheet from Google Sheets.
    Raises on connection/API errors instead of returning an empty DataFrame,
    so a transient outage can NEVER cause a subsequent save to wipe existing rows!
    """
    conn = get_gsheets_conn()
    df = conn.read(worksheet="deals", ttl=0)
    if df is None or df.empty:
        return pd.DataFrame(columns=SHEET_COLUMNS + ["_parsed_date"])
    for col in SHEET_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df = df[SHEET_COLUMNS].copy()
    df["deal_price"] = pd.to_numeric(df["deal_price"], errors="coerce")
    df["priority_score"] = pd.to_numeric(df["priority_score"], errors="coerce")
    for text_col in [
        "score_reason_tr",
        "product_name_tr",
        "original_name",
        "category",
        "unit_size",
        "price_per_kg_or_l",
        "market",
        "folder_date",
    ]:
        df[text_col] = (
            df[text_col]
            .fillna("")
            .astype(str)
            .str.strip()
            .replace({"nan": "", "None": ""})
        )
    df["category"] = df["category"].apply(normalize_category)
    df["is_liked"] = (
        df["is_liked"].astype(str).str.strip().str.lower().isin(["true", "1", "1.0", "yes"])
    )
    df = df[df["deal_price"].notna() & (df["deal_price"] > 0)].reset_index(drop=True)
    df["_parsed_date"] = df["folder_date"].apply(parse_dmy)
    return df

def load_deals_df(force_refresh: bool = False) -> Tuple[pd.DataFrame, Optional[str]]:
    if force_refresh:
        _read_sheet_cached.clear()
    try:
        return (_read_sheet_cached().copy(), None)
    except Exception as e:
        err_msg = str(e)
        if "worksheetnotfound" in err_msg.lower() or "not found" in err_msg.lower():
            return (pd.DataFrame(columns=SHEET_COLUMNS + ["_parsed_date"]), None)
        return (pd.DataFrame(columns=SHEET_COLUMNS + ["_parsed_date"]), err_msg)

def save_deals_df(df: pd.DataFrame):
    conn = get_gsheets_conn()
    out = df[SHEET_COLUMNS].copy()
    out["deal_price"] = pd.to_numeric(out["deal_price"], errors="coerce")
    out = out[out["deal_price"].notna() & (out["deal_price"] > 0)].copy()
    out["deal_price"] = out["deal_price"].round(2)
    scores = pd.to_numeric(out["priority_score"], errors="coerce")
    out["priority_score"] = scores.apply(
        lambda v: int(round(v)) if pd.notna(v) else ""
    )
    out["is_liked"] = out["is_liked"].astype(bool)
    for text_col in [
        "market",
        "folder_date",
        "product_name_tr",
        "original_name",
        "category",
        "unit_size",
        "price_per_kg_or_l",
        "score_reason_tr",
    ]:
        out[text_col] = out[text_col].fillna("").astype(str).replace({"nan": "", "None": ""})
    conn.update(worksheet="deals", data=out)
    _read_sheet_cached.clear()

# ---------------------------------------------------------------------------
# DATE & PDF HELPERS
# ---------------------------------------------------------------------------
def get_sorted_folder_dates(sub_df: pd.DataFrame) -> List[date]:
    if sub_df.empty or "_parsed_date" not in sub_df.columns:
        return []
    return sorted(sub_df["_parsed_date"].dropna().unique().tolist())

def find_active_folder_date(market_df: pd.DataFrame, target_date: date) -> Optional[str]:
    if market_df.empty or "_parsed_date" not in market_df.columns:
        return None
    sub = market_df[market_df["_parsed_date"].notna()]
    candidates = []
    for parsed, raw_str in zip(sub["_parsed_date"], sub["folder_date"]):
        if 0 <= (target_date - parsed).days < 7:
            candidates.append((parsed, raw_str))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]

def get_active_rows_for_selection(
    df: pd.DataFrame, selected_market: str, target_date: date
) -> Tuple[pd.DataFrame, Dict[str, str]]:
    if df.empty:
        return (df.copy(), {})
    active_map: Dict[str, str] = {}
    if selected_market == ALL_MARKETS_LABEL:
        for mkt, grp in df.groupby("market"):
            hit = find_active_folder_date(grp, target_date)
            if hit:
                active_map[str(mkt)] = hit
        if not active_map:
            return (df.iloc[0:0].copy(), {})
        mask = df.apply(
            lambda r: active_map.get(str(r["market"])) == str(r["folder_date"]), axis=1
        )
        return (df[mask].copy(), active_map)
    else:
        mkt_df = df[df["market"] == selected_market]
        hit = find_active_folder_date(mkt_df, target_date)
        if not hit:
            return (df.iloc[0:0].copy(), {})
        active_map[selected_market] = hit
        return (mkt_df[mkt_df["folder_date"] == hit].copy(), active_map)

def pick_initial_active_date(df: pd.DataFrame) -> date:
    today = date.today()
    if df.empty:
        return today
    _, active_map = get_active_rows_for_selection(df, ALL_MARKETS_LABEL, today)
    if active_map:
        return today
    all_dates = get_sorted_folder_dates(df)
    return all_dates[-1] if all_dates else today

def pdf_page_to_jpeg(
    page: fitz.Page,
    target_width: int = IMAGE_TARGET_WIDTH,
    max_height: int = IMAGE_MAX_HEIGHT,
) -> bytes:
    scale_w = target_width / max(page.rect.width, 1.0)
    scale_h = max_height / max(page.rect.height, 1.0)
    scale = min(scale_w, scale_h)
    mat = fitz.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB, alpha=False)
    return pix.tobytes("jpeg", jpg_quality=JPEG_QUALITY)

# ---------------------------------------------------------------------------
# GEMINI STAGE 1: RESILIENT PARSING
# ---------------------------------------------------------------------------
def detect_folder_meta(pdf_bytes: bytes, known_markets: List[str]) -> Tuple[FolderMeta, int]:
    client = get_gemini_client()
    parts = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        page_count = len(doc)
        if page_count == 0:
            raise ValueError("PDF dosyası boş (0 sayfa).")
        parts.append(
            types.Part.from_bytes(
                data=pdf_page_to_jpeg(doc[0], target_width=1200, max_height=1800),
                mime_type="image/jpeg",
            )
        )
        if page_count > 1:
            parts.append(
                types.Part.from_bytes(
                    data=pdf_page_to_jpeg(doc[1], target_width=1000, max_height=1500),
                    mime_type="image/jpeg",
                )
            )

    today = date.today()
    prompt = f"""
    Inspect the cover page (and page 2 if attached) of this supermarket flyer.
    Today's date is {format_dmy(today)} (year {today.year}).
    1. Identify the supermarket brand and detect the country (NL or DE) from the language (Dutch = NL, German = DE).
    2. Normalize the market name against already-known markets if it matches: {known_markets}
       (e.g. LIDL in Dutch -> 'Lidl NL', Aldi in German -> 'Aldi DE', Albert Heijn -> 'Albert Heijn NL').
    3. Find the START date of the flyer validity period ("geldig van", "vanaf", "ab Montag", "ab", etc.) as DD-MM-YYYY.
       Do NOT return the end date. If the year is omitted, infer {today.year} (or {today.year + 1} if today is December and the flyer is for January).
    """
    parts.append(prompt)
    resp = call_gemini_with_retry(
        client=client,
        model=PARSE_MODEL_NAME,
        contents=parts,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=FolderMeta,
            temperature=0.0,
        ),
        label="Kapak analizi:",
    )
    meta = FolderMeta.model_validate_json(resp.text)
    meta.market = normalize_market_name(meta.market, known_markets)
    meta.folder_date = fix_folder_date(meta.folder_date, today)
    return (meta, page_count)

def _extract_pages_chunk(
    client,
    doc: fitz.Document,
    page_indices: List[int],
    extract_prompt: str,
    progress_bar,
    progress_value: float,
    failed_pages: List[str],
) -> List[dict]:
    label = f"Sayfa {page_indices[0] + 1}" + (
        f"-{page_indices[-1] + 1}" if len(page_indices) > 1 else ""
    )
    parts = [
        types.Part.from_bytes(data=pdf_page_to_jpeg(doc[p]), mime_type="image/jpeg")
        for p in page_indices
    ]
    parts.append(extract_prompt)

    try:
        resp = call_gemini_with_retry(
            client=client,
            model=PARSE_MODEL_NAME,
            contents=parts,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=DealBatch,
                temperature=0.1,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            ),
            progress_bar=progress_bar,
            progress_value=progress_value,
            label=f"{label}:",
        )
        if _is_truncated_response(resp) and len(page_indices) > 1:
            raise ValueError("JSON çıktı limiti aşıldı, tek sayfa olarak bölünüyor.")
        batch = DealBatch.model_validate_json(resp.text)
    except Exception as e:
        if len(page_indices) > 1:
            out: List[dict] = []
            for p in page_indices:
                out.extend(
                    _extract_pages_chunk(
                        client, doc, [p], extract_prompt, progress_bar, progress_value, failed_pages
                    )
                )
            return out
        failed_pages.append(f"{label} ({str(e)[:60]})")
        return []

    deals: List[dict] = []
    for d in batch.deals:
        if d.deal_price is None or d.deal_price <= 0:
            continue
        item = d.model_dump()
        item["category"] = normalize_category(item.get("category", ""))
        item["product_name_tr"] = str(item.get("product_name_tr", "")).strip()
        item["original_name"] = str(item.get("original_name", "")).strip() or item["product_name_tr"]
        item["unit_size"] = str(item.get("unit_size", "")).strip()
        item["deal_price"] = round(float(item["deal_price"]), 2)
        raw_pkg = str(item.get("price_per_kg_or_l", "")).strip()
        u_val, u_kind = resolve_unit_price(item["deal_price"], item["unit_size"], raw_pkg)
        item["price_per_kg_or_l"] = format_unit_price(u_val, u_kind) if u_val else raw_pkg
        if item["product_name_tr"]:
            deals.append(item)
    return deals

def extract_deals_from_pdf(
    pdf_bytes: bytes, progress_bar
) -> Tuple[List[dict], List[str]]:
    client = get_gemini_client()
    all_deals: List[dict] = []
    failed_pages: List[str] = []

    extract_prompt = """
    Extract ALL paid product deals/offers visible on these supermarket flyer pages.
    Rules:
    - SKIP loyalty-point rewards ("Lidl punten", "gratis met punten", "sparen"), bottle deposits ("statiegeld", "Pfand"), coupons without price, or free (€0.00) items.
    - Ignore crossed-out old/regular prices ("van", "adviesprijs", "UVP"). Always extract the FINAL discounted Euro price (> 0).
    - Multi-buy deals:
      * "2 voor €5.00" (each 500g) -> deal_price: 5.00, unit_size: "2x500g", price_per_kg_or_l: "€5.00/kg".
      * "1+1 gratis" (normal price €4.00, each 500g) -> deal_price: 4.00, unit_size: "2x500g (1+1)", price_per_kg_or_l: "€4.00/kg".
      * "2e halve prijs" -> compute effective total for 2 packs and set unit_size to "2x...".
    - ALWAYS convert per-100g / per-100ml / per-500g prices into normalized per-kg or per-L (e.g., €1.49/100g -> "€14.90/kg"). If no unit price is printed but weight/volume IS shown, calculate it cleanly!
    - Keep original_name in Dutch/German. Translate product_name_tr concisely and accurately into Turkish.
    - Category must be EXACTLY one of:
      * 'Et ve Balık' (meat, poultry, fish, seafood, sliced deli meats)
      * 'Meyve ve Sebze' (fresh fruits, vegetables, potatoes, herbs)
      * 'Süt Ürünleri ve Peynir' (milk, cheese, yogurt, butter, cream, quark)
      * 'Atıştırmalık ve İçecek' (chocolate, candy, chips, snacks, cola, juice, coffee, tea, alcohol, drinks)
      * 'Diğer Gıda' (eggs, pickles/turşu, bread, pasta, oil, sauces, canned, frozen meals, bakery)
      * 'Diğer' (clothing, apparel, shoes, tools, cleaning, plants, flowers, electronics, non-food)
    - Skip non-product banner ads or page numbers.
    """

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        total_pages = len(doc)
        for start_idx in range(0, total_pages, PARSE_BATCH_SIZE):
            end_idx = min(start_idx + PARSE_BATCH_SIZE, total_pages)
            page_indices = list(range(start_idx, end_idx))
            progress_bar.progress(
                start_idx / max(total_pages, 1),
                text=f"Sayfa {start_idx + 1}-{end_idx} / {total_pages} okunuyor...",
            )
            deals = _extract_pages_chunk(
                client,
                doc,
                page_indices,
                extract_prompt,
                progress_bar,
                start_idx / max(total_pages, 1),
                failed_pages,
            )
            all_deals.extend(deals)
            progress_bar.progress(
                end_idx / max(total_pages, 1),
                text=f"Sayfa {end_idx}/{total_pages} tamamlandı ({len(all_deals)} ürün bulundu)...",
            )

    return (all_deals, failed_pages)

# ---------------------------------------------------------------------------
# GEMINI STAGE 2: FAST, ACCURATE, RESILIENT CATEGORY/SUB-BUCKET SCORING
# ---------------------------------------------------------------------------
def _row_identity_key(row: pd.Series) -> str:
    return (
        f"{str(row.get('market', '')).strip().lower()}|"
        f"{str(row.get('folder_date', '')).strip()}|"
        f"{str(row.get('original_name', '')).strip().lower()}"
    )

def _group_base_category(group_label: str) -> str:
    return group_label.split("›", 1)[0].strip()

def _normalize_group_base(group_label: str) -> str:
    g = re.sub(r"\s*\[[AB]\]", "", group_label)
    g = g.replace(" (eksikler)", "")
    g = re.sub(r"\s*\(\d+/\d+\)$", "", g)
    return g.strip()

def _score_chunk_recursive(
    client,
    group_label: str,
    group_category: str,
    chunk_items: List[Tuple[int, str]],
    liked_types: List[str],
    updated_df: pd.DataFrame,
    progress_bar,
    progress_value: float,
    failed_chunks: List[str],
    failed_records: List[dict],
    used_fallback_groups: Set[str],
    fallback_model: Optional[str] = SCORE_FALLBACK_MODEL_NAME,
    allow_missing_followup: bool = True,
) -> int:
    expected_ids: Set[int] = {idx for idx, _ in chunk_items}
    items_text = "\n".join(line for _, line in chunk_items)
    liked_str = ", ".join(liked_types[:40]) if liked_types else "Yok"

    prompt = f"""
    You are a sharp grocery deal analyst for a household in the NL/DE border area (Lidl/Aldi/AH).
    Group: **{group_label}**

    Score EVERY item below from 1 to 10 (10 = amazing grab-it-fast bargain, 1 = skip/bad value).
    Each line: `row_index|market|date|product|deal_price [unit_price]`

    Preferences:
    {SCORING_PREFERENCES}

    Liked Product Types (watch for price drops regardless of brand):
    {liked_str}

    ITEMS (compare directly across markets & weeks):
    {items_text}

    Output a score (1-10) and concise Turkish reason (max 8-10 words) for every `row_index` listed above.
    """

    def _split_and_retry() -> int:
        mid = len(chunk_items) // 2
        time.sleep(1.5)
        c1 = _score_chunk_recursive(
            client, f"{group_label} [A]", group_category, chunk_items[:mid], liked_types,
            updated_df, progress_bar, progress_value, failed_chunks, failed_records,
            used_fallback_groups, fallback_model=fallback_model,
            allow_missing_followup=allow_missing_followup,
        )
        time.sleep(1.5)
        c2 = _score_chunk_recursive(
            client, f"{group_label} [B]", group_category, chunk_items[mid:], liked_types,
            updated_df, progress_bar, progress_value, failed_chunks, failed_records,
            used_fallback_groups, fallback_model=fallback_model,
            allow_missing_followup=allow_missing_followup,
        )
        return c1 + c2

    def _record_failure(err_text: str):
        short_err = err_text[:90]
        failed_chunks.append(f"{group_label} ({short_err})")
        row_keys = [
            _row_identity_key(updated_df.loc[rid])
            for rid in sorted(expected_ids)
            if rid in updated_df.index
        ]
        failed_records.append(
            {
                "group": group_label,
                "category": group_category,
                "row_keys": row_keys,
                "error": short_err,
            }
        )

    try:
        resp, used_model = call_gemini_with_retry(
            client=client,
            model=SCORE_MODEL_NAME,
            contents=[prompt],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ScoreBatch,
                temperature=0.1,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            ),
            progress_bar=progress_bar,
            progress_value=progress_value,
            label=f"[{group_label}]",
            fallback_model=fallback_model,
            return_model=True,
        )
        if used_model != SCORE_MODEL_NAME:
            used_fallback_groups.add(group_label)
        if _is_truncated_response(resp) and len(chunk_items) > SCORE_MIN_SPLIT_SIZE:
            raise ValueError("Çıktı kesildi (MAX_TOKENS).")
        result = ScoreBatch.model_validate_json(resp.text)
    except (ValidationError, json.JSONDecodeError, ValueError) as e:
        if len(chunk_items) > SCORE_MIN_SPLIT_SIZE:
            return _split_and_retry()
        _record_failure(str(e))
        return 0
    except Exception as e:
        retryable, _ = _is_retryable_error(e)
        if retryable and len(chunk_items) > SCORE_MIN_SPLIT_SIZE:
            if progress_bar is not None:
                progress_bar.progress(
                    max(0.0, min(1.0, float(progress_value))),
                    text=f"[{group_label}] yoğunluk devam ediyor, grup ikiye bölünüp tekrar deneniyor...",
                )
            return _split_and_retry()
        _record_failure(str(e))
        return 0

    scored_ids: Set[int] = set()
    for sc in result.scores:
        rid = int(sc.row_index)
        if rid in expected_ids and rid in updated_df.index:
            score_val = max(1, min(10, int(sc.priority_score)))
            updated_df.at[rid, "priority_score"] = float(score_val)
            updated_df.at[rid, "score_reason_tr"] = str(sc.score_reason_tr).strip()
            scored_ids.add(rid)

    missing_ids = expected_ids - scored_ids
    if allow_missing_followup and 0 < len(missing_ids) < len(expected_ids):
        missing_items = [(i, l) for i, l in chunk_items if i in missing_ids]
        extra = _score_chunk_recursive(
            client, f"{group_label} (eksikler)", group_category, missing_items,
            liked_types, updated_df, progress_bar, progress_value, failed_chunks,
            failed_records, used_fallback_groups, fallback_model=fallback_model,
            allow_missing_followup=False,
        )
        return len(scored_ids) + extra

    return len(scored_ids)

def prepare_scoring_plan(
    df: pd.DataFrame,
    active_dt: date,
    score_all: bool = False,
    selected_categories: Optional[Set[str]] = None,
    selected_groups: Optional[Set[str]] = None,
    only_unscored: bool = False,
    only_row_keys: Optional[Set[str]] = None,
) -> Tuple[pd.DataFrame, Dict[int, Tuple[float, str]], List[Tuple[str, List[Tuple[int, str]]]]]:
    if score_all:
        window_df = df.copy()
    else:
        start_win = active_dt - timedelta(days=14)
        end_win = active_dt + timedelta(days=13)
        mask = df["_parsed_date"].apply(lambda d: d is not None and start_win <= d <= end_win)
        window_df = df[mask].copy()

    if selected_categories is not None:
        window_df = window_df[
            window_df["category"].apply(normalize_category).isin(selected_categories)
        ].copy()

    if only_row_keys is not None:
        window_df = window_df[
            window_df.apply(lambda r: _row_identity_key(r) in only_row_keys, axis=1)
        ].copy()

    if only_unscored:
        window_df = window_df[pd.to_numeric(window_df["priority_score"], errors="coerce").isna()].copy()

    auto_decisions: Dict[int, Tuple[float, str]] = {}
    rows_by_cat: Dict[str, List[Tuple[int, str, str]]] = {}

    for idx, row in window_df.iterrows():
        skip_result = pre_filter_item(row)
        if skip_result is not None:
            auto_decisions[int(idx)] = skip_result
        else:
            cat = normalize_category(row.get("category", ""))
            deal_price = float(row.get("deal_price", 0) or 0)
            unit_size = str(row.get("unit_size", "")).strip()
            raw_pkg = str(row.get("price_per_kg_or_l", "")).strip()
            u_val, u_kind = resolve_unit_price(deal_price, unit_size, raw_pkg)
            norm_pkg = format_unit_price(u_val, u_kind) if u_val else raw_pkg
            pkg_part = f" [{norm_pkg}]" if norm_pkg else ""
            unit_part = f" {unit_size}" if unit_size else ""
            name_tr = str(row.get("product_name_tr", "")).strip()
            raw_d = str(row.get("folder_date", "")).strip()
            short_d = raw_d[:5] if len(raw_d) >= 5 else raw_d
            line = (
                f"{int(idx)}|{row['market']}|{short_d}|"
                f"{name_tr}{unit_part}|€{deal_price:.2f}{pkg_part}"
            )
            rows_by_cat.setdefault(cat, []).append((int(idx), name_tr.lower(), line))

    groups = build_scoring_groups(rows_by_cat, max_chunk_size=SCORE_MAX_CHUNK_SIZE)
    if selected_groups is not None:
        norm_sel = {_normalize_group_base(g) for g in selected_groups}
        groups = [
            (g_lbl, items)
            for g_lbl, items in groups
            if _normalize_group_base(g_lbl) in norm_sel or g_lbl in selected_groups
        ]
        allowed_cats = {_group_base_category(g_lbl) for g_lbl, _ in groups}
        if selected_categories is None:
            auto_decisions = {
                idx: dec
                for idx, dec in auto_decisions.items()
                if normalize_category(window_df.loc[idx, "category"]) in allowed_cats
            }

    return (window_df, auto_decisions, groups)

def run_scoring(
    df: pd.DataFrame,
    active_dt: date,
    score_all: bool = False,
    selected_categories: Optional[Set[str]] = None,
    selected_groups: Optional[Set[str]] = None,
    only_unscored: bool = False,
    only_row_keys: Optional[Set[str]] = None,
    use_fallback_model: bool = True,
    progress_bar=None,
) -> Tuple[pd.DataFrame, dict]:
    updated_df = df.copy()
    updated_df["score_reason_tr"] = updated_df["score_reason_tr"].fillna("").astype(str)
    updated_df["priority_score"] = pd.to_numeric(updated_df["priority_score"], errors="coerce")

    window_df, auto_decisions, groups = prepare_scoring_plan(
        df,
        active_dt,
        score_all=score_all,
        selected_categories=selected_categories,
        selected_groups=selected_groups,
        only_unscored=only_unscored,
        only_row_keys=only_row_keys,
    )
    if window_df.empty:
        return (
            updated_df,
            {
                "total": 0, "auto": 0, "ai_scored": 0, "ai_target": 0,
                "failed": [], "failed_records": [], "failed_categories": [],
                "failed_groups": [], "failed_row_keys": [], "fallback_groups": [],
            },
        )

    for idx, (sc_val, sc_reason) in auto_decisions.items():
        updated_df.at[idx, "priority_score"] = sc_val
        updated_df.at[idx, "score_reason_tr"] = sc_reason

    for idx, row in window_df.iterrows():
        if not str(row.get("price_per_kg_or_l", "")).strip():
            u_val, u_kind = resolve_unit_price(
                float(row.get("deal_price", 0) or 0),
                str(row.get("unit_size", "")),
                "",
            )
            if u_val:
                updated_df.at[idx, "price_per_kg_or_l"] = format_unit_price(u_val, u_kind)

    ai_target = sum(len(items) for _, items in groups)
    if not groups:
        if progress_bar is not None:
            progress_bar.progress(
                1.0, text=f"Seçili ürünler ({len(auto_decisions)}) kural filtresiyle puanlandı."
            )
        return (
            updated_df,
            {
                "total": len(window_df), "auto": len(auto_decisions),
                "ai_scored": 0, "ai_target": 0,
                "failed": [], "failed_records": [], "failed_categories": [],
                "failed_groups": [], "failed_row_keys": [], "fallback_groups": [],
            },
        )

    liked_types = sorted(
        set(
            str(x).strip()
            for x in df.loc[df["is_liked"] == True, "product_name_tr"].dropna().tolist()
            if str(x).strip()
        )
    )

    client = get_gemini_client()
    failed_chunks: List[str] = []
    failed_records: List[dict] = []
    used_fallback_groups: Set[str] = set()
    ai_scored = 0
    total_groups = len(groups)
    fallback_model = SCORE_FALLBACK_MODEL_NAME if use_fallback_model else None

    for g_i, (group_label, chunk_items) in enumerate(groups):
        if g_i > 0:
            time.sleep(INTER_GROUP_DELAY_SECONDS)
        pct = g_i / max(total_groups, 1)
        if progress_bar is not None:
            progress_bar.progress(
                pct,
                text=f"[{group_label}] ({g_i + 1}/{total_groups}): {len(chunk_items)} ürün puanlanıyor...",
            )
        ai_scored += _score_chunk_recursive(
            client=client,
            group_label=group_label,
            group_category=_group_base_category(group_label),
            chunk_items=chunk_items,
            liked_types=liked_types,
            updated_df=updated_df,
            progress_bar=progress_bar,
            progress_value=pct,
            failed_chunks=failed_chunks,
            failed_records=failed_records,
            used_fallback_groups=used_fallback_groups,
            fallback_model=fallback_model,
        )
        if progress_bar is not None:
            progress_bar.progress(
                (g_i + 1) / max(total_groups, 1),
                text=f"{group_label} tamamlandı ({g_i + 1}/{total_groups} grup, {ai_scored}/{ai_target} ürün puanlandı)...",
            )

    failed_cats = sorted({r["category"] for r in failed_records})
    failed_grps = sorted({_normalize_group_base(r["group"]) for r in failed_records})
    failed_keys = sorted({k for r in failed_records for k in r["row_keys"]})

    report = {
        "total": len(window_df),
        "auto": len(auto_decisions),
        "ai_scored": ai_scored,
        "ai_target": ai_target,
        "failed": failed_chunks,
        "failed_records": failed_records,
        "failed_categories": failed_cats,
        "failed_groups": failed_grps,
        "failed_row_keys": failed_keys,
        "fallback_groups": sorted(used_fallback_groups),
    }
    return (updated_df, report)

# ---------------------------------------------------------------------------
# SESSION STATE INITIALIZATION
# ---------------------------------------------------------------------------
if "df" not in st.session_state:
    loaded_df, load_err = load_deals_df()
    st.session_state.df = loaded_df
    st.session_state.sheet_error = load_err
if "sheet_error" not in st.session_state:
    st.session_state.sheet_error = None
if "active_date" not in st.session_state:
    st.session_state.active_date = pick_initial_active_date(st.session_state.df)
if "view_liked" not in st.session_state:
    st.session_state.view_liked = False
if "dirty_like_ids" not in st.session_state:
    st.session_state.dirty_like_ids = set()
if "toast_msg" not in st.session_state:
    st.session_state.toast_msg = None
if "last_score_report" not in st.session_state:
    st.session_state.last_score_report = None
if "score_preset_mode" not in st.session_state:
    st.session_state.score_preset_mode = None
if "upload_meta" not in st.session_state:
    st.session_state.upload_meta = None
if "show_all_rows" not in st.session_state:
    st.session_state.show_all_rows = False
if "filter_signature" not in st.session_state:
    st.session_state.filter_signature = ""

df = st.session_state.df
likes_dirty = len(st.session_state.dirty_like_ids) > 0

if st.session_state.toast_msg:
    icon, msg = st.session_state.toast_msg
    st.toast(msg, icon=icon)
    st.session_state.toast_msg = None

if st.session_state.sheet_error:
    st.error(
        f"Google Sheets bağlantısı kurulamadı — veri güvenliği için kaydetme/yükleme geçici olarak durduruldu.\n\nDetay: `{st.session_state.sheet_error}`"
    )
    if st.button("🔄 Bağlantıyı Tekrar Dene", type="primary"):
        loaded_df, load_err = load_deals_df(force_refresh=True)
        st.session_state.df = loaded_df
        st.session_state.sheet_error = load_err
        if not load_err:
            st.session_state.active_date = pick_initial_active_date(loaded_df)
        st.rerun()

if st.session_state.last_score_report and st.session_state.last_score_report.get("failed"):
    rep = st.session_state.last_score_report
    with st.expander(
        f"⚠️ Son puanlamada {len(rep['failed'])} grup atlandı ({rep['ai_scored']}/{rep['ai_target']} puanlandı)",
        expanded=True,
    ):
        for f_msg in rep["failed"]:
            st.write(f"- {f_msg}")
        if rep.get("failed_categories"):
            st.caption(f"Atlanan kategoriler: {', '.join(rep['failed_categories'])}")
        b1, b2 = st.columns(2)
        with b1:
            if st.button(
                "🔁 Atlananları Seç ve Tekrar Dene",
                key="retry_failed_scores",
                type="primary",
                use_container_width=True,
            ):
                st.session_state.score_preset_mode = "failed"
                score_confirm_dialog()
        with b2:
            if st.button("Uyarıyı Kapat", key="dismiss_score_warn", use_container_width=True):
                st.session_state.last_score_report = None
                st.rerun()

# ---------------------------------------------------------------------------
# DIALOGS: UPLOAD (2-STEP, VERSION-SAFE), SCORE (WITH PREVIEW), MANAGE FLYERS
# ---------------------------------------------------------------------------
def _reset_upload_meta():
    st.session_state.upload_meta = None

@st.dialog("Broşür Yükle (PDF)")
def upload_dialog():
    if st.session_state.sheet_error:
        st.error("Google Sheets bağlı değil. Önce bağlantıyı yenileyin.")
        return

    uploaded_file = st.file_uploader("Haftalık PDF broşürünü seçin", type=["pdf"])
    if uploaded_file is None:
        st.session_state.upload_meta = None
        return

    pdf_bytes = uploaded_file.read()
    pdf_hash = hashlib.sha256(pdf_bytes).hexdigest()[:16]
    known_markets = (
        sorted(df["market"].dropna().unique().tolist()) if not df.empty else []
    )

    # Step 1: Detect market & start date inline (falls straight through to Step 2)
    if (
        st.session_state.upload_meta is None
        or st.session_state.upload_meta.get("hash") != pdf_hash
    ):
        if st.button("1. Kapaktan Market ve Tarih Bul", type="primary", use_container_width=True):
            try:
                with st.spinner("Kapak sayfası analiz ediliyor..."):
                    meta, page_count = detect_folder_meta(pdf_bytes, known_markets)
                st.session_state.upload_meta = {
                    "hash": pdf_hash,
                    "market": meta.market,
                    "folder_date": meta.folder_date,
                    "page_count": page_count,
                }
            except Exception as e:
                st.error(f"Kapak okunamadı: {e}")
                return
        else:
            return

    # Step 2: Confirm / Edit detected metadata & extract all pages
    info = st.session_state.upload_meta
    st.caption(f"📄 **{info['page_count']} sayfa** tespit edildi. Bilgileri kontrol edip onaylayın:")

    c1, c2 = st.columns([1.2, 1.0])
    with c1:
        market_val = st.text_input(
            "Market (ülke koduyla)",
            value=info["market"],
            help="Örn: Lidl NL, Lidl DE, Aldi NL, Albert Heijn NL",
            key=f"um_mkt_{pdf_hash}",
        )
    with c2:
        default_dt = parse_dmy(info["folder_date"]) or date.today()
        chosen_dt = st.date_input(
            "Başlangıç Tarihi",
            value=default_dt,
            format="DD-MM-YYYY",
            key=f"um_dt_{pdf_hash}",
        )

    final_market = normalize_market_name(market_val, known_markets)
    final_date_str = format_dmy(chosen_dt)

    dup_exists = False
    dup_mode = "append"
    if not df.empty:
        dup_df = df[
            (df["market"].str.lower() == final_market.lower())
            & (df["folder_date"] == final_date_str)
        ]
        if not dup_df.empty:
            dup_exists = True
            st.warning(
                f"**{final_market}** için **{final_date_str}** tarihinde zaten **{len(dup_df)} ürün** yüklü."
            )
            dup_choice = st.radio(
                "Ne yapılsın?",
                options=["İptal", "Mevcut broşürü değiştir", "Üzerine ekle (çiftler elenir)"],
                horizontal=False,
            )
            if dup_choice == "Mevcut broşürü değiştir":
                dup_mode = "replace"
            elif dup_choice == "Üzerine ekle (çiftler elenir)":
                dup_mode = "append"
            else:
                dup_mode = "cancel"

    b1, b2 = st.columns([1, 2])
    with b1:
        st.button("Yeniden Tara", on_click=_reset_upload_meta, use_container_width=True)
    with b2:
        btn_disabled = dup_exists and dup_mode == "cancel"
        if st.button(
            "2. Ürünleri Çıkar ve Kaydet",
            type="primary",
            use_container_width=True,
            disabled=btn_disabled,
        ):
            pbar = st.progress(0, text="PDF işleniyor...")
            new_deals, failed_pages = extract_deals_from_pdf(pdf_bytes, pbar)

            if not new_deals:
                st.error("Broşürden ürün çıkarılamadı.")
                if failed_pages:
                    st.write("Hata alınan sayfalar:", ", ".join(failed_pages))
                return

            new_rows = [
                {
                    "market": final_market,
                    "folder_date": final_date_str,
                    "product_name_tr": d["product_name_tr"],
                    "original_name": d["original_name"],
                    "category": d["category"],
                    "deal_price": d["deal_price"],
                    "unit_size": d["unit_size"],
                    "price_per_kg_or_l": d["price_per_kg_or_l"],
                    "priority_score": None,
                    "score_reason_tr": "",
                    "is_liked": False,
                }
                for d in new_deals
            ]
            new_df = pd.DataFrame(new_rows)
            new_df = new_df[new_df["deal_price"] > 0].copy()
            new_df["_dk_name"] = new_df["original_name"].str.lower().str.strip()
            new_df["_dk_unit"] = new_df["unit_size"].str.lower().str.strip()
            new_df["_dk_price"] = new_df["deal_price"].round(2)
            new_df = new_df.drop_duplicates(
                subset=["market", "folder_date", "_dk_name", "_dk_unit", "_dk_price"],
                keep="first",
            ).drop(columns=["_dk_name", "_dk_unit", "_dk_price"])

            base_df = st.session_state.df[SHEET_COLUMNS].copy()
            if dup_exists and dup_mode == "replace":
                base_df = base_df[
                    ~(
                        (base_df["market"].str.lower() == final_market.lower())
                        & (base_df["folder_date"] == final_date_str)
                    )
                ]
            elif dup_exists and dup_mode == "append":
                existing_keys = set(
                    zip(
                        base_df["market"].str.lower().str.strip(),
                        base_df["folder_date"].str.strip(),
                        base_df["original_name"].str.lower().str.strip(),
                        base_df["unit_size"].str.lower().str.strip(),
                        pd.to_numeric(base_df["deal_price"], errors="coerce").round(2),
                    )
                )
                keep_mask = [
                    (
                        str(r["market"]).lower().strip(),
                        str(r["folder_date"]).strip(),
                        str(r["original_name"]).lower().strip(),
                        str(r["unit_size"]).lower().strip(),
                        round(float(r["deal_price"]), 2),
                    )
                    not in existing_keys
                    for _, r in new_df.iterrows()
                ]
                new_df = new_df[keep_mask]

            combined = pd.concat([base_df, new_df], ignore_index=True)
            with st.spinner("Google Sheets'e kaydediliyor..."):
                save_deals_df(combined)
                loaded_df, load_err = load_deals_df(force_refresh=True)
                st.session_state.df = loaded_df
                st.session_state.sheet_error = load_err
                st.session_state.dirty_like_ids = set()
                st.session_state.upload_meta = None
                st.session_state.active_date = chosen_dt

            warn_suffix = f" ({len(failed_pages)} sayfa atlandı)" if failed_pages else ""
            st.session_state.toast_msg = (
                "⚠️" if failed_pages else "✅",
                f"{final_market} ({final_date_str}): {len(new_df)} ürün kaydedildi{warn_suffix}.",
            )
            st.rerun()

@st.dialog("Puanlamayı Başlat")
def score_confirm_dialog():
    if st.session_state.sheet_error:
        st.error("Google Sheets bağlı değil. Önce bağlantıyı yenileyin.")
        return

    rep = st.session_state.last_score_report or {}
    has_failed_keys = bool(rep.get("failed_row_keys"))
    preset = st.session_state.pop("score_preset_mode", None)

    scope = st.radio(
        "Tarih kapsamı",
        options=["Aktif pencere (±2 hafta)", "Tüm yüklü broşürler"],
        horizontal=True,
        key="sc_scope",
    )
    score_all = scope == "Tüm yüklü broşürler"

    mode_options = ["Tümünü yeniden puanla", "Sadece puanlanmamışlar"]
    if has_failed_keys:
        mode_options.append("Sadece son denemede atlananlar")

    default_mode_idx = (
        mode_options.index("Sadece son denemede atlananlar")
        if (preset == "failed" and has_failed_keys)
        else 0
    )
    run_mode = st.radio(
        "Hangi ürünler puanlansın?",
        options=mode_options,
        index=default_mode_idx,
        horizontal=True,
        key="sc_mode",
    )
    only_unscored = run_mode == "Sadece puanlanmamışlar"
    only_row_keys = set(rep["failed_row_keys"]) if run_mode == "Sadece son denemede atlananlar" else None

    default_cats = (
        [c for c in rep.get("failed_categories", []) if c in VALID_PRODUCT_CATEGORIES]
        if (run_mode == "Sadece son denemede atlananlar" and rep.get("failed_categories"))
        else VALID_PRODUCT_CATEGORIES
    )
    selected_cats = st.multiselect(
        "Kategoriler",
        options=VALID_PRODUCT_CATEGORIES,
        default=default_cats,
        key="sc_cats",
    )
    if not selected_cats:
        st.warning("En az bir kategori seçin.")
        return

    _, _, available_groups = prepare_scoring_plan(
        st.session_state.df,
        st.session_state.active_date,
        score_all=score_all,
        selected_categories=set(selected_cats),
        only_unscored=only_unscored,
        only_row_keys=only_row_keys,
    )
    group_options = sorted({_normalize_group_base(g) for g, _ in available_groups})

    selected_groups = None
    if len(group_options) > 1:
        default_groups = (
            [g for g in rep.get("failed_groups", []) if g in group_options]
            if (run_mode == "Sadece son denemede atlananlar" and rep.get("failed_groups"))
            else group_options
        )
        chosen = st.multiselect(
            "Alt ürün türleri (istersen sadece atlanan türü seç)",
            options=group_options,
            default=default_groups,
            key="sc_groups",
        )
        if not chosen:
            st.warning("En az bir ürün türü seçin.")
            return
        selected_groups = set(chosen)

    use_fallback = st.checkbox(
        f"{SCORE_MODEL_NAME} yoğun kalırsa yedek modele ({SCORE_FALLBACK_MODEL_NAME}) otomatik geç",
        value=True,
        key="sc_fallback",
    )

    window_df, auto_decisions, groups = prepare_scoring_plan(
        st.session_state.df,
        st.session_state.active_date,
        score_all=score_all,
        selected_categories=set(selected_cats),
        selected_groups=selected_groups,
        only_unscored=only_unscored,
        only_row_keys=only_row_keys,
    )
    ai_count = sum(len(items) for _, items in groups)

    st.info(
        f"**{len(window_df)} ürün** eşleşti → "
        f"**{len(auto_decisions)}** ürün kuraldan otomatik **5/10** alacak, "
        f"**{ai_count}** ürün **{len(groups)} grupta** puanlanacak."
    )
    if len(window_df) == 0 or (ai_count == 0 and len(auto_decisions) == 0):
        st.warning("Bu seçimle puanlanacak ürün bulunamadı.")
        return

    c1, c2 = st.columns(2)
    with c1:
        if st.button("İptal", use_container_width=True):
            st.rerun()
    with c2:
        if st.button("Evet, Seçilenleri Puanla", type="primary", use_container_width=True):
            pbar = st.progress(0, text="Kural filtresi uygulanıyor...")
            scored_df, report = run_scoring(
                st.session_state.df,
                st.session_state.active_date,
                score_all=score_all,
                selected_categories=set(selected_cats),
                selected_groups=selected_groups,
                only_unscored=only_unscored,
                only_row_keys=only_row_keys,
                use_fallback_model=use_fallback,
                progress_bar=pbar,
            )
            with st.spinner("Google Sheets güncelleniyor..."):
                save_deals_df(scored_df)
                loaded_df, load_err = load_deals_df(force_refresh=True)
                st.session_state.df = loaded_df
                st.session_state.sheet_error = load_err
                st.session_state.dirty_like_ids = set()

            st.session_state.last_score_report = report if report["failed"] else None
            fallback_note = (
                f" ({len(report['fallback_groups'])} grup yedek modelle)"
                if report.get("fallback_groups")
                else ""
            )
            if report["failed"]:
                st.session_state.toast_msg = (
                    "⚠️",
                    f"{report['ai_scored']}/{report['ai_target']} AI + {report['auto']} otomatik puanlandı{fallback_note}; {len(report['failed'])} grup atlandı.",
                )
            else:
                st.session_state.toast_msg = (
                    "✨",
                    f"Tamamlandı: {report['ai_scored']} ürün AI, {report['auto']} ürün otomatik puanlandı{fallback_note}!",
                )
            st.rerun()

@st.dialog("Broşür Yönetimi & Ayarlar")
def manage_dialog():
    tab_flyers, tab_rules = st.tabs(["📂 Broşürler", "⚙️ Kurallar"])

    with tab_flyers:
        if st.button("🔄 Google Sheets'ten Yenile", use_container_width=True):
            loaded_df, load_err = load_deals_df(force_refresh=True)
            st.session_state.df = loaded_df
            st.session_state.sheet_error = load_err
            st.session_state.dirty_like_ids = set()
            st.session_state.toast_msg = ("🔄", "Veriler güncellendi.")
            st.rerun()

        if df.empty:
            st.info("Kayıtlı broşür yok.")
        else:
            summary_rows = []
            for (mkt, fdate), grp in df.groupby(["market", "folder_date"]):
                p_cnt = int(grp["priority_score"].notna().sum())
                l_cnt = int((grp["is_liked"] == True).sum())
                summary_rows.append(
                    {
                        "Market": mkt,
                        "Tarih": fdate,
                        "Ürün": len(grp),
                        "Puanlı": p_cnt,
                        "Beğeni": l_cnt,
                        "_dt": parse_dmy(fdate) or date.min,
                    }
                )
            summary_rows.sort(key=lambda r: (r["_dt"], r["Market"]), reverse=True)
            disp_df = pd.DataFrame(summary_rows).drop(columns=["_dt"])
            st.dataframe(disp_df, hide_index=True, use_container_width=True)

            flyer_keys = [f"{r['Market']} | {r['Tarih']}" for r in summary_rows]
            st.divider()
            st.caption("Yanlış veya eski broşür silme:")
            to_del = st.selectbox("Silinecek broşür", options=flyer_keys, label_visibility="collapsed")
            confirm_del = st.checkbox("Seçili broşürü kalıcı olarak silmek istiyorum")
            if st.button(
                "🗑️ Broşürü Sil",
                type="primary",
                disabled=not confirm_del or bool(st.session_state.sheet_error),
                use_container_width=True,
            ):
                d_mkt, d_date = [x.strip() for x in to_del.split("|", 1)]
                kept = st.session_state.df[
                    ~(
                        (st.session_state.df["market"] == d_mkt)
                        & (st.session_state.df["folder_date"] == d_date)
                    )
                ].copy()
                with st.spinner("Siliniyor..."):
                    save_deals_df(kept)
                    loaded_df, load_err = load_deals_df(force_refresh=True)
                    st.session_state.df = loaded_df
                    st.session_state.sheet_error = load_err
                    st.session_state.dirty_like_ids = set()
                    st.session_state.active_date = pick_initial_active_date(loaded_df)
                st.session_state.toast_msg = ("🗑️", f"{d_mkt} ({d_date}) silindi.")
                st.rerun()

    with tab_rules:
        st.markdown(
            f"""
            **Modeller**
            - PDF Okuma: `{PARSE_MODEL_NAME}`
            - Puanlama: `{SCORE_MODEL_NAME}` (yedek: `{SCORE_FALLBACK_MODEL_NAME}`)
            - Hata Tekrarı: `{MAX_RETRIES}` deneme, artan bekleme (`{RETRY_BASE_DELAY_SECONDS}s → {RETRY_MAX_DELAY_SECONDS}s` + jitter)
            - Grup Boyutu: en fazla `{SCORE_MAX_CHUNK_SIZE}` ürün (yoğunlukta otomatik ikiye bölme)

            **Otomatik Ön Filtre (5/10, AI'ye gitmez)**
            - Beğenilenler, **turşu** ve **yumurta**: *asla elenmez*
            - `Diğer`: `€{CLOTHING_MAX_PRICE_EUR:.0f}` altı kıyafetler hariç tümü
            - `Et ve Balık`: `> €{MEAT_MAX_EUR_PER_KG:.0f}/kg`
            - `Meyve ve Sebze`: `> €{PRODUCE_MAX_EUR_PER_KG:.0f}/kg`
            - Gazlı içecekler (`chocola/çikolata` hariç): `> €{FIZZY_MAX_EUR_PER_L:.2f}/L`
            - Süt & yoğurt (peynir/tereyağı hariç): `> €{MILK_YOGURT_MAX_EUR_PER_L:.2f}/L`
            """
        )

# ---------------------------------------------------------------------------
# TOP BAR
# ---------------------------------------------------------------------------
known_markets = (
    sorted(df["market"].dropna().unique().tolist()) if not df.empty else []
)
market_options = ([ALL_MARKETS_LABEL] + known_markets) if known_markets else ["Henüz yok"]
active_date = st.session_state.active_date
active_date_str = format_dmy(active_date)

top_left, top_right = st.columns([1.15, 1.25], vertical_alignment="center")
with top_left:
    st.markdown('<span id="top-bar-marker" class="layout-marker"></span>', unsafe_allow_html=True)
    selected_market = st.selectbox(
        "Market",
        options=market_options,
        label_visibility="collapsed",
        disabled=st.session_state.view_liked or not known_markets,
    )

with top_right:
    nav_scope_df = (
        df
        if (not df.empty and selected_market == ALL_MARKETS_LABEL)
        else (
            df[df["market"] == selected_market]
            if (not df.empty and selected_market in known_markets)
            else pd.DataFrame(columns=SHEET_COLUMNS + ["_parsed_date"])
        )
    )
    folder_dates = get_sorted_folder_dates(nav_scope_df)
    active_rows_preview, active_map = get_active_rows_for_selection(
        df, selected_market, active_date
    )
    dot_color = "#2ecc71" if active_map else "#e74c3c"

    prev_candidates = [d for d in folder_dates if d < active_date]
    next_candidates = [d for d in folder_dates if d > active_date]

    a1, a2, a3 = st.columns([1, 3.2, 1], vertical_alignment="center")
    with a1:
        st.markdown('<span id="date-row-marker" class="layout-marker"></span>', unsafe_allow_html=True)
        if st.button("◀", key="prev_folder", disabled=len(prev_candidates) == 0):
            st.session_state.active_date = prev_candidates[-1]
            st.session_state.show_all_rows = False
            st.rerun()
    with a2:
        st.markdown(
            f"<div class='date-pill'>{active_date_str}"
            f"<span class='status-dot' style='background:{dot_color};'></span></div>",
            unsafe_allow_html=True,
        )
    with a3:
        if st.button("▶", key="next_folder", disabled=len(next_candidates) == 0):
            st.session_state.active_date = next_candidates[0]
            st.session_state.show_all_rows = False
            st.rerun()

# ---------------------------------------------------------------------------
# RENDERING HELPERS
# ---------------------------------------------------------------------------
def toggle_like(row_idx: int):
    curr = bool(st.session_state.df.at[row_idx, "is_liked"])
    st.session_state.df.at[row_idx, "is_liked"] = not curr
    rid = int(row_idx)
    if rid in st.session_state.dirty_like_ids:
        st.session_state.dirty_like_ids.remove(rid)
    else:
        st.session_state.dirty_like_ids.add(rid)

def _score_badge_emoji(score) -> str:
    if pd.isna(score):
        return "⏳"
    s = float(score)
    if s >= 8:
        return "🟢"
    if s >= 7:
        return "🟡"
    if s >= 5:
        return "⚪"
    return "🔴"

def render_stats_strip(view_df: pd.DataFrame, market_count: int = 0):
    total_cnt = len(view_df)
    great_cnt = int((pd.to_numeric(view_df["priority_score"], errors="coerce") >= 8).sum())
    unscored_cnt = int(view_df["priority_score"].isna().sum())
    chips = [f"<span class='stat-chip'>📦 {total_cnt} ürün</span>"]
    if market_count > 1:
        chips.append(f"<span class='stat-chip'>🏪 {market_count} market</span>")
    if great_cnt > 0:
        chips.append(f"<span class='stat-chip good'>🔥 {great_cnt} harika (8+)</span>")
    if unscored_cnt > 0:
        chips.append(f"<span class='stat-chip warn'>⏳ {unscored_cnt} puanlanmamış</span>")
    st.markdown(f"<div class='stats-strip'>{''.join(chips)}</div>", unsafe_allow_html=True)

def render_deal_rows(view_df: pd.DataFrame, show_market_in_label: bool = False):
    if view_df.empty:
        st.info("Bu filtrede ürün bulunamadı.")
        return

    total_rows = len(view_df)
    limit = total_rows if st.session_state.show_all_rows else INITIAL_RENDER_LIMIT
    render_df = view_df.iloc[:limit]

    for idx, row in render_df.iterrows():
        c_card, c_heart = st.columns([7, 1], vertical_alignment="center")
        score = row["priority_score"]
        emoji = _score_badge_emoji(score)
        score_txt = f"{int(round(float(score)))}/10" if pd.notna(score) else "—"
        deal_p = float(row["deal_price"]) if pd.notna(row["deal_price"]) else 0.0
        price_txt = f"€{deal_p:.2f}" if deal_p > 0 else ""
        unit_size = str(row["unit_size"] or "").strip()
        raw_pkg = str(row["price_per_kg_or_l"] or "").strip()
        u_val, u_kind = resolve_unit_price(deal_p, unit_size, raw_pkg)
        pkg_display = format_unit_price(u_val, u_kind) if u_val else raw_pkg

        mkt_prefix = f"[{row['market']}] " if show_market_in_label else ""
        unit_suffix = f" • {unit_size}" if unit_size else ""

        with c_card:
            st.markdown('<span id="deal-row-marker" class="layout-marker"></span>', unsafe_allow_html=True)
            label = f"{emoji} **{score_txt}** | {mkt_prefix}{row['product_name_tr']} — **{price_txt}**{unit_suffix}"
            with st.expander(label, expanded=False):
                st.markdown(
                    f"<div class='deal-orig'>{row['original_name']}</div>"
                    f"<div class='deal-meta-row'>"
                    f"<span class='deal-tag'>🏪 {row['market']}</span>"
                    f"<span class='deal-tag'>📅 {row['folder_date']}</span>"
                    f"<span class='deal-tag'>{row['category']}</span>"
                    + (f"<span class='deal-tag unit'>⚖️ {pkg_display}</span>" if pkg_display else "")
                    + "</div>",
                    unsafe_allow_html=True,
                )
                reason = str(row["score_reason_tr"] or "").strip()
                if reason:
                    if pd.notna(score) and score >= 7:
                        st.success(reason)
                    elif pd.notna(score) and score <= 4:
                        st.warning(reason)
                    else:
                        st.info(reason)
                else:
                    st.caption("Henüz puanlanmadı — puanlamak için ✨ butonuna basın.")
                if row["is_liked"]:
                    st.caption("❤️ Beğenilen ürün: fiyat düşüşleri tüm haftalarda takip edilir.")

        with c_heart:
            heart_icon = "❤️" if row["is_liked"] else "🤍"
            st.button(
                heart_icon,
                key=f"like_{idx}",
                on_click=toggle_like,
                args=(idx,),
                help="Beğen / Kaldır",
            )

    if total_rows > limit:
        remaining = total_rows - limit
        if st.button(f"Tümünü Göster (+{remaining} ürün)", use_container_width=True):
            st.session_state.show_all_rows = True
            st.rerun()

# ---------------------------------------------------------------------------
# MAIN CONTENT
# ---------------------------------------------------------------------------
if st.session_state.view_liked:
    st.markdown("### ❤️ Beğenilen Ürünler")
    liked_df = df[df["is_liked"] == True].copy()
    if liked_df.empty:
        st.info("Henüz beğendiğiniz ürün yok. Ürünlerin yanındaki 🤍 butonuna basarak takip listesine ekleyebilirsiniz.")
    else:
        q_liked = st.text_input(
            "Beğenilenlerde ara",
            placeholder="🔍 Beğenilenlerde ara...",
            label_visibility="collapsed",
            key="search_liked",
        ).strip().lower()
        if q_liked:
            liked_df = liked_df[
                liked_df["product_name_tr"].str.lower().str.contains(q_liked, na=False, regex=False)
                | liked_df["original_name"].str.lower().str.contains(q_liked, na=False, regex=False)
                | liked_df["market"].str.lower().str.contains(q_liked, na=False, regex=False)
            ]
        liked_df = liked_df.sort_values(
            by=["priority_score", "_parsed_date", "deal_price"],
            ascending=[False, False, True],
            na_position="last",
        )
        render_stats_strip(liked_df, market_count=liked_df["market"].nunique())
        render_deal_rows(liked_df, show_market_in_label=True)
else:
    if not known_markets:
        st.info("Henüz broşür yüklenmedi. Sağ alttaki **📤** butonuyla ilk PDF broşürünü yükleyin.")
    elif not active_map:
        scope_txt = "hiçbir market" if selected_market == ALL_MARKETS_LABEL else f"**{selected_market}**"
        st.info(
            f"{scope_txt} için **{active_date_str}** tarihinde geçerli bir broşür bulunamadı. "
            "Tarih oklarını (**◀ / ▶**) kullanarak yüklü haftalara geçebilirsiniz."
        )
    else:
        active_df = active_rows_preview.copy()

        if selected_market == ALL_MARKETS_LABEL:
            mkt_summary = " • ".join(f"{m} ({d[:5]})" for m, d in sorted(active_map.items()))
            st.caption(f"📅 Aktif broşürler: {mkt_summary}")
        else:
            st.caption(f"📅 Gösterilen broşür: **{active_map[selected_market]}**")

        f_col1, f_col2 = st.columns([1.4, 1.0], vertical_alignment="center")
        with f_col1:
            search_q = st.text_input(
                "Ürün Ara",
                placeholder="🔍 Ara (kıyma, yumurta, turşu, çikolata...)",
                label_visibility="collapsed",
                key="main_search",
            ).strip().lower()
        with f_col2:
            score_filter = st.selectbox(
                "Puan",
                options=SCORE_FILTER_OPTIONS,
                label_visibility="collapsed",
                key="score_filter",
            )

        selected_cat = st.pills(
            "Kategori", CATEGORIES, default="Tümü", label_visibility="collapsed"
        )

        sig = f"{selected_market}|{active_date_str}|{selected_cat}|{score_filter}|{search_q}"
        if sig != st.session_state.filter_signature:
            st.session_state.filter_signature = sig
            st.session_state.show_all_rows = False

        if selected_cat and selected_cat != "Tümü":
            active_df = active_df[active_df["category"] == selected_cat]

        if score_filter == "8+ 🔥":
            active_df = active_df[active_df["priority_score"].fillna(-1) >= 8]
        elif score_filter == "7+ ⭐":
            active_df = active_df[active_df["priority_score"].fillna(-1) >= 7]
        elif score_filter == "6+":
            active_df = active_df[active_df["priority_score"].fillna(-1) >= 6]
        elif score_filter == "Puanlanmamış":
            active_df = active_df[active_df["priority_score"].isna()]

        if search_q:
            active_df = active_df[
                active_df["product_name_tr"].str.lower().str.contains(search_q, na=False, regex=False)
                | active_df["original_name"].str.lower().str.contains(search_q, na=False, regex=False)
                | active_df["market"].str.lower().str.contains(search_q, na=False, regex=False)
                | active_df["score_reason_tr"].str.lower().str.contains(search_q, na=False, regex=False)
            ]

        active_df = active_df.sort_values(
            by=["priority_score", "deal_price"],
            ascending=[False, True],
            na_position="last",
        )

        render_stats_strip(
            active_df,
            market_count=len(active_map) if selected_market == ALL_MARKETS_LABEL else 1,
        )
        render_deal_rows(
            active_df,
            show_market_in_label=(selected_market == ALL_MARKETS_LABEL),
        )

# ---------------------------------------------------------------------------
# FLOATING BOTTOM-RIGHT GLASS ACTION BAR
# ---------------------------------------------------------------------------
bar_btns = 5 if likes_dirty else 4
cols = st.columns([1] * bar_btns, vertical_alignment="center")
col_i = 0

if likes_dirty:
    with cols[col_i]:
        st.markdown('<span id="floating-bar-marker" class="layout-marker"></span>', unsafe_allow_html=True)
        if st.button(
            "💾",
            help=f"Beğenileri Kaydet ({len(st.session_state.dirty_like_ids)} değişiklik)",
            key="btn_save_likes",
            type="primary",
            disabled=bool(st.session_state.sheet_error),
        ):
            with st.spinner("Beğeniler kaydediliyor..."):
                save_deals_df(st.session_state.df)
                st.session_state.dirty_like_ids = set()
            st.session_state.toast_msg = ("💾", "Beğeniler kaydedildi!")
            st.rerun()
    col_i += 1

with cols[col_i]:
    if not likes_dirty:
        st.markdown('<span id="floating-bar-marker" class="layout-marker"></span>', unsafe_allow_html=True)
    if st.button(
        "📤",
        help="Broşür Yükle",
        key="btn_upload",
        disabled=bool(st.session_state.sheet_error),
    ):
        upload_dialog()
col_i += 1

with cols[col_i]:
    if st.button(
        "✨",
        help="Fiyatları Puanla",
        key="btn_score",
        disabled=df.empty or bool(st.session_state.sheet_error),
    ):
        score_confirm_dialog()
col_i += 1

with cols[col_i]:
    if st.button("⚙️", help="Broşür Yönetimi & Kurallar", key="btn_manage"):
        manage_dialog()
col_i += 1

with cols[col_i]:
    like_btn_icon = "↩️" if st.session_state.view_liked else "❤️"
    like_btn_help = (
        "Ana Ekrana Dön" if st.session_state.view_liked else "Beğenilen Ürünler"
    )
    if st.button(like_btn_icon, help=like_btn_help, key="btn_liked"):
        st.session_state.view_liked = not st.session_state.view_liked
        st.session_state.show_all_rows = False
        st.rerun()
