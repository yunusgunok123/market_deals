import json
import re
import time
from datetime import date, datetime, timedelta
from typing import List, Optional

import fitz  # PyMuPDF
import pandas as pd
import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from streamlit_gsheets import GSheetsConnection

# ---------------------------------------------------------------------------
# PAGE CONFIG & HARDCODED CONSTANTS
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Market İndirimleri",
    page_icon="🛒",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Parsing (hızlı/ucuz) vs Scoring (çapraz market karşılaştırması için daha akıllı)
PARSE_MODEL_NAME = "gemini-3.1-flash-lite"
SCORE_MODEL_NAME = "gemini-3.8-flash"

IMAGE_TARGET_WIDTH = 1300
JPEG_QUALITY = 75
BATCH_SIZE = 3
SCORE_BATCH_SIZE = 60  # JSON kesilme (truncation) hatasını önlemek için parça boyutu
MAX_RETRIES = 5
RETRY_DELAY_SECONDS = 5  # her hata sonrası sabit 5 saniye bekleme

CATEGORIES = [
    "Tümü",
    "Et ve Balık",
    "Meyve ve Sebze",
    "Süt Ürünleri ve Peynir",
    "Atıştırmalık ve İçecek",
    "Diğer Gıda",
    "Diğer",
]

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

SCORING_PREFERENCES = """
- FOCUS ALMOST EXCLUSIVELY ON FOOD & GROCERIES (especially meat, chicken, fish, fruits, vegetables, eggs, pickles/turşu, dairy/cheese, snacks/chocolate, cheap cola/drinks).
- CLOTHING / APPAREL under €15 (kıyafet, tişört, pantolon, kazak, mont, çorap, iç çamaşırı, ayakkabı, vb.): These are allowed through the pre-filter if price < €15. Evaluate if it is a genuinely good bargain for clothing.
- IMPORTANT FAVORITES:
  * Pickles / turşu (augurken, zure bommen, pickles, turşu, cornichons, etc.): My partner loves pickles! Score good pickle deals high (7-10).
  * Eggs / yumurta (eieren, Eier, yumurta): Very important staple! Score good egg deals high (7-10).
- FOCUS ON HIGH-DEMAND "GRAB-IT-FAST" DEALS (millettin kapacağı, gerçekten ucuza düşen temel ürünler).
- STRICT CROSS-MARKET & CROSS-WEEK COMPARISON (MOST IMPORTANT RULE):
  * Before scoring ANY item, actively scan the reference context / list for the same or very similar product in other markets (e.g. Aldi vs Lidl vs AH, NL vs DE) and in other weeks.
  * Example: If Aldi has half-and-half minced meat (yarı yarıya kıyma) for €6/kg and Lidl has it for €8/kg, Aldi MUST get a high score (8-10, "Aldi'de çok daha ucuz") and Lidl MUST be penalized with a LOW score (2-4, "Aldi'de €6, pahalı kalıyor")!
  * ALWAYS name the cheaper competitor and its price in `score_reason_tr` when a cheaper alternative exists.
- Reference price targets:
  * General meat: below €10/kg (above €14/kg is already pre-filtered out).
  * Pork (domuz eti): lower than €8/kg; optimal is around €6/kg (hard to find, give high score if near €6/kg).
  * Fruits & vegetables: ideally lower than €1.00/kg; acceptable up to €1.20/kg (above €2/kg is already pre-filtered out).
  * Special fruits/vegetables (tomatoes, kiwi, kaki, etc.): can be higher than €1.20/kg (up to €2.00/kg).
  * Potatoes (patates): must be very cheap, €0.30/kg at most.
  * Fizzy drinks / cola: target €0.50/L or below (brand doesn't matter for cola).
  * Milk / yogurt: target €1.00/L or below.
- Judge whether the price is a REAL deal or just the normal regular price using NL/DE supermarket price knowledge and comparisons.
- We also care about cheap chocolate bars.
- For liked items (provided separately), focus on the TYPE of product regardless of brand: give them a high score (8-10) ONLY when their price drops noticeably compared to other weeks or markets.
- Keep `score_reason_tr` concise (max 8-10 words in Turkish).
"""

