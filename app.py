import json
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

MODEL_NAME = "gemini-3.1-flash-lite"  # Change to "gemini-2.5-flash" if needed
IMAGE_TARGET_WIDTH = 1300
JPEG_QUALITY = 75
BATCH_SIZE = 3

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

# Edit your personal preferences here in code whenever you want
SCORING_PREFERENCES = """
- We generally buy a lot of meat (et/tavuk/balık), fruits, and vegetables.
- Price per kilo/liter matters most, adjusted by product type (e.g. a €0.20/kg difference matters for potatoes, NOT for meat).
- Hard price ceilings (normally NEVER buy above these):
  * Fruits & vegetables: we do NOT buy any fruit or vegetable above €2.00/kg. Give very low scores (1-3) if > €2.00/kg unless it's a liked item with a massive drop.
  * Meat: we normally do NOT buy meat above €10.00/kg. Give low scores if > €10.00/kg.
- Reference price targets:
  * General meat: we want it below €10/kg.
  * Pork (domuz eti): should be lower than €8/kg; optimal is around €6/kg (hard to find, give high score if near €6/kg).
  * Fruits & vegetables: ideally lower than €1.00/kg; acceptable up to €1.20/kg.
  * Special fruits/vegetables (such as tomatoes, kiwi, kaki, etc.): can be higher than €1.20/kg (still respect the €2.00/kg hard cap).
  * Potatoes (patates): must be very cheap, €0.30/kg at most.
- Guess whether the price is a REAL deal or just the normal regular price, using your knowledge of Dutch/German supermarket prices AND by comparing against previous weeks and other markets in the list. Penalize fake deals or normal prices disguised as deals.
- We care about quality: penalize items with too much bone/water/fat or fake deals where the price didn't really drop.
- We also care about cheap chocolate bars and cheap off-brand cola (we don't care about cola brand).
- For liked items (provided separately), focus on the TYPE of product regardless of brand: give them a high score (8-10) ONLY when their price drops noticeably compared to other weeks or markets.
- Compare prices across the 4-week window (2 weeks before, 1 week before, this week, next week) and across all markets (NL & DE).
- Keep `score_reason_tr` extremely concise (max 6-8 words in Turkish).
"""

# ---------------------------------------------------------------------------
# MOBILE-FIRST CUSTOM CSS
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
    /* 1. Hide Streamlit chrome */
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

    /* 2. Collapse marker containers */
    div[data-testid="stElementContainer"]:has(> div > div > span.layout-marker),
    div.element-container:has(span.layout-marker) {
        display: none !important;
        margin: 0 !important;
        padding: 0 !important;
        height: 0 !important;
        min-height: 0 !important;
    }

    /* 3. Page padding */
    .block-container {
        padding-top: 0.75rem !important;
        padding-bottom: 130px !important;
        padding-left: 0.75rem !important;
        padding-right: 0.75rem !important;
        max-width: 100% !important;
        box-sizing: border-box !important;
    }

    /* 4. Top bar: Market selector (LEFT) | Date arrows (RIGHT) */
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

    /* 5. Date row (◀ | date ● | ▶) */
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

    /* 6. Deal row + Like heart button (works identically on mobile & desktop) */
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

    /* 7. Floating bottom-right action bar */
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
        description="Start date of the folder week in DD-MM-YYYY format (use current year if the flyer omits the year)"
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
        description="Very concise Turkish reason (max 6-8 words)"
    )

class ScoreBatch(BaseModel):
    scores: List[ScoredItem]

# ---------------------------------------------------------------------------
# HELPERS: GOOGLE SHEETS & DATES
# ---------------------------------------------------------------------------
@st.cache_resource
def get_gsheets_conn():
    return st.connection("gsheets", type=GSheetsConnection)

@st.cache_resource
def get_gemini_client():
    return genai.Client(api_key=st.secrets["GEMINI_API_KEY"])

