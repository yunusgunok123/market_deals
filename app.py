"""Market Indirimleri: Streamlit + Gemini + Google Sheets.
Run: streamlit run market_indirimleri_guncel.py
Required sheet: deals, with the columns listed in COLS.
"""
import hashlib
import urllib.request
import urllib.error
import urllib.parse
import json
import html
import math
import random
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from difflib import SequenceMatcher
from urllib.parse import quote_plus
from typing import Literal

import fitz
import pandas as pd
import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from streamlit_gsheets import GSheetsConnection

st.set_page_config(page_title="Market İndirimleri", page_icon="🛒", layout="wide", initial_sidebar_state="collapsed")
LITE = "gemini-3.1-flash-lite"
SCORE_MODEL = LITE
COLS = ["market", "folder_date", "product_name_tr", "original_name", "category", "deal_price", "unit_size", "price_per_kg_or_l", "priority_score", "score_reason_tr", "source_page", "user_stars", "score_direction"]
CATEGORIES = ["Tümü", "Et ve Balık", "Meyve ve Sebze", "Süt Ürünleri ve Peynir", "Atıştırmalık ve İçecek", "Diğer Gıda", "Diğer"]
ALL = "Tüm Marketler"
SCORE_BATCH = 12
SKIP_LAST_PAGES = 4
PARSE_WORKERS = 4
FEEDBACK_DEBOUNCE = 10.0

st.markdown('''<style>
header[data-testid="stHeader"],div[data-testid="stToolbar"],.stDeployButton,#MainMenu,footer{display:none!important}
.block-container{max-width:960px!important;padding:.7rem .75rem 145px!important;margin:auto!important}
.date-pill{font-weight:600;font-size:.82rem;white-space:nowrap;display:inline-flex;align-items:center;padding:8px 10px;border-radius:10px;background:rgba(128,128,128,.12);border:1px solid rgba(128,128,128,.2)}
.deal-info-badges{display:flex;flex-wrap:wrap;gap:7px;margin:6px 0 12px}
.deal-info-badge{display:inline-flex;align-items:center;max-width:100%;overflow-wrap:anywhere;padding:4px 10px;border-radius:999px;background:rgba(128,128,128,.14);border:1px solid rgba(128,128,128,.23);font-size:.77rem}
.deal-info-badge a{color:inherit;text-decoration:underline}
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker){align-items:flex-start;gap:6px}
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker)>div:last-child{flex:0 0 160px!important;min-width:160px!important}
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker) details{border-radius:12px;border:1px solid rgba(128,128,128,.22);background:rgba(128,128,128,.05)}
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker) details summary{min-height:44px;padding:.55rem .7rem;font-size:.91rem}
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker) button{min-height:44px;border-radius:12px}
div[data-testid="stHorizontalBlock"]:has(.feedback-controls){gap:3px!important}
.floating-tools{position:fixed;bottom:72px;right:18px;z-index:999}
@media(max-width:600px){.block-container{padding-left:.55rem!important;padding-right:.55rem!important}}


/* Original compact expander appearance: one border, left chevron and title. */
div[data-testid="stVerticalBlockBorderWrapper"]:has(.product-card-marker) {
  border-radius:11px!important;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.product-card-marker) button[kind="tertiary"],
div[class*="st-key-toggle_deal_open_"] button {
  width:100%!important;justify-content:flex-start!important;text-align:left!important;
  border:0!important;box-shadow:none!important;background:transparent!important;
  padding:0!important;min-height:28px!important;border-radius:0!important;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.product-card-marker) button[kind="tertiary"] p,
div[class*="st-key-toggle_deal_open_"] button p {
  text-align:left!important;width:100%!important;margin:0!important;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.product-card-marker) [data-testid="stVerticalBlock"] {gap:.55rem!important;}

/* Target Streamlit's rendered button wrapper, not an assumed kind attribute. */
div[class*="st-key-toggle_deal_open_"] button,
div[class*="st-key-toggle_deal_open_"] [data-testid^="stBaseButton"],
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker) > div:first-child button {
  display:flex!important;justify-content:flex-start!important;text-align:left!important;
  border:0!important;box-shadow:none!important;background:transparent!important;
  min-height:30px!important;padding:0!important;
}
div[class*="st-key-toggle_deal_open_"] button p,
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker) > div:first-child button p {
  text-align:left!important;width:100%!important;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.product-card-marker) {
  padding:8px 12px!important;
}
/* Center only images within the product card. */
div[data-testid="stVerticalBlockBorderWrapper"]:has(.product-card-marker) [data-testid="stImage"] {
  width:fit-content!important;max-width:100%!important;margin-inline:auto!important;
}


/* Compact full-width tap target, visually matching the original expander. */
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker) > div:first-child [data-testid="stBaseButton-tertiary"],
button[data-testid="stBaseButton-tertiary"] {
  width:100%!important;min-height:40px!important;justify-content:flex-start!important;
  text-align:left!important;padding:0 8px!important;background:transparent!important;
  border:0!important;box-shadow:none!important;
}
button[data-testid="stBaseButton-tertiary"] p,
button[data-testid="stBaseButton-tertiary"] div {
  text-align:left!important;justify-content:flex-start!important;
}
/* Image is centered regardless of Streamlit's surrounding columns. */
div[data-testid="stImage"] {margin-left:auto!important;margin-right:auto!important;}
div[data-testid="stImage"] img {margin-left:auto!important;margin-right:auto!important;display:block!important;}
/* The rating is one compact button, never a row of five star controls. */
div[class*="st-key-rate_open_"] button {white-space:nowrap!important;min-width:0!important;padding:6px 4px!important;}

/* Keep product and rating button on one row on phones. */
@media (max-width:600px) {
  div[data-testid="stHorizontalBlock"]:has(.deal-row-marker) {
    display:flex!important;flex-wrap:nowrap!important;align-items:flex-start!important;gap:5px!important;
  }
  div[data-testid="stHorizontalBlock"]:has(.deal-row-marker) > div:first-child {
    flex:1 1 0!important;min-width:0!important;width:auto!important;
  }
  div[data-testid="stHorizontalBlock"]:has(.deal-row-marker) > div:last-child {
    flex:0 0 70px!important;width:70px!important;min-width:70px!important;
  }
  div[class*="st-key-rate_open_"] button {font-size:.78rem!important;}
}

/* Product rows: compact, subtle background, full-width tap target. */
div[data-testid="stVerticalBlockBorderWrapper"]:has(div[class*="st-key-toggle_deal_open_"]) {
  padding:0 12px!important;background:rgba(128,128,128,.035)!important;
  border:1px solid rgba(128,128,128,.23)!important;border-radius:11px!important;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(div[class*="st-key-toggle_deal_open_"]) [data-testid="stVerticalBlock"] {
  gap:.35rem!important;
}
div[class*="st-key-toggle_deal_open_"] button,
div[class*="st-key-toggle_deal_open_"] [data-testid^="stBaseButton"] {
  display:flex!important;width:100%!important;min-height:34px!important;
  justify-content:flex-start!important;text-align:left!important;
  background:transparent!important;border:0!important;box-shadow:none!important;
  padding:3px 2px!important;border-radius:0!important;
}
div[class*="st-key-toggle_deal_open_"] button p {text-align:left!important;width:100%!important;}

/* Keep the three date controls together, right aligned and vertically centered. */
div[data-testid="stHorizontalBlock"]:has(#date-row-marker){display:flex!important;align-items:center!important;justify-content:flex-end!important;gap:5px!important;width:100%!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker)>div:first-child{margin-right:auto!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker)>div:last-child{flex:0 0 210px!important;max-width:210px!important;min-width:0!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker) div[data-testid="stHorizontalBlock"]:has(.date-pill){display:flex!important;flex-wrap:nowrap!important;align-items:center!important;justify-content:flex-end!important;gap:5px!important;width:100%!important}
div[data-testid="stHorizontalBlock"]:has(.date-pill)>div{flex:0 0 auto!important;width:auto!important;min-width:0!important;align-self:center!important}
div[data-testid="stHorizontalBlock"]:has(.date-pill) button{width:34px!important;height:38px!important;min-height:38px!important;padding:0!important}
div[data-testid="stHorizontalBlock"]:has(.date-pill) .date-pill{height:38px!important;box-sizing:border-box!important;display:flex!important;align-items:center!important;justify-content:center!important}
div[data-testid="stHorizontalBlock"]:has(.date-pill) div[data-testid="stElementContainer"]{margin:0!important;padding:0!important}
div[data-testid="stHorizontalBlock"]:has(.date-pill) div[data-testid="stMarkdownContainer"] p{margin:0!important}
@media(max-width:600px){div[data-testid="stHorizontalBlock"]:has(#date-row-marker)>div:last-child{flex-basis:195px!important;max-width:195px!important}}

/* Directly frame the star widget, avoiding Streamlit container padding. */
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker)>div:last-child [data-testid="stElementContainer"]:has([data-testid="stFeedback"]){
  height:46px!important;
  min-height:46px!important;
  max-height:46px!important;
  box-sizing:border-box!important;
  border:1px solid rgba(128,128,128,.22)!important;
  background:rgba(128,128,128,.05)!important;
  border-radius:12px!important;
  display:flex!important;
  align-items:center!important;
  justify-content:center!important;
  padding:0 4px!important;
  margin:16px 0 0!important;
}
div[data-testid="stHorizontalBlock"]:has(.deal-row-marker)>div:last-child [data-testid="stFeedback"]{
  display:flex!important;
  align-items:center!important;
  justify-content:center!important;
  margin:0!important;
  padding:0!important;
}

/* Three compact floating action buttons, bottom-left, safe-area aware. */
div[class*="st-key-action_upload"],
div[class*="st-key-action_score"],
div[class*="st-key-action_manage"] {
  position:fixed!important;
  bottom:calc(18px + env(safe-area-inset-bottom, 0px))!important;
  z-index:999!important;
  width:46px!important;
  height:46px!important;
  margin:0!important;
}
div[class*="st-key-action_upload"] {left:12px!important;}
div[class*="st-key-action_score"] {left:66px!important;}
div[class*="st-key-action_manage"] {left:120px!important;}
div[class*="st-key-action_upload"] button,
div[class*="st-key-action_score"] button,
div[class*="st-key-action_manage"] button {
  width:46px!important;height:46px!important;min-height:46px!important;
  padding:0!important;border-radius:50%!important;
  background:var(--secondary-background-color, #252b34)!important;
  border:1px solid rgba(128,128,128,.4)!important;
  box-shadow:0 3px 12px rgba(0,0,0,.22)!important;
  display:flex!important;align-items:center!important;justify-content:center!important;
}

/* Mobile: keep market picker and date navigation in one row. */
@media (max-width:600px) {
  div[data-testid="stHorizontalBlock"]:has(#date-row-marker) {
    display:flex!important;flex-direction:row!important;flex-wrap:nowrap!important;
    align-items:center!important;gap:6px!important;width:100%!important;
  }
  div[data-testid="stHorizontalBlock"]:has(#date-row-marker) > div:first-child {
    flex:1 1 0!important;width:0!important;min-width:0!important;max-width:none!important;
  }
  div[data-testid="stHorizontalBlock"]:has(#date-row-marker) > div:last-child {
    flex:0 0 174px!important;width:174px!important;min-width:0!important;max-width:174px!important;
  }
  div[data-testid="stHorizontalBlock"]:has(#date-row-marker) > div:first-child [data-testid="stSelectbox"] {
    width:100%!important;min-width:0!important;
  }
  div[data-testid="stHorizontalBlock"]:has(#date-row-marker) > div:first-child [data-baseweb="select"] {
    min-width:0!important;width:100%!important;
  }
  div[data-testid="stHorizontalBlock"]:has(#date-row-marker) > div:first-child [data-baseweb="select"] > div {
    min-width:0!important;overflow:hidden!important;
  }
  div[data-testid="stHorizontalBlock"]:has(#date-row-marker) div[data-testid="stHorizontalBlock"]:has(.date-pill) {
    gap:3px!important;justify-content:space-between!important;
  }
  div[data-testid="stHorizontalBlock"]:has(#date-row-marker) div[data-testid="stHorizontalBlock"]:has(.date-pill) button {
    width:28px!important;min-width:28px!important;height:36px!important;min-height:36px!important;
  }
  div[data-testid="stHorizontalBlock"]:has(#date-row-marker) .date-pill {
    font-size:.72rem!important;padding:5px 5px!important;height:36px!important;
  }
}

/* Align date navigation with market select at every viewport width.
   The nested date columns have an extra top offset in Streamlit. */
div[data-testid="stHorizontalBlock"]:has(#date-row-marker) > div:last-child {
  transform:translateY(-8px)!important;
}
</style>''', unsafe_allow_html=True)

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
    price_role: Literal["total", "per_kg", "per_l", "unknown"] = "unknown"