# ---------------------------------------------------------------------------
# MOBILE-FIRST CUSTOM CSS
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

    div[data-testid="stElementContainer"]:has(> div > div > span.layout-marker),
    div.element-container:has(span.layout-marker) {
        display: none !important;
        margin: 0 !important;
        padding: 0 !important;
        height: 0 !important;
        min-height: 0 !important;
    }

    .block-container {
        padding-top: 0.75rem !important;
        padding-bottom: 130px !important;
        padding-left: 0.75rem !important;
        padding-right: 0.75rem !important;
        max-width: 100% !important;
        box-sizing: border-box !important;
    }

    div[data-testid="stHorizontalBlock"]:has(div[data-testid="stSelectbox"]) {
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        justify-content: space-between !important;
        gap: 8px !important;
        width: 100% !important;
        max-width: 100% !important;
        margin: 0 0 0.5rem 0 !important;
        padding: 0 !important;
        box-sizing: border-box !important;
    }
    div[data-testid="stHorizontalBlock"]:has(div[data-testid="stSelectbox"]) > div:first-child {
        flex: 1 1 0% !important;
        min-width: 0 !important;
        max-width: 240px !important;
        padding: 0 !important;
        margin: 0 !important;
        display: flex !important;
        align-items: center !important;
        justify-content: flex-start !important;
        overflow: hidden !important;
    }
    div[data-testid="stHorizontalBlock"]:has(div[data-testid="stSelectbox"]) div[data-testid="stSelectbox"],
    div[data-testid="stHorizontalBlock"]:has(div[data-testid="stSelectbox"]) div[data-testid="stSelectbox"] > div,
    div[data-testid="stHorizontalBlock"]:has(div[data-testid="stSelectbox"]) div[data-baseweb="select"] {
        width: 100% !important;
        max-width: 100% !important;
        min-width: 0 !important;
        margin: 0 !important;
        padding: 0 !important;
        box-sizing: border-box !important;
    }
    div[data-testid="stHorizontalBlock"]:has(div[data-testid="stSelectbox"]) > div:last-child {
        flex: 0 0 auto !important;
        min-width: 0 !important;
        width: auto !important;
        padding: 0 !important;
        margin: 0 !important;
        display: flex !important;
        align-items: center !important;
        justify-content: flex-end !important;
    }

    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(div[data-testid="stSelectbox"])) {
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        justify-content: flex-end !important;
        gap: 4px !important;
        width: auto !important;
        margin: 0 !important;
        padding: 0 !important;
        height: 38px !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(div[data-testid="stSelectbox"])) > div {
        width: auto !important;
        min-width: 0 !important;
        flex: 0 0 auto !important;
        padding: 0 !important;
        margin: 0 !important;
        height: 38px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(div[data-testid="stSelectbox"])) div[data-testid="stVerticalBlock"],
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(div[data-testid="stSelectbox"])) div[data-testid="stElementContainer"],
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(div[data-testid="stSelectbox"])) div[data-testid="stMarkdown"],
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(div[data-testid="stSelectbox"])) div[data-testid="stMarkdownContainer"],
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(div[data-testid="stSelectbox"])) div[data-testid="stButton"] {
        gap: 0 !important;
        margin: 0 !important;
        padding: 0 !important;
        height: 38px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(div[data-testid="stSelectbox"])) button {
        width: 32px !important;
        height: 38px !important;
        min-height: 38px !important;
        padding: 0 !important;
        margin: 0 !important;
        font-size: 0.85rem !important;
        line-height: 1 !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }

    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) {
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        gap: 8px !important;
        width: 100% !important;
        margin-bottom: 0.25rem !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) > div:first-child {
        flex: 1 1 auto !important;
        min-width: 0 !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) > div:last-child {
        flex: 0 0 46px !important;
        min-width: 46px !important;
        width: 46px !important;
        overflow: visible !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) > div:last-child div[data-testid="stButton"] {
        margin: 0 !important;
        width: 44px !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) > div:last-child button {
        padding: 0 !important;
        margin: 0 !important;
        height: 40px !important;
        min-height: 40px !important;
        width: 44px !important;
        line-height: 1 !important;
        font-size: 1.15rem !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }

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
        height: 58px !important;
        background: rgba(25, 25, 30, 0.94) !important;
        backdrop-filter: blur(8px);
        padding: 0 8px !important;
        margin: 0 !important;
        border-radius: 999px !important;
        box-shadow: 0 4px 16px rgba(0, 0, 0, 0.45) !important;
        gap: 6px !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) > div {
        width: 44px !important;
        min-width: 44px !important;
        height: 44px !important;
        flex: 0 0 44px !important;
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
        width: 44px !important;
        height: 44px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }
    div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) button {
        border-radius: 999px !important;
        padding: 0 !important;
        margin: 0 !important;
        width: 44px !important;
        height: 44px !important;
        min-height: 44px !important;
        line-height: 1 !important;
        font-size: 1.2rem !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }

    .status-dot {
        display: inline-block;
        width: 9px;
        height: 9px;
        border-radius: 50%;
        margin-left: 4px;
        flex-shrink: 0;
    }
    .date-text {
        font-weight: 600;
        font-size: 0.80rem;
        white-space: nowrap;
        height: 38px;
        line-height: 1;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 0 3px;
        margin: 0;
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
        description="Start date of the folder week in DD-MM-YYYY format (use current year if omitted)"
    )