def load_deals_df() -> pd.DataFrame:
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
    # Force string/object dtype so empty columns read as float64 NaN don't crash on string assignment
    df["score_reason_tr"] = df["score_reason_tr"].fillna("").astype(str)
    df["product_name_tr"] = df["product_name_tr"].fillna("").astype(str)
    df["original_name"] = df["original_name"].fillna("").astype(str)
    df["category"] = df["category"].fillna("").astype(str)
    df["unit_size"] = df["unit_size"].fillna("").astype(str)
    df["price_per_kg_or_l"] = df["price_per_kg_or_l"].fillna("").astype(str)
    df["is_liked"] = df["is_liked"].astype(str).str.lower().isin(["true", "1", "yes"])
    df["market"] = df["market"].fillna("").astype(str).str.strip()
    df["folder_date"] = df["folder_date"].fillna("").astype(str).str.strip()
    # Explicitly drop free (€0.00) or invalid-price rows
    df = df[df["deal_price"].notna() & (df["deal_price"] > 0)].reset_index(drop=True)
    return df

def save_deals_df(df: pd.DataFrame):
    conn = get_gsheets_conn()
    out = df[SHEET_COLUMNS].copy()
    out = out[pd.to_numeric(out["deal_price"], errors="coerce").fillna(0) > 0]
    conn.update(worksheet="deals", data=out)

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

def get_sorted_folder_dates(market_df: pd.DataFrame) -> List[date]:
    """Return sorted unique parsed dates for a given market."""
    if market_df.empty:
        return []
    dates = set()
    for raw_str in market_df["folder_date"].dropna().unique():
        parsed = parse_dmy(raw_str)
        if parsed is not None:
            dates.add(parsed)
    return sorted(dates)