class Deals(BaseModel):
    deals: list[Deal]

class Score(BaseModel):
    row_index: int
    priority_score: int = Field(ge=1, le=10)
    score_reason_tr: str

class Scores(BaseModel):
    scores: list[Score]


def parse_date(s):
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(str(s).strip(), fmt).date()
        except ValueError:
            pass
    return None


def dmy(d):
    return d.strftime("%d-%m-%Y")


def price_number(s):
    s = str(s).replace("€", "").replace(" ", "").strip()
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    else:
        s = s.replace(",", ".")
    try:
        v = float(s)
        return v if math.isfinite(v) and v > 0 else None
    except ValueError:
        return None


def normalized_unit_price(deal_price, unit_size, printed):
    """Prefer printed €/kg or €/L; never infer from a range/alternative pack."""
    units = r"kg|kilo|gr|g|liter|litre|ltr|ml|cl|dl|l"
    p = str(printed).lower().replace(" ", "")
    match = re.search(rf"(?:€)?(\d+(?:[.,]\d+)?)(?:€)?(?:/|per)(\d+(?:[.,]\d+)?)?({units})\b", p)
    if match:
        v = price_number(match.group(1))
        q = price_number(match.group(2)) if match.group(2) else 1
        u = match.group(3)
        if v and q:
            factor = 1000 if u in ("gr", "g", "ml") else 100 if u == "cl" else 10 if u == "dl" else 1
            return round(v * factor / q, 2), "kg" if u in ("kg", "kilo", "gr", "g") else "L"
    s = str(unit_size).lower().strip()
    if re.search(r"\d\s*(?:-|–|/|\bof\b|\bor\b)\s*\d", s) or re.search(r"\d\s*(?:g|kg|ml|l)\s*(?:/|of|or|,)\s*\d", s):
        return None, ""
    match = re.search(rf"(?:(\d+)\s*[x×*]\s*)?(\d+(?:[.,]\d+)?)\s*({units})\b", s)
    if not match:
        return None, ""
    mult = int(match.group(1) or 1)
    qty = price_number(match.group(2))
    u = match.group(3)
    if not qty or mult < 1:
        return None, ""
    factor = 1000 if u in ("gr", "g", "ml") else 100 if u == "cl" else 10 if u == "dl" else 1
    result = float(deal_price) * factor / (mult * qty)
    if not 0.02 <= result <= 250:
        return None, ""
    return round(result, 2), "kg" if u in ("kg", "kilo", "gr", "g") else "L"


def unit_text(row):
    v, u = normalized_unit_price(row["deal_price"], row["unit_size"], row["price_per_kg_or_l"])
    return f"€{v:.2f}/{u}" if v is not None else ""


def norm_category(s):
    for c in CATEGORIES[1:]:
        if str(s).strip().casefold() == c.casefold():
            return c
    return "Diğer Gıda"


def market_name(s):
    s = re.sub(r"\s+", " ", str(s)).strip()
    if s.lower() in ("lidl", "aldi", "albert heijn", "jumbo", "plus", "dirk"):
        return s.title() + " NL"
    return s or "Bilinmeyen Market"


@st.cache_resource
def gsheets():
    return st.connection("gsheets", type=GSheetsConnection)