class ExtractedDeal(BaseModel):
    product_name_tr: str = Field(description="Short Turkish product name")
    original_name: str = Field(
        description="Original Dutch or German product name from the flyer"
    )
    category: str = Field(
        description="Must be one of: Et ve Balık, Meyve ve Sebze, Süt Ürünleri ve Peynir, Atıştırmalık ve İçecek, Diğer Gıda, Diğer"
    )
    deal_price: float = Field(description="Final deal price in Euros (must be > 0)")
    unit_size: str = Field(
        description="Weight, volume or count, e.g. '500g', '1L', '10lu'"
    )
    price_per_kg_or_l: str = Field(
        description="Calculated or printed price per kg or L, e.g. '€8.99/kg' or empty if N/A"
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
# HELPERS: GOOGLE SHEETS, DATES & RETRY
# ---------------------------------------------------------------------------
@st.cache_resource
def get_gsheets_conn():
    return st.connection("gsheets", type=GSheetsConnection)

@st.cache_resource
def get_gemini_client():
    return genai.Client(api_key=st.secrets["GEMINI_API_KEY"])

def call_gemini_with_retry(
    client,
    model: str,
    contents,
    config,
    progress_bar=None,
    progress_value: float = 0.0,
    label: str = "",
):
    """Retries transient Gemini errors (503, 429, 500, 504) with fixed 5s wait."""
    last_err = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            return client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        except Exception as e:
            last_err = e
            err_msg = str(e).upper()
            is_retryable = any(
                code in err_msg
                for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500", "504", "INTERNAL", "DEADLINE_EXCEEDED")
            )
            if not is_retryable or attempt >= MAX_RETRIES:
                raise

            if progress_bar is not None:
                progress_bar.progress(
                    progress_value,
                    text=f"{label} Yoğunluk (503), {RETRY_DELAY_SECONDS}s sonra tekrar deneniyor ({attempt + 1}/{MAX_RETRIES})...",
                )
            time.sleep(RETRY_DELAY_SECONDS)
    raise last_err

def parse_dmy(date_str: str) -> Optional[date]:
    s = str(date_str).strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            continue
    return None

def format_dmy(dt: date) -> str:
    return dt.strftime("%d-%m-%Y")

@st.cache_data(ttl=300, show_spinner=False)
def _read_sheet_cached() -> pd.DataFrame:
    conn = get_gsheets_conn()
    try:
        df = conn.read(worksheet="deals", ttl=0)
    except Exception:
        return pd.DataFrame(columns=SHEET_COLUMNS)
    if df is None or df.empty:
        return pd.DataFrame(columns=SHEET_COLUMNS)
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
        df[text_col] = df[text_col].fillna("").astype(str).str.strip()
    df["is_liked"] = df["is_liked"].astype(str).str.lower().isin(["true", "1", "yes"])
    df = df[df["deal_price"].notna() & (df["deal_price"] > 0)].reset_index(drop=True)
    df["_parsed_date"] = df["folder_date"].apply(parse_dmy)
    return df

def load_deals_df(force_refresh: bool = False) -> pd.DataFrame:
    if force_refresh:
        _read_sheet_cached.clear()
    return _read_sheet_cached().copy()

def save_deals_df(df: pd.DataFrame):
    conn = get_gsheets_conn()
    out = df[SHEET_COLUMNS].copy()
    out = out[pd.to_numeric(out["deal_price"], errors="coerce").fillna(0) > 0]
    conn.update(worksheet="deals", data=out)
    _read_sheet_cached.clear()

def get_sorted_folder_dates(market_df: pd.DataFrame) -> List[date]:
    if market_df.empty:
        return []
    dates = market_df["_parsed_date"].dropna().unique().tolist()
    return sorted(dates)

def find_active_folder_date(market_df: pd.DataFrame, target_date: date) -> Optional[str]:
    if market_df.empty:
        return None
    sub = market_df[market_df["_parsed_date"].notna()]
    candidates = []
    for parsed, raw_str in zip(sub["_parsed_date"], sub["folder_date"]):
        diff_days = (target_date - parsed).days
        if 0 <= diff_days < 7:
            candidates.append((parsed, raw_str))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]

def pdf_page_to_jpeg(page: fitz.Page, target_width: int = IMAGE_TARGET_WIDTH) -> bytes:
    scale = target_width / page.rect.width
    mat = fitz.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB, alpha=False)
    return pix.tobytes("jpeg", jpg_quality=JPEG_QUALITY)