def find_active_folder_date(market_df: pd.DataFrame, target_date: date) -> Optional[str]:
    """
    Find the folder_date for a market that is:
      - on or before target_date (folder_date <= target_date)
      - within a 1-week duration (0 <= (target_date - folder_date).days < 7)
    If multiple folders qualify (e.g., regular weekly + weekend folder),
    pick the nearest one to target_date (the latest date <= target_date).
    Returns the raw folder_date string from the DataFrame, or None if none qualifies.
    """
    if market_df.empty:
        return None
    candidates = []
    for raw_str in market_df["folder_date"].dropna().unique():
        parsed = parse_dmy(raw_str)
        if parsed is None:
            continue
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
    resp = client.models.generate_content(
        model=MODEL_NAME,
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

    # Safety guard: if Gemini still returned a bogus past year (< today.year - 1), snap to today's year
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
      * 'Diğer Gıda' (bread, pasta, oil, sauces, frozen food, etc.)
      * 'Diğer' (clothes, tools, cleaning, non-food)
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

        resp = client.models.generate_content(
            model=MODEL_NAME,
            contents=parts,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=DealBatch,
                temperature=0.1,
            ),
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

def run_scoring(df: pd.DataFrame, active_dt: date) -> pd.DataFrame:
    client = get_gemini_client()
    # 4-week window relative to active_dt: [active_dt - 14 days, active_dt + 13 days]
    start_win = active_dt - timedelta(days=14)
    end_win = active_dt + timedelta(days=13)

    parsed_dates = df["folder_date"].apply(parse_dmy)
    mask = parsed_dates.apply(lambda d: d is not None and start_win <= d <= end_win)
    window_df = df[mask].copy()
    if window_df.empty:
        return df

    liked_types = sorted(
        set(
            df.loc[df["is_liked"] == True, "product_name_tr"]
            .dropna()
            .astype(str)
            .tolist()
        )
    )

    items_payload = []
    for idx, row in window_df.iterrows():
        items_payload.append(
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

    prompt = f"""
    You are a smart grocery deal analyst for a household shopping in the NL/DE border area (Lidl/Aldi/AH).
    Score EVERY item in the list below from 1 to 10 (10 = amazing must-buy deal, 1 = skip/bad value).

    User Preferences:
    {SCORING_PREFERENCES}

    User's Liked Product Types (ignore brand, watch for price drops on similar types):
    {liked_types}

    Items across the 4-week window (some weeks may be absent, compare what is present):
    {json.dumps(items_payload, ensure_ascii=False)}

    Return a score and a very concise Turkish reason (max 6-8 words) for every row_index.
    """
    resp = client.models.generate_content(
        model=MODEL_NAME,
        contents=[prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ScoreBatch,
            temperature=0.2,
        ),
    )
    result = ScoreBatch.model_validate_json(resp.text)
    updated_df = df.copy()
    # Explicitly ensure string dtype before assigning text reasons
    updated_df["score_reason_tr"] = updated_df["score_reason_tr"].fillna("").astype(str)
    updated_df["priority_score"] = pd.to_numeric(updated_df["priority_score"], errors="coerce")
    for sc in result.scores:
        if sc.row_index in updated_df.index:
            updated_df.at[sc.row_index, "priority_score"] = float(sc.priority_score)
            updated_df.at[sc.row_index, "score_reason_tr"] = str(sc.score_reason_tr)
    return updated_df

# ---------------------------------------------------------------------------
# SESSION STATE
# ---------------------------------------------------------------------------
if "active_date" not in st.session_state:
    st.session_state.active_date = date.today()
if "view_liked" not in st.session_state:
    st.session_state.view_liked = False
if "needs_scoring" not in st.session_state:
    st.session_state.needs_scoring = False
if "likes_dirty" not in st.session_state:
    st.session_state.likes_dirty = False
if "df" not in st.session_state:
    st.session_state.df = load_deals_df()
    if (
        not st.session_state.df.empty
        and st.session_state.df["priority_score"].isna().any()
    ):
        st.session_state.needs_scoring = True

df = st.session_state.df

# ---------------------------------------------------------------------------
# DIALOGS (UPLOAD & SCORE CONFIRMATION)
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

        combined = pd.concat([df, new_df], ignore_index=True)
        save_deals_df(combined)
        st.session_state.df = load_deals_df()
        st.session_state.likes_dirty = False
        st.session_state.needs_scoring = True

        parsed_dt = parse_dmy(meta.folder_date)
        if parsed_dt:
            st.session_state.active_date = parsed_dt
        st.success(f"{len(new_df)} ürün kaydedildi! Puanlamak için ✨ butonuna basın.")
        st.rerun()

@st.dialog("Puanlamayı Başlat")
def score_confirm_dialog():
    st.write(
        "Son 2 hafta, bu hafta ve gelecek haftadaki tüm market fiyatları karşılaştırılarak ürünler **1–10** arası puanlanacak."
    )
    st.write("Devam etmek istiyor musunuz?")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("İptal", use_container_width=True):
            st.rerun()
    with c2:
        if st.button("Evet, Puanla", type="primary", use_container_width=True):
            with st.spinner("Gemini tüm fiyatları karşılaştırıyor..."):
                scored_df = run_scoring(
                    st.session_state.df, st.session_state.active_date
                )
                save_deals_df(scored_df)
                st.session_state.df = load_deals_df()
                st.session_state.likes_dirty = False
                st.session_state.needs_scoring = False
            st.rerun()

# ---------------------------------------------------------------------------
# TOP BAR: MARKET SELECTOR (LEFT) | FOLDER DATE ARROWS + DOT (RIGHT)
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
    mkt_df = df[df["market"] == selected_market] if (not df.empty and selected_market in known_markets) else pd.DataFrame(columns=SHEET_COLUMNS)
    folder_dates = get_sorted_folder_dates(mkt_df)
    matched_folder_str = find_active_folder_date(mkt_df, active_date)
    dot_color = "#2ecc71" if matched_folder_str is not None else "#e74c3c"

    prev_candidates = [d for d in folder_dates if d < active_date]
    next_candidates = [d for d in folder_dates if d > active_date]

    a1, a2, a3 = st.columns([1, 3, 1], vertical_alignment="center")
    with a1:
        st.markdown('<span id="date-row-marker" class="layout-marker"></span>', unsafe_allow_html=True)
        if st.button("◀", key="prev_folder", disabled=len(prev_candidates) == 0):
            # Jump to the nearest earlier known folder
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
            # Jump to the nearest later known folder
            st.session_state.active_date = next_candidates[0]
            st.rerun()

# ---------------------------------------------------------------------------
# MAIN CONTENT: LIKED VIEW vs. MARKET DEALS VIEW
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
                    st.success(row["score_reason_tr"])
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
            st.caption(
                f"📅 Gösterilen broşür: **{matched_folder_str}**"
            )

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
# FLOATING BOTTOM-RIGHT ACTION BAR (SAVE LIKES | UPLOAD | SCORE | LIKED)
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
        disabled=not st.session_state.needs_scoring,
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