@st.cache_resource
def gemini():
    return genai.Client(api_key=st.secrets["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=45000))


@st.cache_data(ttl=300, show_spinner=False)
def read_sheet():
    try:
        raw = gsheets().read(worksheet="deals", ttl=0)
    except Exception as exc:
        if "worksheet" in str(exc).lower() or "not found" in str(exc).lower():
            raw = pd.DataFrame(columns=COLS)
        else:
            raise
    if raw is None:
        raise RuntimeError("Google Sheets bos yanit verdi; kayitlar korunuyor.")
    for c in COLS:
        if c not in raw:
            raw[c] = ""
    df = raw[COLS].copy()
    for c in ("deal_price", "priority_score", "source_page"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in ("market", "folder_date", "product_name_tr", "original_name", "category", "unit_size", "price_per_kg_or_l", "score_reason_tr"):
        df[c] = df[c].fillna("").astype(str).str.strip().replace({"nan": "", "None": ""})
    df["score_direction"] = df["score_direction"].fillna("").astype(str).str.strip().str.lower()
    df["score_direction"] = df["score_direction"].where(df["score_direction"].isin(("up", "down")), "")
    df["user_stars"] = pd.to_numeric(df["user_stars"], errors="coerce")
    df.loc[~df["user_stars"].between(1, 5), "user_stars"] = float("nan")
    df["category"] = df["category"].map(norm_category)
    # Never silently discard sheet rows: filtering is a view concern, not storage.
    df = df.reset_index(drop=True)
    df["_date"] = df["folder_date"].map(parse_date)
    return df


def save_sheet(df, *, allow_delete=False):
    """Fail closed: no empty, stale or shrinking writes without explicit permission."""
    if st.session_state.get("load_error"):
        raise RuntimeError("Sheets okuma hatasi var; yazma engellendi: " + str(st.session_state.load_error))
    if df is None or df.empty:
        raise RuntimeError("Bos tablo Google Sheets'e yazilamaz.")
    current = gsheets().read(worksheet="deals", ttl=0)
    if current is None:
        raise RuntimeError("Google Sheets okuma bos dondu; yazma iptal.")
    if len(current) > len(df) and not allow_delete:
        raise RuntimeError(f"Veri kaybi korumasi: Sheets {len(current)} satir, yeni veri {len(df)} satir. Yazma iptal.")
    if len(current) and not allow_delete:
        key_cols = ["market", "folder_date", "original_name", "deal_price", "unit_size"]
        if all(k in current.columns and k in df.columns for k in key_cols):
            def row_keys(frame):
                return {tuple(str(v).strip().casefold() for v in row) for row in frame[key_cols].fillna("").itertuples(index=False, name=None)}
            missing = row_keys(current) - row_keys(df)
            if missing:
                raise RuntimeError(f"Veri kaybi korumasi: {len(missing)} mevcut urun kaybolacak. Yazma iptal.")
    out = df[COLS].copy()
    out["priority_score"] = pd.to_numeric(out["priority_score"], errors="coerce").apply(lambda x: int(x) if pd.notna(x) else "")
    gsheets().update(worksheet="deals", data=out)
    read_sheet.clear()


def refresh():
    st.session_state.df = read_sheet().copy()
    st.session_state.load_error = None
    st.session_state.dirty = set()
    st.session_state.feedback_due = None


def call_ai(model, contents, schema, max_tokens=8192, attempts=3):
    last = None
    for attempt in range(attempts):
        try:
            config = types.GenerateContentConfig(response_mime_type="application/json", response_schema=schema, temperature=0,
                max_output_tokens=max_tokens, thinking_config=types.ThinkingConfig(thinking_budget=0))
            response = gemini().models.generate_content(model=model, contents=contents, config=config)
            if not response.text:
                raise ValueError("Boş model yanıtı")
            return schema.model_validate_json(response.text)
        except Exception as exc:
            last = exc
            if attempt + 1 < attempts:
                time.sleep(min(12, 2 ** attempt * 2 + random.random()))
    raise last


def page_jpeg(page, width=1500):
    scale = min(width / max(page.rect.width, 1), 2400 / max(page.rect.height, 1))
    return page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False).tobytes("jpeg", jpg_quality=80)


def detect_meta(pdf, markets):
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        if not len(doc):
            raise ValueError("PDF boş")
        images = [types.Part.from_bytes(data=page_jpeg(doc[i], 1100), mime_type="image/jpeg") for i in range(min(2, len(doc)))]
        pages = len(doc)
    prompt = f"Identify supermarket and NL/DE country and flyer START date DD-MM-YYYY. Today {dmy(date.today())}. Known markets: {markets}. Never return ending date."
    result = call_ai(LITE, images + [prompt], Meta)
    dt = parse_date(result.folder_date) or date.today()
    return market_name(result.market), dt, pages


EXTRACT_PROMPT = """Pay attention to exact variant/subtype for every product: plain vs sweetened, fresh vs processed, flavored vs unflavored, premium vs basic, and tiny packs vs family packs. Preserve these distinctions in Turkish and original names.
Read actual payable offers on this supermarket flyer page. Never invent products, amounts or prices.
Determine whether each printed price is a total package price (price_role=total), a per-kg price (per_kg), a per-litre price (per_l), or ambiguous (unknown). Omit unknown.
A per-kg label is not a total price even when an approximate pack weight is nearby. For per_kg/per_l set unit_size empty and record printed unit price.
For package deals preserve total payable price and total quantity. For multiple alternatives with different weights, do not invent a single unit price; leave it empty.
Distinguish plain unsweetened yogurt from fruit dessert yogurt, vla, custard, milk desserts, sweetened/flavored dairy and plant-based alternatives; translate product type faithfully.
Distinguish fresh unprocessed meat from marinated, breaded, cooked, fatty, bone-in or processed meat. Preserve those descriptions in product names.
Skip coupon-only, loyalty points, stamps, free-with-points, deposit, crossed-out old prices, adjacent unrelated prices, and non-products.
Only include items visibly present on THIS page with a legible name and matching price.
Categories: Et ve Balık; Meyve ve Sebze; Süt Ürünleri ve Peynir; Atıştırmalık ve İçecek; Diğer Gıda; Diğer.
Return Turkish product_name_tr and the exact original Dutch/German original_name."""


def extract_pdf(pdf, progress):
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        count = len(doc) - SKIP_LAST_PAGES
        if count <= 0:
            raise ValueError("Son dört sayfa çıkarılınca işlenecek sayfa kalmadı")
        pages = [page_jpeg(doc[i]) for i in range(count)]
    def work(i):
        try:
            result = call_ai(LITE, [types.Part.from_bytes(data=pages[i], mime_type="image/jpeg"), EXTRACT_PROMPT], Deals, 12000)
            return i, result.deals, None
        except Exception as exc:
            return i, [], str(exc)[:140]
    results, failures = {}, []
    with ThreadPoolExecutor(max_workers=min(PARSE_WORKERS, len(pages))) as pool:
        futures = [pool.submit(work, i) for i in range(len(pages))]
        for n, future in enumerate(as_completed(futures), 1):
            i, deals, err = future.result()
            results[i] = deals
            if err:
                failures.append(f"Sayfa {i+1}: {err}")
            progress.progress(n / len(pages), text=f"PDF: {n}/{len(pages)} sayfa")
    rows, seen = [], set()
    for i in sorted(results):
        for deal in results[i]:
            d = deal.model_dump()
            role = d.pop("price_role", "unknown")
            price = price_number(d["deal_price"])
            if role == "unknown" or price is None or price < 0.10 or not d["original_name"].strip():
                continue
            d["deal_price"] = round(price, 2)
            if role in ("per_kg", "per_l"):
                u = "kg" if role == "per_kg" else "L"
                d["unit_size"] = ""
                d["price_per_kg_or_l"] = f"€{price:.2f}/{u}"
            d["category"] = norm_category(d["category"])
            computed, u = normalized_unit_price(price, d["unit_size"], "")
            printed, pu = normalized_unit_price(price, "", d["price_per_kg_or_l"])
            if printed is not None and computed is not None and u == pu and abs(printed-computed) > max(.10, .08*printed):
                d["unit_size"] = ""
            value, u = normalized_unit_price(price, d["unit_size"], d["price_per_kg_or_l"])
            # Never calculate a price per kg from a size range.
            d["price_per_kg_or_l"] = f"€{value:.2f}/{u}" if value is not None else ""
            d["source_page"] = i + 1
            key = (i, d["original_name"].strip().casefold(), price, d["unit_size"])
            if key in seen:
                continue
            seen.add(key)
            rows.append(d)
    return rows, failures


SYNONYMS = {"gehakt":"kıyma", "gemengd":"karışık", "halfomhalf":"karışık", "rundergehakt":"dana", "rund":"dana", "rind":"dana", "varken":"domuz", "schwein":"domuz", "kip":"tavuk", "huhn":"tavuk", "aardappelen":"patates", "aardappel":"patates", "kartoffel":"patates", "yoghurt":"yoğurt", "joghurt":"yoğurt", "melk":"süt", "milch":"süt", "augurk":"turşu", "eieren":"yumurta"}
STOPWORDS = {"de","het","een","der","die","das","und","mit","van","voor","zum","aus","fresh","frisch","vers","actie","angebot","bio","kg","g","ml","liter","l","pack","pak","stuk","stuks"}


def tokens(s):
    s = re.sub(r"half[- ]om[- ]half", "gemengd", str(s), flags=re.I)
    s = re.sub(r"yar[ıi] dana yar[ıi] domuz", "karışık", s, flags=re.I)
    s = unicodedata.normalize("NFKC", s.lower()).replace("ß", "ss")
    raw = re.findall(r"[^\W\d_]+", s, flags=re.UNICODE)
    return set(SYNONYMS.get(x, x) for x in raw if len(x) > 1 and x not in STOPWORDS)


def product_similarity(a, b):
    x = tokens(str(a["product_name_tr"]) + " " + str(a["original_name"]))
    y = tokens(str(b["product_name_tr"]) + " " + str(b["original_name"]))
    if not x or not y:
        return 0
    overlap = len(x & y) / min(len(x), len(y))
    return .7*overlap + .3*SequenceMatcher(None, " ".join(sorted(x)), " ".join(sorted(y))).ratio()


def candidate_context(df, idx, limit=12):
    row = df.loc[idx]
    price, unit = normalized_unit_price(row["deal_price"], row["unit_size"], row["price_per_kg_or_l"])
    if price is None:
        return "Güvenilir birim fiyat bulunamadı."
    matches = []
    for j, other in df.iterrows():
        if j == idx or other["category"] != row["category"]:
            continue
        p2, u2 = normalized_unit_price(other["deal_price"], other["unit_size"], other["price_per_kg_or_l"])
        if p2 is None or u2 != unit:
            continue
        sim = product_similarity(row, other)
        if sim >= .56:
            matches.append((sim, j, other, p2))
    matches.sort(key=lambda t: -t[0])
    return "\n".join(f"{r['market']} | {r['folder_date']} | {r['product_name_tr']} / {r['original_name']} | €{p:.2f}/{unit} | benzerlik {sim:.2f}" for sim, _, r, p in matches[:limit]) or "Güvenilir karşılaştırma bulunamadı."


# Fine-grained, deterministic product families. Broad UI categories remain unchanged.
SUBTYPES = [
    ("sütlü tatlı / vla", r"\b(?:vla|custard|puding|pudding|mousse|rijstdessert|sütlaç)\b"),
    ("meyveli/aromalı yoğurt", r"(?:meyveli|fruit.?yoghurt|vruchtenyoghurt|aardbei|çilek|vanille|şekerli|gezoet|roomyoghurt)"),
    ("bitkisel süt/yoğurt", r"(?:soja|soy|haver|oat|kokos|coconut|amandel|almond).{0,25}(?:milk|melk|yoghurt|yoğurt)|(?:milk|melk|yoghurt|yoğurt).{0,25}(?:soja|soy|haver|oat|kokos|coconut|amandel|almond)"),
    ("skyr/kwark", r"\b(?:skyr|kwark|quark)\b"),
    ("sade yoğurt", r"(?:yoghurt|joghurt|yoğurt)"),
    ("süt", r"\b(?:melk|milk|süt|milch)\b"),
    ("turşu", r"(?:turşu|tursu|augurk|cornichon|essiggurk|pickle)"),
    ("yumurta", r"(?:yumurta|eieren|\beier\b|\beggs?\b)"),
    ("karışık kıyma", r"(?:karışık kıyma|yarı yarıya kıyma|half.om.half|gemengd gehakt|hackfleisch gemischt)"),
    ("dana kıyma", r"(?:dana kıyma|rundergehakt|rinderhack)"),
    ("domuz kıyma", r"(?:domuz kıyma|varkensgehakt|schweinehack)"),
    ("işlenmiş et", r"(?:sosis|worst|wurst|sucuk|salam|salami|\bham\b|jambon)"),
    ("taze tavuk", r"(?:tavuk|kipfilet|kippen|hähnchen|huhn)"),
    ("patates", r"(?:patates|aardappel|kartoffel)"),
    ("domates", r"(?:domates|tomaat|tomaten)"),
    ("çikolata", r"(?:çikolata|chocolade|schokolade)"),
    ("gazlı içecek", r"(?:cola|limonade|frisdrank|softdrink)"),
    ("meyve suyu", r"(?:meyve suyu|vruchtensap|fruchtsaft|jus d.orange)"),
    ("peynir", r"(?:peynir|kaas|käse|cheese)"),
    ("ekmek", r"(?:ekmek|brood|brot|bread)"),
    ("makarna", r"(?:makarna|pasta|nudeln|spaghetti)"),
    ("pirinç", r"(?:pirinç|rijst|reis)"),
    ("balık / deniz ürünü", r"(?:balık|visfilet|zalm|lachs|tonijn|tuna|garnalen|shrimp)"),
    ("taze kırmızı et", r"(?:rundvlees|rinder|biefstuk|steak|entrecote|schnitzel|pirzola|karbonade)"),
    ("tereyağı", r"(?:tereyağı|roomboter|butter|boter)"),
    ("kahve", r"(?:kahve|koffie|kaffee|espresso|cappuccino)"),
    ("çay", r"(?:çay|\bthee\b|\btee\b)"),
    ("kuruyemiş", r"(?:fındık|badem|ceviz|noten|nüsse|pistache|cashew)"),
    ("dondurma", r"(?:dondurma|ijscreme|eiscreme|ice cream)"),
    ("bisküvi / kraker", r"(?:bisküvi|koekjes|kekse|cracker|waffel|wafel)"),
    ("bakliyat", r"(?:mercimek|nohut|fasulye|linzen|kikkererwten|bonen|linsen)"),
    ("yağ", r"(?:zeytinyağı|olijfolie|olivenöl|zonnebloemolie|ayçiçek yağı)"),
    ("temizlik", r"(?:wasmiddel|detergent|deterjan|reiniger|afwasmiddel|spülmittel)"),
    ("kişisel bakım", r"(?:shampoo|şampuan|tandpasta|diş macunu|deodorant|douchegel)"),
    ("giyim", r"(?:shirt|broek|jeans|kazak|trui|hoodie|çorap|sokken|ayakkabı|jurk|jacke)"),
]

def subtype(row):
    text = (str(row.get("product_name_tr", "")) + " " + str(row.get("original_name", ""))).casefold()
    for name, pattern in SUBTYPES:
        if re.search(pattern, text, re.I):
            return name
    return str(row.get("category", "Diğer")) + " / genel"


def feedback_weights(df):
    """Learn decision reliability, never map stars to product quality.

    Stars rate the AI's DECISION, not the item. A low rating gives no direction
    for a price correction. Shrink unreliable extreme scores toward neutral.
    """
    ratings = {}
    corrections = {}
    all_ratings = []
    for _, row in df.iterrows():
        stars = pd.to_numeric(row.get("user_stars"), errors="coerce")
        score = pd.to_numeric(row.get("priority_score"), errors="coerce")
        if pd.isna(stars) or pd.isna(score) or not 1 <= stars <= 5:
            continue
        family = subtype(row)
        ratings.setdefault(family, []).append(float(stars))
        if stars <= 2 and row.get("score_direction") in ("up", "down"):
            sign = 1 if row["score_direction"] == "up" else -1
            corrections.setdefault(family, []).append(sign * (3. - float(stars)))
        all_ratings.append(float(stars))
    # A 3-star decision is neutral, 4-5 increase confidence, 1-2 reduce it.
    # Strong prior prevents a handful of reviews from dominating a category.
    global_confidence = (12. + sum(x / 3. for x in all_ratings)) / (12. + len(all_ratings))
    weights = {}
    for family, stars in ratings.items():
        confidence = (8. * global_confidence + sum(x / 3. for x in stars)) / (8. + len(stars))
        changes = corrections.get(family, [])
        delta = sum(changes) / (10. + len(changes))
        weights[family] = {"samples": len(stars), "confidence": round(max(.65, min(1.12, confidence)), 4),
                           "delta": round(max(-2., min(2., delta)), 4)}
    weights["__global__"] = {"samples": len(all_ratings), "confidence": round(global_confidence, 4), "delta": 0.}
    return weights


def calibrate_score(score, family, weights):
    item = weights.get(family, weights.get("__global__", {}))
    confidence = item.get("confidence", 1.)
    return max(1, min(10, int(round(5. + (float(score) - 5.) * confidence + item.get("delta", 0.)))))


def persist_weights(df):
    weights = feedback_weights(df)
    rows = [{"subtype": k, **v} for k, v in sorted(weights.items())]
    gsheets().update(worksheet="model_weights", data=pd.Data(rows, columns=["subtype", "samples", "confidence", "delta"]))
    return weights



def dairy_type(row):
    name = (str(row["product_name_tr"]) + " " + str(row["original_name"])).lower()
    if re.search(r"vla|custard|puding|pudding|dessert|rijstdessert|mousse|chocolademelk", name):
        return "tatlı/sütlü tatlı; normal süt veya yoğurtla eşdeğer değil"
    if re.search(r"fruit|meyveli|aardbei|vanille|çilek|şekerli|gezoet|smaak|roomyoghurt", name):
        return "aromalı/meyveli/tatlı süt ürünü; sade yoğurtla eşdeğer değil"
    if re.search(r"soja|soy|haver|oat|kokos|coconut|amandel|almond", name):
        return "bitkisel alternatif; hayvansal sütle eşdeğer değil"
    if re.search(r"skyr|kwark|quark|griekse|greek|yoghurt|joghurt|yoğurt", name):
        return "yoğurt türü; yağ/protein/şeker içeriğini ve gramajı dikkate al"
    return ""


def auto_filter(row):
    """Only unambiguous non-food exclusions; food judgment stays with Gemini."""
    if row["category"] != "Diğer":
        return None
    if float(row["deal_price"]) < 15 and re.search(r"shirt|broek|pantolon|jeans|kazak|trui|pullover|hoodie|çorap|sokken|ayakkabı|ceket|elbise|jurk|fleece|boxer|pijama|pyjama", (str(row["product_name_tr"]) + " " + str(row["original_name"])).lower()):
        return None
    return "Gıda dışı; alışveriş önceliği düşük."


PREFERENCES = """NL/DE supermarket deal assessor. Score 1 (bad) to 10 (excellent). Evaluate a household's REAL value, not merely price per kg.
Use the SUBTYPE label to distinguish variants, processing, flavor, size and intended use across ALL categories. Never treat a flavored dessert as a plain staple, or processed meat as fresh meat. For tiny packs assess total practical value, not only EUR/kg. Compare all comparable offers across markets and weeks, even if already scored. Each scoring run must be internally consistent: the same comparable item cannot receive a high score while a substantially cheaper equivalent receives a low score. Lower price of an equivalent product should normally mean higher score.
Avoid rigid price ceilings for seasonal fruit, vegetables, dairy or meat. Seasonal availability and previous offers are evidence, not universal rules. Evaluate quality, nutrition, processing, usable yield, and pack size.
Dairy: distinguish plain milk/yogurt from sweet fruit yogurt, vla, custard, dessert, skyr, quark, cream and plant-based alternatives. Compare equivalent formulations only. Small 100-150g sweet desserts are NOT cheap everyday yogurt even when the pack price is low; scrutinize unit price and sugar.
Meat: distinguish beef/pork mix from pure beef/pork, lean vs fatty, bone content, cut, raw vs cooked/marinated/processed; never invent fat or meat percentages. Assess true value for money.
Prefer eggs, pickles, cheap chocolate and genuinely cheap staples. User feedback is about whether prior AI SCORES were judged appropriate, not whether the user likes the product. Use examples as soft calibration, never as facts about product composition.
Only cite a cheaper competitor when genuinely comparable. Short Turkish score_reason_tr (max 10 words). Return a score for EVERY requested ID."""


def feedback_examples(df, limit=20):
    selected = df[df["user_stars"].between(1, 5) & df["priority_score"].notna()].copy()
    if selected.empty:
        return "Henüz kullanıcı yıldız değerlendirmesi yok."
    selected = selected.sort_values("_date", ascending=False, na_position="last")
    return "\n".join(
        f"AI kararı {int(r['user_stars'])}/5 yıldız; yön {r.get('score_direction', '') or 'belirtilmedi'} | {r['product_name_tr']} / {r['original_name']} | "
        f"€{r['deal_price']:.2f} {r['unit_size']} | {unit_text(r)} | AI {int(r['priority_score'])}/10"
        for _, r in selected.head(limit).iterrows())



def harmonize_comparable_scores(df, ids):
    """Conservatively enforce price ordering for nearly identical offers.

    Only compare strong name matches, same unit and dairy subtype; this avoids
    ranking sweet yogurt against plain yogurt or processed meat against raw.
    """
    changed = 0
    for a_pos, i in enumerate(ids):
        a = df.loc[i]
        pa, ua = normalized_unit_price(a["deal_price"], a["unit_size"], a["price_per_kg_or_l"])
        if pa is None or pd.isna(a["priority_score"]):
            continue
        for j in ids[a_pos+1:]:
            b = df.loc[j]
            if a["category"] != b["category"] or pd.isna(b["priority_score"]):
                continue
            pb, ub = normalized_unit_price(b["deal_price"], b["unit_size"], b["price_per_kg_or_l"])
            if pb is None or ua != ub or product_similarity(a, b) < .88:
                continue
            if subtype(a) != subtype(b) or dairy_type(a) != dairy_type(b):
                continue
            # Different names with meat-specific processing or cut may still be
            # similar lexically. Let Gemini decide instead of forcing ordering.
            if a["category"] == "Et ve Balık" and str(a["original_name"]).casefold() != str(b["original_name"]).casefold():
                continue
            cheap, expensive = (i, j) if pa < pb else (j, i)
            low, high = min(pa, pb), max(pa, pb)
            if low <= 0 or high < low * 1.20:
                continue
            if df.at[cheap, "priority_score"] < df.at[expensive, "priority_score"]:
                df.at[expensive, "priority_score"] = max(1, int(df.at[cheap, "priority_score"]) - 1)
                df.at[expensive, "score_reason_tr"] = f"Benzer teklif daha ucuz: €{low:.2f}/{ua}."
                changed += 1
    return changed


def active_view(df, market, day):
    if df.empty:
        return df.copy(), {}
    chosen = df if market == ALL else df[df["market"] == market]
    active = {}
    for m, group in chosen.groupby("market"):
        dates = [d for d in group["_date"].dropna().unique() if 0 <= (day-d).days < 7]
        if dates:
            active[m] = max(dates)
    return chosen[chosen.apply(lambda r: r["market"] in active and r["_date"] == active[r["market"]], axis=1)].copy(), active


for key, default in {"dirty": set(), "feedback_due": None, "liked_view": False, "show_all": False, "upload_stage": 0, "upload_hash": "", "upload_info": None, "report": None, "toast": None, "score_active": None, "score_job": None, "upload_job": None}.items():
    if key not in st.session_state:
        st.session_state[key] = default
if "df" not in st.session_state:
    try:
        refresh()
        st.session_state.load_error = None
    except Exception as exc:
        st.session_state.df = pd.DataFrame(columns=COLS + ["_date"])
        st.session_state.load_error = str(exc)
if "day" not in st.session_state:
    st.session_state.day = datetime.now(ZoneInfo("Europe/Amsterdam")).date()
today_local = datetime.now(ZoneInfo("Europe/Amsterdam")).date()
if "last_local_day" not in st.session_state:
    st.session_state.last_local_day = today_local
elif today_local != st.session_state.last_local_day:
    if not st.session_state.get("date_manually_selected", False):
        st.session_state.day = today_local
    st.session_state.last_local_day = today_local
# Read cached Sheets data on reruns (cache expires every five minutes).
# Never overwrite pending local feedback or ongoing upload/scoring work.
if (not st.session_state.get("dirty") and not st.session_state.get("upload_job")
        and not st.session_state.get("score_active") and not st.session_state.get("score_job")):
    try:
        st.session_state.df = read_sheet().copy()
        st.session_state.load_error = None
    except Exception as exc:
        st.session_state.load_error = str(exc)
if st.session_state.toast:
    st.toast(st.session_state.toast)
    st.session_state.toast = None
if st.session_state.get("load_error"):
    st.error("Google Sheets okunamadı: " + st.session_state.load_error)
    if st.button("Yeniden dene"):
        read_sheet.clear()
        refresh()
        st.session_state.load_error = None
        st.rerun()
    st.stop()


def save_star_widget(idx):
    value = st.session_state.get(f"stars_{idx}")
    if value is not None:
        set_feedback(idx, value + 1)


def save_direction_widget(idx):
    choice = st.session_state.get(f"direction_{idx}")
    st.session_state.df.at[idx, "score_direction"] = choice if choice in ("up", "down") else ""
    st.session_state.dirty.add(idx)
    st.session_state.feedback_due = time.monotonic() + FEEDBACK_DEBOUNCE


def set_feedback(idx, value):
    state = st.session_state
    state.df.at[idx, "user_stars"] = int(value)
    if int(value) >= 3:
        state.df.at[idx, "score_direction"] = ""
    state.dirty.add(idx)
    # Debounce from the LAST click, including a click on another item.
    state.feedback_due = time.monotonic() + FEEDBACK_DEBOUNCE


@st.fragment(run_every="1s")
def feedback_autosave():
    state = st.session_state
    if not state.dirty or state.feedback_due is None:
        return
    remaining = state.feedback_due - time.monotonic()
    if remaining > 0:
        st.caption(f"Geri bildirimler {math.ceil(remaining)} sn sonra otomatik kaydedilecek.")
        return
    try:
        # Merge feedback only into the latest sheet snapshot to avoid overwriting
        # concurrent scoring or uploaded products with an old whole-DataFrame copy.
        read_sheet.clear()
        latest = read_sheet().copy()
        key_cols = ["market", "folder_date", "original_name", "deal_price", "unit_size", "source_page"]
        def key(r):
            return tuple("" if pd.isna(r[c]) else str(r[c]).strip().casefold() for c in key_cols)
        feedback_map = {key(state.df.loc[i]): (state.df.at[i, "user_stars"], state.df.at[i, "score_direction"])
                        for i in list(state.dirty) if i in state.df.index}
        for j, row in latest.iterrows():
            k = key(row)
            if k in feedback_map:
                latest.at[j, "user_stars"], latest.at[j, "score_direction"] = feedback_map[k]
        save_sheet(latest)
        try:
            persist_weights(latest)
        except Exception as weight_error:
            st.warning(f"Geri bildirim kaydedildi, ancak model_weights güncellenemedi: {weight_error}")
        state.dirty.clear()
        state.feedback_due = None
        # Keep the current UI state; refresh would discard in-progress state.
        st.toast("Yıldız değerlendirmeleri kaydedildi")
    except Exception as exc:
        state.feedback_due = time.monotonic() + FEEDBACK_DEBOUNCE
        st.warning(f"Otomatik kayıt tekrar denenecek: {exc}")


def score_dataframe_live(df, active, all_dates, only_unscored, selected_categories, task):
    out = df.copy()
    if all_dates:
        eligible = out.index.tolist()
    else:
        start, end = active-timedelta(days=14), active+timedelta(days=13)
        eligible = out.index[out["_date"].apply(lambda d: d is not None and start <= d <= end)].tolist()
    eligible = [i for i in eligible if out.at[i, "category"] in selected_categories]
    if not eligible:
        return out, {"ai": 0, "auto": 0, "failed": {}, "target": 0}
    # The full DataFrame is always comparison context; only targets are sent to AI.
    targets = [i for i in eligible if pd.isna(out.at[i, "priority_score"])] if only_unscored else eligible
    if not targets:
        return out, {"ai": 0, "auto": 0, "failed": {}, "target": 0}
    groups = [targets[i:i+SCORE_BATCH] for i in range(0, len(targets), SCORE_BATCH)]
    feedback = feedback_examples(out)
    weights = feedback_weights(out)
    def publish(**updates):
        with task["lock"]:
            task["status"].update(updates)
    skipped = {}
    for number, ids in enumerate(groups, 1):
        task["skip"].clear()
        attempt = 0
        while True:
            remaining = [i for i in ids if i not in skipped and i not in task["completed"]]
            if not remaining:
                break
            if task["skip"].is_set():
                for i in remaining:
                    skipped[i] = "Kullanıcı bu API grubunu atladı"
                break
            attempt += 1
            names = ", ".join(str(out.at[i, "product_name_tr"]) for i in remaining[:3])
            publish(group=number, total=len(groups), attempt=attempt, products=names,
                    error="", wait=0, done=number-1, skipped=len(skipped))
            lines = []
            for i in remaining:
                r = out.loc[i]
                up, unit = normalized_unit_price(r["deal_price"], r["unit_size"], r["price_per_kg_or_l"])
                size = str(r["unit_size"]).lower()
                small = bool(re.search(r"(?:^|\D)(?:\d{2}|1[0-5]\d)\s*(?:g|ml)\b", size)) and not re.search(r"\d\s*[x×]\s*", size)
                lines.append(f"ID {i} | {r['category']} | {r['market']} | {r['folder_date']} | {r['product_name_tr']} / {r['original_name']} | €{r['deal_price']:.2f} {r['unit_size']} | {unit_text(r)} | SUBTYPE: {subtype(r)} | DAIRY: {dairy_type(r)} | SMALL PACK: {small} | COMPARABLE OFFERS:\n{candidate_context(out,i)}")
            prompt = (PREFERENCES + "\nAI DECISION REVIEWS (1 star terrible AI judgment, 2 poor judgment, 3 acceptable judgment, 4 good judgment, 5 excellent judgment. These stars DO NOT rate product quality. If a rejected decision includes direction UP, score should increase; DOWN means decrease. Re-evaluate comparable offers, variant and price before deciding the magnitude):\n" + feedback +
                      "\nEvaluate each requested ID against the entire offer pool; same-category and mixed-meat equivalence requires judgment. Return every ID exactly once.\n\n" + "\n\n".join(lines))
            try:
                response = call_ai(SCORE_MODEL, [prompt], Scores, 8192, attempts=1)
                received = set()
                for score in response.scores:
                    if score.row_index in remaining and score.row_index not in received:
                        out.at[score.row_index, "priority_score"] = calibrate_score(score.priority_score, subtype(out.loc[score.row_index]), weights)
                        out.at[score.row_index, "score_reason_tr"] = score.score_reason_tr.strip()
                        received.add(score.row_index)
                        task["completed"].add(score.row_index)
                if len(received) != len(remaining):
                    raise ValueError(f"{len(remaining)-len(received)} ürün için yanıt eksik")
            except Exception as exc:
                error = f"{type(exc).__name__}: {str(exc)[:220]}"
                upper = error.upper()
                delay = min(60, 10*2**min(attempt-1,3)) if "429" in upper or "RESOURCE_EXHAUSTED" in upper else 5 if any(x in upper for x in ("503", "504", "TIMEOUT", "UNAVAILABLE")) else 2
                publish(error=error, wait=delay)
                task["skip"].wait(delay)
        publish(done=number, error="", wait=0, skipped=len(skipped))
    harmonize_comparable_scores(out, [i for i in targets if i in task["completed"]])
    return out, {"ai": len(task["completed"]), "auto": 0, "failed": skipped, "target": len(targets)}


def launch_score_task(job):
    all_dates, only_unscored, categories = job
    task = {"lock": threading.Lock(), "skip": threading.Event(), "finished": threading.Event(),
            "completed": set(), "result": None, "exception": None,
            "status": {"group":0,"total":0,"attempt":0,"products":"","error":"","wait":0,"done":0,"skipped":0}}
    snapshot = st.session_state.df.copy()
    day = st.session_state.day
    def run():
        try:
            task["result"] = score_dataframe_live(snapshot, day, all_dates, only_unscored, set(categories), task)
        except Exception as exc:
            task["exception"] = f"{type(exc).__name__}: {exc}"
        finally:
            task["finished"].set()
    threading.Thread(target=run, daemon=True, name="market-score").start()
    return task


@st.fragment(run_every="1s")
def score_monitor():
    task = st.session_state.score_active
    with task["lock"]:
        status = task["status"].copy()
    if not task["finished"].is_set():
        st.progress(status["done"]/max(1,status["total"]), text=f"API grubu {status['group']}/{status['total']} | Deneme {status['attempt']}")
        st.caption(status["products"])
        if status["error"]:
            st.warning(f"Son hata: {status['error']} | Tekrar: {status['wait']} sn")
        if st.button("⏭️ Bu grubu atla"):
            task["skip"].set()
        return
    if task["exception"]:
        st.error(task["exception"])
        if st.button("Kapat"):
            st.session_state.score_active = None
            st.rerun()
        return
    if not task.get("saved"):
        try:
            scored, report = task["result"]
            # Preserve feedback clicked while scoring was in flight.
            latest = read_sheet().copy()
            key_cols = ["market", "folder_date", "original_name", "deal_price", "unit_size", "source_page"]
            def key(r):
                return tuple("" if pd.isna(r[c]) else str(r[c]).strip().casefold() for c in key_cols)
            latest_feedback = {key(r): (r["user_stars"], r["score_direction"]) for _,r in latest.iterrows()}
            for i,r in scored.iterrows():
                if key(r) in latest_feedback:
                    scored.at[i,"user_stars"], scored.at[i,"score_direction"] = latest_feedback[key(r)]
            for i in st.session_state.dirty:
                if i in st.session_state.df.index and i in scored.index:
                    scored.at[i,"user_stars"] = st.session_state.df.at[i,"user_stars"]
                    scored.at[i,"score_direction"] = st.session_state.df.at[i,"score_direction"]
            save_sheet(scored)
            refresh()
            st.session_state.report = report
            task["saved"] = True
        except Exception as exc:
            st.error(f"Google Sheets kaydedilemedi: {exc}")
            return
    report = task["result"][1]
    st.success(f"{report['ai']} ürün puanlandı, {len(report['failed'])} ürün atlandı.")
    if st.button("Kapat", type="primary"):
        st.session_state.score_active = None
        st.rerun()


@st.dialog("Puanlama Devam Ediyor", dismissible=False)
def scoring_dialog():
    if st.session_state.score_job and not st.session_state.score_active:
        st.session_state.score_active = launch_score_task(st.session_state.score_job)
        st.session_state.score_job = None
    score_monitor()


@st.dialog("Puanlamayı Başlat")
def score_dialog():
    scoring_mode = st.radio("Ürünler", ["Tümünü yeniden puanla", "Sadece puanlanmamışlar"], horizontal=True)
    only_unscored = scoring_mode == "Sadece puanlanmamışlar"
    scope = st.radio("Tarih kapsamı", ["Aktif pencere (±2 hafta)", "Tüm broşürler"], horizontal=True)
    selected = st.pills("Ürün türleri", CATEGORIES[1:], default=CATEGORIES[1:], selection_mode="multi")
    selected = set(selected or [])
    all_dates = scope == "Tüm broşürler"
    df = st.session_state.df
    subset = df if all_dates else df[df["_date"].apply(lambda d: d is not None and st.session_state.day-timedelta(days=14) <= d <= st.session_state.day+timedelta(days=13))]
    subset = subset[subset["category"].isin(selected)]
    targets = subset[subset["priority_score"].isna()] if only_unscored else subset
    st.info(f"{len(targets)} ürün puanlanacak. Karşılaştırma için tüm kayıtlar kullanılacak.")
    if st.button("Onayla ve Puanla", type="primary", disabled=targets.empty or not selected):
        st.session_state.score_job = (all_dates, only_unscored, selected)
        st.rerun()


@st.dialog("Broşür Yükle (PDF)")
def upload_dialog():
    uploaded = st.file_uploader("PDF broşürü", type=["pdf"], key="pdf_upload")
    if uploaded is None:
        if st.session_state.upload_stage == 1 and st.session_state.get("upload_pdf"):
            pdf = st.session_state.upload_pdf
        else:
            st.session_state.upload_stage = 0
            return
    else:
        pdf = uploaded.getvalue()
        st.session_state.upload_pdf = pdf
    file_hash = hashlib.sha256(pdf).hexdigest()[:16]
    if st.session_state.upload_hash != file_hash:
        st.session_state.upload_hash = file_hash
        st.session_state.upload_stage = 0
    if st.session_state.upload_stage == 0:
        if st.button("1. Market ve Tarihi Bul", type="primary"):
            try:
                with st.spinner("Kapak analiz ediliyor..."):
                    info = detect_meta(pdf, sorted(st.session_state.df["market"].unique()))
                st.session_state.upload_info = info
                st.session_state.upload_stage = 1
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
        return
    market, dt, pages = st.session_state.upload_info
    st.caption(f"{pages} sayfa; son {SKIP_LAST_PAGES} sayfa atlanacak.")
    with st.form("confirm_upload"):
        market_input = st.text_input("Market", value=market)
        date_input = st.date_input("Broşür başlangıcı", value=dt, format="DD-MM-YYYY")
        final_market = market_name(market_input)
        duplicate = not st.session_state.df[(st.session_state.df["market"]==final_market) & (st.session_state.df["folder_date"]==dmy(date_input))].empty
        mode = st.radio("Bu broşür zaten mevcut", ["Mevcut broşürü değiştir", "Yeni ürünleri ekle"]) if duplicate else "Yeni ürünleri ekle"
        submitted = st.form_submit_button("2. Ürünleri Çıkar ve Kaydet", type="primary")
    if submitted:
        st.session_state.upload_job = (pdf, final_market, date_input, mode)
        st.session_state.upload_stage = 2
        st.rerun()


@st.dialog("Broşür İşleniyor", dismissible=False)
def processing_dialog():
    pdf, market, dt, mode = st.session_state.upload_job
    progress = st.progress(0, text="PDF okunuyor...")
    try:
        extracted, failures = extract_pdf(pdf, progress)
        if not extracted:
            st.error("Ürün çıkarılamadı. " + "; ".join(failures[:3]))
            if st.button("Kapat"):
                st.session_state.upload_job = None
                st.session_state.upload_stage = 1
                st.rerun()
            return
        rows = pd.DataFrame([{**x,"market":market,"folder_date":dmy(dt),"priority_score":None,"score_reason_tr":"","user_stars":None,"score_direction":""} for x in extracted])
        keys = ["market","folder_date","original_name","unit_size","deal_price"]
        rows = rows.drop_duplicates(subset=keys)
        base = st.session_state.df[COLS].copy()
        if mode == "Mevcut broşürü değiştir":
            base = base[~((base["market"]==market)&(base["folder_date"]==dmy(dt)))]
        else:
            existing = set(tuple(str(v).strip().casefold() for v in vals) for vals in base[keys].itertuples(index=False,name=None))
            rows = rows[[tuple(str(v).strip().casefold() for v in vals) not in existing for vals in rows[keys].itertuples(index=False,name=None)]]
        save_sheet(pd.concat([base,rows],ignore_index=True), allow_delete=(mode == "Mevcut broşürü değiştir"))
        refresh()
        st.session_state.day = dt
        st.session_state.date_manually_selected = True
        st.session_state.upload_job = None
        st.session_state.upload_stage = 0
        st.session_state.toast = f"{len(rows)} ürün kaydedildi. {len(failures)} sayfa hatası."
        st.rerun()
    except Exception as exc:
        st.error(str(exc))
        if st.button("Kapat"):
            st.session_state.upload_job = None
            st.session_state.upload_stage = 1
            st.rerun()


def initialize_spreadsheet(reset=False):
    """Create required worksheets, optionally clear their data after explicit consent."""
    import gspread
    from google.oauth2.service_account import Credentials
    cfg = dict(st.secrets["connections"]["gsheets"])
    url = cfg["spreadsheet"]
    credentials = dict(cfg.get("credentials", cfg))
    credentials = {k: v for k, v in credentials.items() if k != "spreadsheet"}
    scopes = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
    client = gspread.authorize(Credentials.from_service_account_info(credentials, scopes=scopes))
    book = client.open_by_url(url)
    specs = {"deals": COLS, "model_weights": ["subtype", "samples", "confidence", "delta"]}
    for name, headers in specs.items():
        try:
            ws = book.worksheet(name)
        except gspread.WorksheetNotFound:
            ws = book.add_worksheet(title=name, rows=1000, cols=max(15, len(headers)))
        if reset:
            ws.clear()
        existing = ws.row_values(1)
        if reset or not existing:
            ws.update(range_name="A1", values=[headers])
        elif existing != headers:
            # Preserve data, append any missing columns without reordering.
            missing = [c for c in headers if c not in existing]
            if missing:
                ws.update(range_name=f"{gspread.utils.rowcol_to_a1(1, len(existing)+1)}", values=[missing])
    read_sheet.clear()
    return True


@st.dialog("Broşür Yönetimi & Kurallar")
def manage_dialog():
    a,b,c = st.tabs(["Broşürler","Kurallar","Sheets Kurulumu"])
    with a:
        if st.button("Google Sheets'ten Yenile"):
            refresh(); st.rerun()
        df = st.session_state.df
        if not df.empty:
            summary = df.groupby(["market","folder_date"],as_index=False).agg(Ürün=("deal_price","size"))
            st.dataframe(summary,hide_index=True,use_container_width=True)
            choice = st.selectbox("Silinecek broşür",[f"{r.market} | {r.folder_date}" for r in summary.itertuples()])
            if st.checkbox("Kalıcı olarak sil") and st.button("Broşürü Sil"):
                market, dt = choice.split(" | ",1)
                save_sheet(df[~((df["market"]==market)&(df["folder_date"]==dt))], allow_delete=True);refresh();st.rerun()
    with b:
        st.markdown("**Puanlama:** 1–5 yıldız ürünün değil, AI kararının kalitesini belirtir. 3 yıldız normaldir. 1–2 yıldızda puanın artması mı azalması mı gerektiği ayrıca sorulur.")
        st.markdown("**Otomatik kayıt:** Son yıldız değişiminden 10 saniye sonra.")
        st.markdown("**PDF:** Son dört sayfa atlanır; fiyat türü belirlenemeyen ilanlar atlanır.")
        st.markdown("**Birim fiyat:** Belirsiz gramajlardan tahmin üretilmez. Sade süt/yoğurt ile tatlı ürünler ayrılır.")
        st.code(PREFERENCES,language="text")
        st.code(EXTRACT_PROMPT,language="text")


    with c:
        st.write("Eksik çalışma sayfalarını ve sütunları oluşturur. Mevcut verileri silmez.")
        if st.button("Sheets yapısını hazırla", key="setup_sheets"):
            try:
                initialize_spreadsheet(False)
                st.success("deals ve model_weights yapısı hazır.")
            except Exception as exc:
                st.error(f"Kurulum başarısız: {exc}")
        st.info("Güvenlik nedeniyle toplu veri sıfırlama uygulamadan kaldırıldı.")


def image_category_terms(original, turkish):
    text = (str(original) + " " + str(turkish)).casefold()
    groups = [
        (r"cola|kola", ["cola", "kola", "soft drink", "frisdrank", "soda"]),
        (r"banana|bananen|muz", ["banana", "bananen", "banane", "bananas"]),
        (r"melk|milk|süt|karnemelk", ["melk", "milk", "süt", "karnemelk"]),
        (r"pindakaas|peanut|fıstık ezmesi", ["pindakaas", "peanut butter", "fıstık ezmesi"]),
        (r"yoghurt|joghurt|yoğurt", ["yoghurt", "yogurt", "yoğurt"]),
        (r"gehakt|kıyma|hackfleisch", ["gehakt", "kıyma", "hackfleisch"]),
        (r"kaas|peynir|cheese", ["kaas", "peynir", "cheese"]),
        (r"chocolade|çikolata", ["chocolade", "chocolate", "çikolata"]),
        (r"wraps?|lavaş|lavash|tortilla", ["wrap", "wraps", "tortilla", "lavash"]),
        (r"brood|ekmek|bread", ["brood", "bread", "ekmek"]),
    ]
    for pattern, terms in groups:
        if re.search(pattern, text):
            return terms
    # Fallback: only content words from the FULL original name, not the first word.
    return [w for w in re.findall(r"[\wÀ-ÿ]+", str(original).casefold()) if len(w)>3][-3:]


def select_product_image(candidates, original, turkish):
    """Require product words in the image title, not generic words like HIGH."""
    ignore = {"high", "low", "bio", "fresh", "new", "the", "and", "with", "of", "de", "van", "het", "100", "0"}
    words = [w for w in re.findall(r"[\wÀ-ÿ]+", str(original).casefold())
             if len(w) >= 4 and w not in ignore]
    terms = image_category_terms(original, turkish)
    for item in candidates:
        title = str(item.get("t") or "").casefold()
        url = str(item.get("turl") or item.get("murl") or "")
        hits = sum(w in title for w in words)
        if url.startswith("https://") and hits >= 1 and any(t in title for t in terms):
            return url
    return None



# One background worker per app process. Never use Streamlit APIs in this worker.
@st.cache_resource
def photo_service_bing_v5():
    return {"pool": ThreadPoolExecutor(max_workers=2, thread_name_prefix="bing-photo"),
            "lock": threading.Lock(), "jobs": {}, "results": {},
            "next_request": 0.0, "blocked_until": 0.0}


def bing_photo(name):
    """Read Bing's public image-result cards; report useful diagnostics on failure."""
    from html.parser import HTMLParser
    class Cards(HTMLParser):
        def __init__(self):
            super().__init__(); self.items = []
        def handle_starttag(self, tag, attrs):
            if tag != "a": return
            d = dict(attrs)
            if "iusc" in d.get("class", "").split() and "m" in d:
                try: self.items.append(json.loads(html.unescape(d["m"])))
                except (ValueError, TypeError): pass
    link = "https://www.bing.com/images/search?" + urllib.parse.urlencode({"q": name})
    endpoint = "https://www.bing.com/images/async?" + urllib.parse.urlencode({"q": name, "first": 1, "count": 20, "async": 1})
    req = urllib.request.Request(endpoint, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "nl-NL,nl;q=0.9,en;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=7) as response:
            body = response.read(900000).decode("utf-8", "replace")
            status = response.status
            content_type = response.headers.get("Content-Type", "")
        parser = Cards(); parser.feed(body)
        # Validate actual image bytes. A valid search URL may be blocked by its CDN.
        failures = []
        from io import BytesIO
        from PIL import Image
        for item in parser.items[:3]:
            for url in (item.get("turl"), item.get("murl")):
                if not isinstance(url, str) or not url.startswith("https://"):
                    continue
                try:
                    img_req = urllib.request.Request(url, headers={
                        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
                        "Referer": "https://www.bing.com/"})
                    with urllib.request.urlopen(img_req, timeout=3) as image_response:
                        content = image_response.read(1800000)
                    image = Image.open(BytesIO(content))
                    image.verify()
                    if len(content) > 1000:
                        return (content, link, "Bing Images")
                except Exception as exc:
                    failures.append(f"{type(exc).__name__}: {str(exc)[:45]}")
        if parser.items:
            return (None, link, f"Bing {len(parser.items)} sonuç buldu ancak resimler indirilemedi: {'; '.join(failures[:3])}")
        excerpt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))[:170]
        return (None, link, f"Bing HTTP {status}; {content_type}; kart={len(parser.items)}; HTML={len(body)}; yanıt: {excerpt}")
    except urllib.error.HTTPError as exc:
        snippet = re.sub(r"\s+", " ", exc.read(350).decode("utf-8", "replace"))[:170]
        return (None, link, f"Bing HTTP {exc.code}; yanıt: {snippet}")
    except Exception as exc:
        return (None, link, f"Bing {type(exc).__name__}: {str(exc)[:160]}")


def photo_job(name, service):
    with service["lock"]:
        wait = max(0.0, service["next_request"] - time.monotonic())
        service["next_request"] = time.monotonic() + wait + 3.0
    if wait: time.sleep(wait)
    return bing_photo(name)


def bing_link(name):
    return "https://www.bing.com/images/search?" + urllib.parse.urlencode({"q": name})


@st.fragment(run_every="1s")
def photo_panel(name):
    service = photo_service_bing_v5()
    with service["lock"]:
        result = service["results"].get(name)
        future = service["jobs"].get(name)
        blocked = max(0, int(service["blocked_until"] - time.monotonic()))
        if future is not None and future.done():
            try:
                result = future.result()
            except Exception as exc:
                result = (None, bing_link(name), f"Arka plan hatası: {type(exc).__name__}")
            service["results"][name] = result
            del service["jobs"][name]
            future = None
        if result is None and future is None and not blocked:
            future = service["pool"].submit(photo_job, name, service)
            service["jobs"][name] = future
    if result is not None and result[0]:
        st.image(result[0], width=220)
        st.caption(f"[Arama kaynağı: {result[2]}]({result[1]}) · Temsili ürün fotoğrafı")
    elif future is not None:
        st.caption("🖼️ Görsel arka planda aranıyor. Diğer işlemleri kullanabilirsiniz.")
    else:
        if result is not None:
            st.caption(f"Görsel alınamadı: {result[2]} · [Bing'de aç]({result[1]})")
        if blocked:
            st.caption(f"Arama motoru geçici engeli: yaklaşık {blocked} saniye sonra tekrar deneyin.")
        elif st.button("🔄 Tekrar dene", key="retry_" + hashlib.sha256(name.encode()).hexdigest()[:20]):
            with service["lock"]:
                service["results"].pop(name, None)
            st.rerun(scope="fragment")



def render_rows(view):
    if view.empty:
        st.info("Bu filtrede ürün yok.")
        return
    limit = len(view) if st.session_state.show_all else 60
    for i,r in view.iloc[:limit].iterrows():
        with st.container(border=True):
            score = f"{int(r['priority_score'])}/10" if pd.notna(r["priority_score"]) else "—"
            up = unit_text(r)
            is_unit_only = (not str(r["unit_size"]).strip() and up and abs(float(r["deal_price"])-float(normalized_unit_price(r["deal_price"],"",r["price_per_kg_or_l"])[0] or 0)) < .01)
            price_label = f"**{up}**" if is_unit_only else f"**€{r['deal_price']:.2f}** {r['unit_size']}" + (f" ({up})" if up else "")
            open_key = "deal_open_" + hashlib.sha256(f"{i}|{r['original_name']}|{r['market']}".encode("utf-8")).hexdigest()[:20]
            is_open = st.session_state.get(open_key, False)
            if st.button(f"{score} | {r['product_name_tr']} | {price_label}",
                         key="toggle_" + open_key, use_container_width=True, type="tertiary"):
                is_open = not is_open
                st.session_state[open_key] = is_open
            if is_open:
                search = quote_plus(str(r["original_name"]))
                link = f"https://www.bing.com/images/search?q={search}"
                values = [f'<a href="{html.escape(link,quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(str(r["original_name"]))} ↗ Görseller</a>',html.escape(str(r["market"])),html.escape(str(r["folder_date"])),html.escape(str(r["category"]))]
                page = pd.to_numeric(r.get("source_page"),errors="coerce")
                if pd.notna(page) and page >= 1:
                    values.append(f"📄 Sayfa {int(page)}")
                st.html('<div class="deal-info-badges">'+''.join(f'<span class="deal-info-badge">{v}</span>' for v in values)+'</div>')
                stars = int(r["user_stars"]) if pd.notna(r["user_stars"]) else 3
                if f"stars_{i}" not in st.session_state:
                    st.session_state[f"stars_{i}"] = stars - 1
                st.feedback("stars", key=f"stars_{i}", on_change=save_star_widget, args=(i,))
                selected_stars = st.session_state.get(f"stars_{i}")
                if selected_stars is not None and selected_stars <= 1:
                    direction = str(st.session_state.df.at[i, "score_direction"])
                    st.selectbox("Puan hangi yönde yanlış?", ["up", "down"],
                                 index=["up", "down"].index(direction) if direction in ("up", "down") else None,
                                 placeholder="Artmalı / Azalmalı", key=f"direction_{i}",
                                 format_func=lambda x: "⬆️ Artmalı" if x == "up" else "⬇️ Azalmalı",
                                 on_change=save_direction_widget, args=(i,))
                if str(r["score_reason_tr"]).strip():
                    st.info(str(r["score_reason_tr"]))
                else:
                    st.caption("Henüz puanlanmadı")
                photo_panel(str(r["original_name"]))
    if len(view)>limit and st.button(f"Tümünü Göster (+{len(view)-limit})"):
        st.session_state.show_all=True;st.rerun()


df = st.session_state.df
left,right = st.columns([1,1],vertical_alignment="center")
with left:
    selected = st.selectbox("Market",[ALL]+sorted(df["market"].dropna().unique().tolist()),label_visibility="collapsed")
with right:
    nav = df if selected==ALL else df[df["market"]==selected]
    dates = sorted(nav["_date"].dropna().unique().tolist())
    prev = [d for d in dates if d<st.session_state.day]
    nxt = [d for d in dates if d>st.session_state.day]
    st.markdown('<span id="date-row-marker" style="display:none"></span>', unsafe_allow_html=True)
    p,c,n = st.columns([1,2.8,1],vertical_alignment="center",gap="small")
    with p:
        if st.button("◀",disabled=not prev):
            st.session_state.day=prev[-1];st.session_state.date_manually_selected=True;st.session_state.show_all=False;st.rerun()
    with c:
        _,active = active_view(df,selected,st.session_state.day)
        color = "#16a34a" if active else "#dc2626"
        st.html(f'<div class="date-pill">{dmy(st.session_state.day)} <span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:{color};margin-left:6px"></span></div>')
    with n:
        if st.button("▶",disabled=not nxt):
            st.session_state.day=nxt[0];st.session_state.date_manually_selected=True;st.session_state.show_all=False;st.rerun()

view,active = active_view(df,selected,st.session_state.day)
if not active:
    st.info("Bu tarihte aktif broşür yok. Tarih oklarını kullanın veya PDF yükleyin.")
if not view.empty:
    a,b = st.columns([4,1.55],vertical_alignment="center")
    with a:
        query=st.text_input("Ürün Ara",placeholder="🔍 Ürün ara...",label_visibility="collapsed").strip().lower()
    with b:
        sort_mode=st.selectbox("Sırala",["Önemlilik ↓","Fiyat ↑","Fiyat ↓","Birim fiyat ↑","Birim fiyat ↓","En yeni","İsim A-Z"],label_visibility="collapsed")
    category=st.pills("Kategori",CATEGORIES,default="Tümü",label_visibility="collapsed")
    if category!="Tümü":
        view=view[view["category"]==category]
    if query:
        mask=pd.Series(False,index=view.index)
        for col in ("product_name_tr","original_name","market","score_reason_tr"):
            mask |= view[col].str.lower().str.contains(query,regex=False,na=False)
        view=view[mask]
    if sort_mode=="Önemlilik ↓":
        view=view.sort_values(["priority_score","deal_price"],ascending=[False,True],na_position="last")
    elif sort_mode=="Fiyat ↑":
        view=view.sort_values("deal_price",ascending=True)
    elif sort_mode=="Fiyat ↓":
        view=view.sort_values("deal_price",ascending=False)
    elif sort_mode.startswith("Birim fiyat"):
        view=view.copy()
        view["_sort_price"]=[normalized_unit_price(r.deal_price,r.unit_size,r.price_per_kg_or_l)[0] for r in view.itertuples()]
        view=view.sort_values("_sort_price",ascending=sort_mode.endswith("↑"),na_position="last")
    elif sort_mode=="En yeni":
        view=view.sort_values("_date",ascending=False)
    else:
        view=view.sort_values("product_name_tr",key=lambda s:s.str.casefold())
    render_rows(view)

# Floating action buttons, anchored to the viewport's bottom-left.
# Keys provide stable CSS hooks without affecting other buttons.
if st.button("📤", key="action_upload", help="Broşür yükle"):
    upload_dialog()
if st.button("✨", key="action_score", help="Puanla", disabled=df.empty):
    score_dialog()
if st.button("⚙️", key="action_manage", help="Yönetim"):
    manage_dialog()

feedback_autosave()
if st.session_state.upload_stage == 1 and not st.session_state.upload_job:
    upload_dialog()
if st.session_state.upload_job and st.session_state.upload_stage==2:
    processing_dialog()
elif st.session_state.score_job or st.session_state.score_active:
    scoring_dialog()