# ---------------------------------------------------------------------------
# FAST PYTHON PRE-FILTERING (SKIPS AI FOR OBVIOUSLY IRRELEVANT/EXPENSIVE ITEMS)
# ---------------------------------------------------------------------------
def extract_unit_price(pkg_str: str) -> Optional[float]:
    """Extract numeric €/kg or €/L value from strings like '€8.99/kg', '1,29 / l'."""
    if not pkg_str:
        return None
    s = str(pkg_str).lower().replace(",", ".")
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None

def pre_filter_item(row: pd.Series) -> Optional[tuple]:
    """
    Returns (5.0, "otomatik") if the item should be skipped immediately without
    calling Gemini. Returns None if the item passes and should be scored by Gemini.
    """
    # Always let liked items go to AI for proper price-drop comparison
    if bool(row.get("is_liked", False)):
        return None

    cat = str(row.get("category", "")).strip()
    name_tr = str(row.get("product_name_tr", "")).lower()
    orig = str(row.get("original_name", "")).lower()
    full_name = f"{name_tr} {orig}"
    unit_price = extract_unit_price(row.get("price_per_kg_or_l", ""))
    deal_price = float(row.get("deal_price", 0) or 0)

    # 1. Non-food items ('Diğer'): keep clothing under €15, filter everything else
    if cat == "Diğer":
        clothing_kw = [
            "kıyafet", "tişört", "t-shirt", "shirt", "gömlek", "hemd", "overhemd",
            "pantolon", "broek", "hose", "jeans", "kot", "şort", "short",
            "kazak", "trui", "pullover", "sweater", "sweat", "hoodie", "hırka", "vest",
            "ceket", "mont", "kaban", "jas", "jacke", "mantel",
            "elbise", "jurk", "kleid", "etek", "rok", "rock",
            "çorap", "sok", "socken", "iç çamaşırı", "boxer", "slip", "sütyen", "bh",
            "pijama", "pyjama", "atlet", "tayt", "legging", "termal", "thermo",
            "ayakkabı", "schoen", "schuh", "terlik", "pantoffel", "bere", "muts", "mütze",
            "eldiven", "handschoen", "handschuh", "atkı", "sjaal", "schal", "kemer", "riem", "gürtel",
        ]
        is_clothing = any(k in full_name for k in clothing_kw)
        if is_clothing and 0 < deal_price < 15.0:
            return None  # Let AI score clothing under €15
        return (5.0, "otomatik")

    # 2. Meat & Fish > €14/kg
    if cat == "Et ve Balık" and unit_price is not None and unit_price > 14.0:
        return (5.0, "otomatik")

    # 3. Fruits & Vegetables > €2/kg
    if cat == "Meyve ve Sebze" and unit_price is not None and unit_price > 2.0:
        return (5.0, "otomatik")

    # 4. Fizzy drinks / sodas > €0.50/L
    fizzy_kw = ["kola", "cola", "fanta", "sprite", "soda", "gazoz", "gazlı", "limonata", "pepsi", "7up", "mirinda", "schweppes", "enerji", "energy", "icetea", "ice tea", "lipton", "fuze"]
    if cat == "Atıştırmalık ve İçecek" and any(k in full_name for k in fizzy_kw):
        if unit_price is not None and unit_price > 0.50:
            return (5.0, "otomatik")

    # 5. Milk & Yogurt > €1.00/L (avoid accidentally filtering cheese/butter)
    milk_yog_kw = ["süt", "melk", "milch", "yoğurt", "yogurt", "yoghurt", "joghurt", "kefir", "ayran", "buttermilk", "karnemelk"]
    if cat == "Süt Ürünleri ve Peynir" and any(k in full_name for k in milk_yog_kw):
        if unit_price is not None and unit_price > 1.00:
            return (5.0, "otomatik")

    return None

# ---------------------------------------------------------------------------
# GEMINI PROCESSING (STAGE 1: PARSE, STAGE 2: SCORE)
# ---------------------------------------------------------------------------
def detect_folder_meta(pdf_bytes: bytes, known_markets: List[str]) -> FolderMeta:
    client = get_gemini_client()
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    first_page_jpg = pdf_page_to_jpeg(doc[0])
    doc.close()

    today = date.today()
    prompt = f"""
    Look at page 1 of this supermarket flyer. Today's date is {format_dmy(today)} (year {today.year}).
    1. Identify the supermarket brand and detect the country (NL or DE) from the language (Dutch = NL, German = DE).
    2. Normalize the market name against this list of already-known markets if it matches: {known_markets}
       (e.g., if you see LIDL in Dutch, return 'Lidl NL', NOT 'LIDL').
    3. Find the start date of the weekly folder and return it as DD-MM-YYYY.
       If the flyer does not explicitly print the year, use {today.year} (or {today.year + 1} if it is late December and the folder is for January). NEVER guess an old year like 2020.
    """
    resp = call_gemini_with_retry(
        client=client,
        model=PARSE_MODEL_NAME,
        contents=[
            types.Part.from_bytes(data=first_page_jpg, mime_type="image/jpeg"),
            prompt,
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=FolderMeta,
            temperature=0.0,
        ),
    )
    meta = FolderMeta.model_validate_json(resp.text)

    parsed = parse_dmy(meta.folder_date)
    if parsed is not None and parsed.year < today.year - 1:
        try:
            fixed = parsed.replace(year=today.year)
        except ValueError:
            fixed = date(today.year, 2, 28)
        meta.folder_date = format_dmy(fixed)
    elif parsed is not None:
        meta.folder_date = format_dmy(parsed)

    return meta

def extract_deals_from_pdf(pdf_bytes: bytes, progress_bar) -> List[dict]:
    client = get_gemini_client()
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(doc)
    all_deals: List[dict] = []

    extract_prompt = """
    Extract ALL paid product deals/offers visible on these supermarket flyer pages.
    Rules:
    - SKIP any loyalty-point rewards, "Lidl punten", "gratis met punten", "sparen", or free (€0.00) items completely.
    - Only extract products with an actual Euro price greater than 0.
    - Translate product_name_tr concisely into Turkish. Keep original_name in Dutch/German.
    - Category must be one of:
      * 'Et ve Balık' (meat, chicken, fish)
      * 'Meyve ve Sebze' (fruits, vegetables)
      * 'Süt Ürünleri ve Peynir' (milk, cheese, yogurt, butter)
      * 'Atıştırmalık ve İçecek' (chocolate, snacks, cola, drinks)
      * 'Diğer Gıda' (bread, pasta, oil, sauces, frozen food, eggs, pickles, etc.)
      * 'Diğer' (clothes, tools, cleaning, plants, flowers, non-food)
    - deal_price is the final discounted price in Euros as a float (> 0).
    - Calculate price_per_kg_or_l if weight/volume is shown and it's not already printed (e.g. '€8.99/kg').
    - Skip non-product banner ads or page numbers.
    """

    for start_idx in range(0, total_pages, BATCH_SIZE):
        end_idx = min(start_idx + BATCH_SIZE, total_pages)
        parts = []
        for p in range(start_idx, end_idx):
            jpg_bytes = pdf_page_to_jpeg(doc[p])
            parts.append(types.Part.from_bytes(data=jpg_bytes, mime_type="image/jpeg"))
        parts.append(extract_prompt)

        resp = call_gemini_with_retry(
            client=client,
            model=PARSE_MODEL_NAME,
            contents=parts,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=DealBatch,
                temperature=0.1,
            ),
            progress_bar=progress_bar,
            progress_value=start_idx / total_pages,
            label=f"Sayfa {start_idx + 1}-{end_idx}:",
        )
        batch = DealBatch.model_validate_json(resp.text)
        for d in batch.deals:
            if d.deal_price is not None and d.deal_price > 0:
                all_deals.append(d.model_dump())
        progress_bar.progress(
            end_idx / total_pages, text=f"Sayfa {end_idx}/{total_pages} işleniyor..."
        )

    doc.close()
    return all_deals

def run_scoring(df: pd.DataFrame, active_dt: date, progress_bar=None) -> pd.DataFrame:
    client = get_gemini_client()
    start_win = active_dt - timedelta(days=14)
    end_win = active_dt + timedelta(days=13)

    mask = df["_parsed_date"].apply(lambda d: d is not None and start_win <= d <= end_win)
    window_df = df[mask].copy()
    if window_df.empty:
        return df

    updated_df = df.copy()
    updated_df["score_reason_tr"] = updated_df["score_reason_tr"].fillna("").astype(str)
    updated_df["priority_score"] = pd.to_numeric(updated_df["priority_score"], errors="coerce")

    # 1. Fast Python Pre-filtering
    ai_payload = []
    skipped_count = 0
    for idx, row in window_df.iterrows():
        skip_result = pre_filter_item(row)
        if skip_result is not None:
            sc_val, sc_reason = skip_result
            updated_df.at[idx, "priority_score"] = sc_val
            updated_df.at[idx, "score_reason_tr"] = sc_reason
            skipped_count += 1
        else:
            ai_payload.append(
                {
                    "row_index": int(idx),
                    "market": row["market"],
                    "folder_date": row["folder_date"],
                    "product_name_tr": row["product_name_tr"],
                    "category": row["category"],
                    "deal_price": row["deal_price"],
                    "unit_size": row["unit_size"],
                    "price_per_kg_or_l": row["price_per_kg_or_l"],
                }
            )

    if not ai_payload:
        if progress_bar is not None:
            progress_bar.progress(1.0, text=f"Tüm ürünler ({skipped_count}) kural filtresiyle puanlandı.")
        return updated_df

    liked_types = sorted(
        set(
            df.loc[df["is_liked"] == True, "product_name_tr"]
            .dropna()
            .astype(str)
            .tolist()
        )
    )

    # Compact reference context of all surviving items so cross-market comparison works across batches
    ref_context = [
        f"[{x['market']} {x['folder_date']}] {x['product_name_tr']} ({x['unit_size']}): €{x['deal_price']} {x['price_per_kg_or_l']}".strip()
        for x in ai_payload
    ]

    # 2. Score in batches with automatic retry on transient errors (503/429/etc.)
    total = len(ai_payload)
    for start_idx in range(0, total, SCORE_BATCH_SIZE):
        end_idx = min(start_idx + SCORE_BATCH_SIZE, total)
        batch_items = ai_payload[start_idx:end_idx]

        prompt = f"""
        You are a sharp grocery deal analyst for a household shopping in the NL/DE border area (Lidl/Aldi/AH).
        Score ONLY the items in `ITEMS_TO_SCORE` below from 1 to 10 (10 = amazing grab-it-fast deal, 1 = skip/bad value).

        User Preferences:
        {SCORING_PREFERENCES}

        User's Liked Product Types (ignore brand, watch for price drops on similar types):
        {liked_types}

        ALL_ITEMS_REFERENCE (use this to compare prices across ALL markets and weeks):
        {json.dumps(ref_context, ensure_ascii=False)}

        ITEMS_TO_SCORE:
        {json.dumps(batch_items, ensure_ascii=False)}

        Remember:
        - Actively compare each item against ALL_ITEMS_REFERENCE (e.g., if Aldi has minced meat at €6/kg and Lidl at €8/kg, Lidl MUST get a low score and mention Aldi).
        - Return a score and a concise Turkish reason (max 8-10 words) for every row_index in ITEMS_TO_SCORE.
        """
        try:
            resp = call_gemini_with_retry(
                client=client,
                model=SCORE_MODEL_NAME,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ScoreBatch,
                    temperature=0.1,
                ),
                progress_bar=progress_bar,
                progress_value=start_idx / total,
                label=f"Parça {start_idx + 1}-{end_idx}:",
            )
            result = ScoreBatch.model_validate_json(resp.text)
            for sc in result.scores:
                if sc.row_index in updated_df.index:
                    updated_df.at[sc.row_index, "priority_score"] = float(sc.priority_score)
                    updated_df.at[sc.row_index, "score_reason_tr"] = str(sc.score_reason_tr)
        except Exception as e:
            st.warning(
                f"Parça {start_idx + 1}-{end_idx} {MAX_RETRIES} denemeye rağmen puanlanamadı, devam ediliyor: {e}"
            )

        if progress_bar is not None:
            progress_bar.progress(
                end_idx / total,
                text=f"Puanlanıyor: {end_idx}/{total} ürün ({skipped_count} ürün kuraldan elendi)...",
            )

    return updated_df

# ---------------------------------------------------------------------------
# SESSION STATE
# ---------------------------------------------------------------------------
if "active_date" not in st.session_state:
    st.session_state.active_date = date.today()
if "view_liked" not in st.session_state:
    st.session_state.view_liked = False
if "likes_dirty" not in st.session_state:
    st.session_state.likes_dirty = False
if "df" not in st.session_state:
    st.session_state.df = load_deals_df()

df = st.session_state.df

# ---------------------------------------------------------------------------
# DIALOGS
# ---------------------------------------------------------------------------
@st.dialog("Broşür Yükle (PDF)")
def upload_dialog():
    uploaded_file = st.file_uploader("Haftalık PDF broşürünü seçin", type=["pdf"])
    if uploaded_file is not None and st.button(
        "İşle ve Kaydet", type="primary", use_container_width=True
    ):
        pdf_bytes = uploaded_file.read()
        known_markets = (
            sorted(df["market"].dropna().unique().tolist()) if not df.empty else []
        )

        with st.spinner("Market ve hafta kontrol ediliyor..."):
            meta = detect_folder_meta(pdf_bytes, known_markets)

        if not df.empty:
            dup = df[
                (df["market"].str.lower() == meta.market.lower())
                & (df["folder_date"] == meta.folder_date)
            ]
            if not dup.empty:
                st.warning(
                    f"**{meta.market}** için **{meta.folder_date}** haftasının broşürü zaten yüklü!"
                )
                return

        st.info(f"Tespit edilen: **{meta.market}** | Hafta: **{meta.folder_date}**")
        pbar = st.progress(0, text="Ürünler okunuyor...")
        new_deals = extract_deals_from_pdf(pdf_bytes, pbar)

        if not new_deals:
            st.error("Broşürden ürün çıkarılamadı.")
            return

        new_rows = []
        for d in new_deals:
            new_rows.append(
                {
                    "market": meta.market,
                    "folder_date": meta.folder_date,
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
            )

        new_df = pd.DataFrame(new_rows)
        new_df = new_df[new_df["deal_price"] > 0]
        new_df = new_df.drop_duplicates(
            subset=["market", "folder_date", "original_name"], keep="first"
        )

        combined = pd.concat([df[SHEET_COLUMNS], new_df], ignore_index=True)
        save_deals_df(combined)
        st.session_state.df = load_deals_df(force_refresh=True)
        st.session_state.likes_dirty = False

        parsed_dt = parse_dmy(meta.folder_date)
        if parsed_dt:
            st.session_state.active_date = parsed_dt
        st.success(f"{len(new_df)} ürün kaydedildi! Puanlamak için ✨ butonuna basın.")
        st.rerun()

@st.dialog("Puanlamayı Başlat")
def score_confirm_dialog():
    st.write(
        f"Önce gıda dışı (€15 altı kıyafetler hariç) ve fiyat sınırını aşan ürünler hızlıca 5 puanla elenecek, kalanlar **{SCORE_MODEL_NAME}** ile karşılaştırılıp puanlanacak."
    )
    st.write("Devam etmek istiyor musunuz?")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("İptal", use_container_width=True):
            st.rerun()
    with c2:
        if st.button("Evet, Puanla", type="primary", use_container_width=True):
            pbar = st.progress(0, text="Kural filtresi uygulanıyor...")
            scored_df = run_scoring(
                st.session_state.df, st.session_state.active_date, progress_bar=pbar
            )
            with st.spinner("Google Sheets güncelleniyor..."):
                save_deals_df(scored_df)
                st.session_state.df = load_deals_df(force_refresh=True)
                st.session_state.likes_dirty = False
            st.rerun()

# ---------------------------------------------------------------------------
# TOP BAR
# ---------------------------------------------------------------------------
known_markets = (
    sorted(df["market"].dropna().unique().tolist()) if not df.empty else []
)
active_date = st.session_state.active_date
active_date_str = format_dmy(active_date)

top_left, top_right = st.columns([1.0, 1.3], vertical_alignment="center")
with top_left:
    selected_market = st.selectbox(
        "Market",
        options=known_markets if known_markets else ["Henüz yok"],
        label_visibility="collapsed",
        disabled=st.session_state.view_liked or not known_markets,
    )

with top_right:
    mkt_df = (
        df[df["market"] == selected_market]
        if (not df.empty and selected_market in known_markets)
        else pd.DataFrame(columns=SHEET_COLUMNS + ["_parsed_date"])
    )
    folder_dates = get_sorted_folder_dates(mkt_df)
    matched_folder_str = find_active_folder_date(mkt_df, active_date)
    dot_color = "#2ecc71" if matched_folder_str is not None else "#e74c3c"

    prev_candidates = [d for d in folder_dates if d < active_date]
    next_candidates = [d for d in folder_dates if d > active_date]

    a1, a2, a3 = st.columns([1, 3, 1], vertical_alignment="center")
    with a1:
        st.markdown('<span id="date-row-marker" class="layout-marker"></span>', unsafe_allow_html=True)
        if st.button("◀", key="prev_folder", disabled=len(prev_candidates) == 0):
            st.session_state.active_date = prev_candidates[-1]
            st.rerun()
    with a2:
        st.markdown(
            f"<div class='date-text'>{active_date_str}"
            f"<span class='status-dot' style='background:{dot_color};'></span></div>",
            unsafe_allow_html=True,
        )
    with a3:
        if st.button("▶", key="next_folder", disabled=len(next_candidates) == 0):
            st.session_state.active_date = next_candidates[0]
            st.rerun()

# ---------------------------------------------------------------------------
# MAIN CONTENT
# ---------------------------------------------------------------------------
def toggle_like(row_idx: int):
    curr = bool(st.session_state.df.at[row_idx, "is_liked"])
    st.session_state.df.at[row_idx, "is_liked"] = not curr
    st.session_state.likes_dirty = True

def render_deal_rows(view_df: pd.DataFrame):
    if view_df.empty:
        st.info("Bu seçimde ürün bulunamadı.")
        return

    for idx, row in view_df.iterrows():
        c_card, c_heart = st.columns([6, 1], vertical_alignment="center")
        score = row["priority_score"]
        score_txt = f"{int(score)}/10" if pd.notna(score) else "—"
        price_txt = (
            f"€{float(row['deal_price']):.2f}" if pd.notna(row["deal_price"]) else ""
        )
        unit_txt = f" • {row['unit_size']}" if row["unit_size"] else ""
        pkg_txt = f" ({row['price_per_kg_or_l']})" if row["price_per_kg_or_l"] else ""

        with c_card:
            st.markdown('<span id="deal-row-marker" class="layout-marker"></span>', unsafe_allow_html=True)
            label = f"**{score_txt}** | {row['product_name_tr']} — **{price_txt}**{unit_txt}"
            with st.expander(label, expanded=False):
                st.caption(
                    f"{row['original_name']} — {row['market']} ({row['folder_date']})"
                )
                if pkg_txt:
                    st.write(f"Birim Fiyat:{pkg_txt}")
                if row["score_reason_tr"]:
                    if pd.notna(score) and score >= 7:
                        st.success(row["score_reason_tr"])
                    elif pd.notna(score) and score <= 4:
                        st.warning(row["score_reason_tr"])
                    else:
                        st.info(row["score_reason_tr"])
                else:
                    st.caption("Henüz puanlanmadı.")
        with c_heart:
            heart_icon = "❤️" if row["is_liked"] else "🤍"
            st.button(
                heart_icon,
                key=f"like_{idx}",
                on_click=toggle_like,
                args=(idx,),
            )

if st.session_state.view_liked:
    st.subheader("❤️ Beğenilen Ürünler")
    liked_df = df[df["is_liked"] == True].copy()
    render_deal_rows(liked_df)
else:
    if not known_markets:
        st.info(
            "Henüz broşür yüklenmedi. Sağ alttaki **📤** butonuyla ilk PDF'yi yükleyin."
        )
    else:
        market_df = df[df["market"] == selected_market].copy()
        if market_df.empty:
            st.info(f"{selected_market} için veri yok.")
        elif matched_folder_str is None:
            st.info(
                f"**{selected_market}** için **{active_date_str}** tarihinde geçerli (son 7 gün içinde ve bu tarihten önce/eşit) bir broşür bulunamadı."
            )
        else:
            active_df = market_df[market_df["folder_date"] == matched_folder_str].copy()
            st.caption(f"📅 Gösterilen broşür: **{matched_folder_str}**")

            selected_cat = st.pills(
                "Kategori", CATEGORIES, default="Tümü", label_visibility="collapsed"
            )
            if selected_cat and selected_cat != "Tümü":
                active_df = active_df[active_df["category"] == selected_cat]

            active_df = active_df.sort_values(
                by=["priority_score", "deal_price"],
                ascending=[False, True],
                na_position="last",
            )
            render_deal_rows(active_df)

# ---------------------------------------------------------------------------
# FLOATING BOTTOM-RIGHT ACTION BAR
# ---------------------------------------------------------------------------
cols = (
    st.columns([1, 1, 1, 1], vertical_alignment="center")
    if st.session_state.likes_dirty
    else st.columns([1, 1, 1], vertical_alignment="center")
)

if st.session_state.likes_dirty:
    with cols[0]:
        st.markdown('<span id="floating-bar-marker" class="layout-marker"></span>', unsafe_allow_html=True)
        if st.button("💾", help="Beğenileri Kaydet", key="btn_save_likes"):
            with st.spinner("Beğeniler kaydediliyor..."):
                save_deals_df(st.session_state.df)
                st.session_state.likes_dirty = False
            st.rerun()
    c_up, c_sc, c_lk = cols[1], cols[2], cols[3]
else:
    c_up, c_sc, c_lk = cols[0], cols[1], cols[2]

with c_up:
    if not st.session_state.likes_dirty:
        st.markdown('<span id="floating-bar-marker" class="layout-marker"></span>', unsafe_allow_html=True)
    if st.button("📤", help="Broşür Yükle", key="btn_upload"):
        upload_dialog()
with c_sc:
    if st.button(
        "✨",
        help="Fiyatları Puanla",
        key="btn_score",
        disabled=df.empty,
    ):
        score_confirm_dialog()
with c_lk:
    like_btn_icon = "↩️" if st.session_state.view_liked else "❤️"
    like_btn_help = (
        "Ana Ekrana Dön" if st.session_state.view_liked else "Beğenilen Ürünler"
    )
    if st.button(like_btn_icon, help=like_btn_help, key="btn_liked"):
        st.session_state.view_liked = not st.session_state.view_liked
        st.rerun()
