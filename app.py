"""Market Indirimleri - Streamlit / Google Sheets / Gemini.
Run: streamlit run market_indirimleri.py
"""
import hashlib
import html
import math
import random
import re
import time
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Optional, Literal

import fitz
import pandas as pd
import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from streamlit_gsheets import GSheetsConnection

st.set_page_config(page_title="Market İndirimleri", page_icon="🛒", layout="wide", initial_sidebar_state="collapsed")
LITE = "gemini-3.1-flash-lite"
STRONG = LITE  # Scoring also uses Flash-Lite
CATEGORIES = ["Tümü", "Et ve Balık", "Meyve ve Sebze", "Süt Ürünleri ve Peynir", "Atıştırmalık ve İçecek", "Diğer Gıda", "Diğer"]
COLS = ["market", "folder_date", "product_name_tr", "original_name", "category", "deal_price", "unit_size", "price_per_kg_or_l", "priority_score", "score_reason_tr", "is_liked", "source_page"]
MIN_PRICE = 0.10
PARSE_WORKERS = 4
SKIP_LAST_PAGES = 4  # Promotional/advertisement pages at the end of each flyer.
SCORE_WORKERS = 1
SCORE_BATCH = 12
MAX_ATTEMPTS = 3
ALL = "Tüm Marketler"

st.markdown("""<style>
/* Original neutral Streamlit theme and charcoal glass action bar. */
header[data-testid="stHeader"],div[data-testid="stToolbar"],.stDeployButton,#MainMenu,footer{display:none!important}
.block-container{max-width:960px!important;padding:.7rem .75rem 145px!important;margin:auto!important}
/* Structural markers are invisible and have no vertical footprint. */
div[data-testid="stElementContainer"]:has(span.layout-marker){display:none!important;height:0!important;min-height:0!important;margin:0!important;padding:0!important}
/* Top row, date controls */
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker){display:flex!important;flex-flow:row nowrap!important;align-items:center!important;gap:8px!important;margin-bottom:.45rem!important}
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker)>div:first-child{flex:1 1 auto!important;min-width:0!important;max-width:380px!important}
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker)>div:last-child{flex:1 1 auto!important;min-width:0!important;display:flex!important;justify-content:flex-end!important;align-items:center!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)){display:flex!important;flex-flow:row nowrap!important;align-items:center!important;justify-content:flex-end!important;gap:4px!important;height:38px!important;width:max-content!important;margin-left:auto!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker))>div{flex:0 0 auto!important;width:auto!important;min-width:0!important;align-self:center!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) div[data-testid="stVerticalBlock"]{gap:0!important;align-items:center!important;justify-content:center!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) button{width:34px!important;height:38px!important;min-height:38px!important;padding:0!important;border-radius:10px!important}
.date-pill{font-weight:600;font-size:.82rem;white-space:nowrap;height:38px;display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:0 10px;border-radius:10px;background:rgba(128,128,128,.12);border:1px solid rgba(128,128,128,.2)}
.status-dot{display:inline-block;width:9px;height:9px;border-radius:50%;flex-shrink:0}
/* Product rows: align card summary and heart on a 44px track. */
div[data-testid="stHorizontalBlock"]:has(#deal-row-marker){display:flex!important;flex-flow:row nowrap!important;align-items:flex-start!important;gap:6px!important;width:100%!important;margin-bottom:.18rem!important}
div[data-testid="stHorizontalBlock"]:has(#deal-row-marker)>div:first-child{flex:1 1 0!important;min-width:0!important}
div[data-testid="stHorizontalBlock"]:has(#deal-row-marker)>div:last-child{flex:0 0 44px!important;width:44px!important;min-width:44px!important}
div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) div[data-testid="stVerticalBlock"]{gap:0!important}
div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) details{border-radius:12px!important;border:1px solid rgba(128,128,128,.22)!important;background:rgba(128,128,128,.05)!important;overflow:hidden!important}
div[data-testid="stHorizontalBlock"]:has(#deal-row-marker) details summary{min-height:44px!important;box-sizing:border-box!important;display:flex!important;align-items:center!important;padding:.55rem .7rem!important;font-size:.91rem!important;line-height:1.32!important}
div[data-testid="stHorizontalBlock"]:has(#deal-row-marker)>div:last-child button{width:44px!important;height:44px!important;min-height:44px!important;padding:0!important;margin:0!important;border-radius:12px!important;border:1px solid rgba(128,128,128,.18)!important;background:rgba(128,128,128,.05)!important;font-size:1.12rem!important;display:flex!important;align-items:center!important;justify-content:center!important}
div[data-testid="stHorizontalBlock"]:has(#deal-row-marker)>div:last-child div[data-testid="stButton"]{margin:0!important;padding:0!important}
.deal-meta-row{display:flex;flex-wrap:wrap;gap:6px;margin:2px 0 8px;font-size:.78rem}
.deal-tag{padding:2px 8px;border-radius:999px;background:rgba(128,128,128,.14);font-weight:500}
.deal-tag.unit{background:rgba(52,152,219,.16);font-weight:600}
.deal-orig{font-size:.8rem;opacity:.72;margin-bottom:4px}
div[data-testid="stPills"] button{border-radius:999px!important;font-size:.78rem!important}
/* The original dark floating glass pill, with exact button alignment. */
div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker){position:fixed!important;bottom:calc(64px + env(safe-area-inset-bottom,0px))!important;right:14px!important;z-index:999999!important;display:flex!important;flex-flow:row nowrap!important;align-items:center!important;justify-content:center!important;width:max-content!important;max-width:calc(100vw - 28px)!important;height:54px!important;min-height:54px!important;box-sizing:border-box!important;background:rgba(24,24,30,.90)!important;backdrop-filter:blur(12px)!important;-webkit-backdrop-filter:blur(12px)!important;border:1px solid rgba(255,255,255,.14)!important;padding:0 7px!important;margin:0!important;border-radius:999px!important;box-shadow:0 8px 24px rgba(0,0,0,.42)!important;gap:5px!important}
div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker)>div{flex:0 0 42px!important;width:42px!important;min-width:42px!important;height:42px!important;min-height:42px!important;padding:0!important;margin:0!important;display:flex!important;align-items:center!important;justify-content:center!important}
div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) div[data-testid="stVerticalBlock"]{gap:0!important;width:42px!important;height:42px!important;min-height:42px!important;align-items:center!important;justify-content:center!important}
div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) div[data-testid="stButton"]{width:42px!important;height:42px!important;min-height:42px!important;margin:0!important;padding:0!important}
div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) button{width:42px!important;height:42px!important;min-height:42px!important;border-radius:999px!important;padding:0!important;margin:0!important;border:0!important;background:rgba(255,255,255,.08)!important;color:white!important;line-height:1!important;font-size:1.15rem!important;display:flex!important;align-items:center!important;justify-content:center!important}
div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) button:hover{background:rgba(255,255,255,.18)!important}
div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker) button[kind="primary"]{background:#2ecc71!important;color:#111!important}
@media(min-width:768px){.block-container{padding-top:1.1rem!important;padding-bottom:150px!important}div[data-testid="stHorizontalBlock"]:has(#floating-bar-marker){bottom:84px!important;right:28px!important}}
@media(max-width:600px){.block-container{padding-left:.55rem!important;padding-right:.55rem!important}}

/* DATE FIX: keep right navigation flush with content edge at all widths. */
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker){width:100%!important;justify-content:space-between!important}
div[data-testid="stHorizontalBlock"]:has(#top-bar-marker)>div:last-child{margin-left:auto!important;max-width:max-content!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) {margin-left:auto!important;gap:4px!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) div[data-testid="stElementContainer"]:has(.date-pill){display:flex!important;align-items:center!important;justify-content:center!important;height:38px!important;margin:0!important;padding:0!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) div[data-testid="stMarkdownContainer"] p{margin:0!important}

/* DATE: all three controls share the same 38px baseline; no Markdown paragraph margin. */
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) {height:38px!important;min-height:38px!important;align-items:center!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) > div {height:38px!important;min-height:38px!important;align-self:center!important;display:flex!important;align-items:center!important;justify-content:center!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) div[data-testid="stVerticalBlock"] {height:38px!important;min-height:38px!important;gap:0!important;justify-content:center!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) div[data-testid="stElementContainer"]:has(.date-pill) {height:38px!important;min-height:38px!important;margin:0!important;padding:0!important;display:flex!important;align-items:center!important}
div[data-testid="stHorizontalBlock"]:has(#date-row-marker):not(:has(#top-bar-marker)) .date-pill {height:38px!important;min-height:38px!important;margin:0!important;vertical-align:middle!important}
.deal-info-badges{display:flex;flex-wrap:wrap;align-items:center;gap:7px;margin:6px 0 12px;line-height:1.5;clear:both}
.deal-info-badge{display:inline-flex;align-items:center;max-width:100%;overflow-wrap:anywhere;padding:4px 10px;border-radius:999px;background:rgba(128,128,128,.14);border:1px solid rgba(128,128,128,.23);font-size:.77rem;line-height:1.5;white-space:normal}
</style>""", unsafe_allow_html=True)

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


def norm_category(s):
    s = str(s).strip().lower()
    for c in CATEGORIES[1:]:
        if s == c.lower():
            return c
    for term, category in [("meat", "Et ve Balık"), ("balık", "Et ve Balık"), ("et", "Et ve Balık"), ("meyve", "Meyve ve Sebze"), ("sebze", "Meyve ve Sebze"), ("dairy", "Süt Ürünleri ve Peynir"), ("peynir", "Süt Ürünleri ve Peynir"), ("süt", "Süt Ürünleri ve Peynir"), ("snack", "Atıştırmalık ve İçecek"), ("içecek", "Atıştırmalık ve İçecek"), ("gıda", "Diğer Gıda"), ("diğer", "Diğer")]:
        if s == term or re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", s):
            return category
    return "Diğer Gıda"


def market_name(s):
    s = re.sub(r"\s+", " ", str(s)).strip()
    m = re.match(r"(?i)^(lidl|aldi|albert heijn|ah|jumbo|plus|dirk|edeka|rewe|kaufland|netto|penny)(?:\s+(NL|DE|BE))?$", s)
    if not m:
        return s or "Bilinmeyen Market"
    brand = {"ah": "Albert Heijn"}.get(m.group(1).lower(), m.group(1).title())
    country = (m.group(2) or ("DE" if brand.lower() in ("edeka", "rewe", "kaufland", "netto", "penny") else "NL")).upper()
    return f"{brand} {country}"


def price_number(s):
    s = str(s).replace("€", "").replace(" ", "").strip()
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    else:
        s = s.replace(",", ".")
    try:
        n = float(s)
        return n if math.isfinite(n) and n > 0 else None
    except ValueError:
        return None


def normalized_unit_price(deal_price, unit_size, printed):
    """Return (EUR per kg/L, unit). Printed per-unit price takes precedence."""
    unit_re = r"kg|kilo|g|gr|liter|litre|ltr|ml|cl|dl|l"
    p = str(printed).lower().replace(" ", "")
    m = re.search(rf"(?:€)?(\d+(?:[.,]\d+)?)(?:€)?(?:/|per)(\d+(?:[.,]\d+)?)?({unit_re})\b", p)
    if m:
        v, q, u = price_number(m.group(1)), price_number(m.group(2)) if m.group(2) else 1, m.group(3)
        if v and q:
            factor = 1000 if u in ("g", "gr", "ml") else 100 if u == "cl" else 10 if u == "dl" else 1
            return round(v / q * factor, 2), ("kg" if u in ("kg", "kilo", "g", "gr") else "L")
    s = str(unit_size).lower()
    if re.search(r"(?:kg|g|ml|cl|l)\s*[-–]\s*\d", s):
        return None, ""
    # Parenthesized total, e.g. 4x125g (500g).
    m = re.search(rf"\((\d+(?:[.,]\d+)?)\s*({unit_re})\)", s)
    multiplier = 1
    if not m:
        m = re.search(rf"(?:(\d+)\s*[x×*]\s*)?(\d+(?:[.,]\d+)?)\s*({unit_re})\b", s)
        if not m:
            return None, ""
        multiplier = int(m.group(1) or 1)
        qty, unit = price_number(m.group(2)), m.group(3)
    else:
        qty, unit = price_number(m.group(1)), m.group(2)
    if not qty or multiplier < 1:
        return None, ""
    factor = 1000 if unit in ("g", "gr", "ml") else 100 if unit == "cl" else 10 if unit == "dl" else 1
    value = round(float(deal_price) * factor / (qty * multiplier), 2)
    if not 0.02 <= value <= 250:
        return None, ""
    return value, ("kg" if unit in ("kg", "kilo", "g", "gr") else "L")


def unit_text(row):
    v, u = normalized_unit_price(row["deal_price"], row["unit_size"], row["price_per_kg_or_l"])
    return f"€{v:.2f}/{u}" if v is not None else ""


@st.cache_resource
def gsheets():
    return st.connection("gsheets", type=GSheetsConnection)

@st.cache_resource
def gemini():
    return genai.Client(api_key=st.secrets["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=45000))

@st.cache_data(ttl=300, show_spinner=False)
def read_sheet():
    raw = gsheets().read(worksheet="deals", ttl=0)
    if raw is None:
        raw = pd.DataFrame(columns=COLS)
    for c in COLS:
        if c not in raw:
            raw[c] = ""
    df = raw[COLS].copy()
    for c in ("deal_price", "priority_score"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in ("market", "folder_date", "product_name_tr", "original_name", "category", "unit_size", "price_per_kg_or_l", "score_reason_tr"):
        df[c] = df[c].fillna("").astype(str).str.strip().replace({"nan": "", "None": ""})
    # Old rows have no page provenance. Never invent a page number.
    df["source_page"] = pd.to_numeric(df["source_page"], errors="coerce")
    df.loc[~df["source_page"].ge(1), "source_page"] = float("nan")
    df["is_liked"] = df["is_liked"].astype(str).str.lower().isin(["true", "1", "1.0", "yes"])
    df["category"] = df["category"].map(norm_category)
    df = df[df["deal_price"].ge(MIN_PRICE)].reset_index(drop=True)
    df["_date"] = df["folder_date"].map(parse_date)
    for idx, row in df.iterrows():
        rule_reason = auto_filter(row)
        if rule_reason and pd.notna(row["priority_score"]) and row["priority_score"] > 5:
            df.at[idx, "priority_score"] = 5.0
            df.at[idx, "score_reason_tr"] = rule_reason
    return df


def save_sheet(df):
    out = df[COLS].copy()
    out = out[pd.to_numeric(out["deal_price"], errors="coerce").ge(MIN_PRICE)]
    out["priority_score"] = pd.to_numeric(out["priority_score"], errors="coerce").apply(lambda x: int(x) if pd.notna(x) else "")
    gsheets().update(worksheet="deals", data=out)
    read_sheet.clear()


def refresh():
    st.session_state.df = read_sheet().copy()
    st.session_state.dirty = set()


def call_ai(model, contents, schema, max_tokens=8192, attempts=None):
    last = None
    attempt_limit = MAX_ATTEMPTS if attempts is None else attempts
    for attempt in range(attempt_limit):
        try:
            cfg = types.GenerateContentConfig(response_mime_type="application/json", response_schema=schema, temperature=0.0, max_output_tokens=max_tokens,
                thinking_config=types.ThinkingConfig(thinking_budget=0))
            response = gemini().models.generate_content(model=model, contents=contents, config=cfg)
            if not response.text:
                raise ValueError("Boş model yanıtı")
            return schema.model_validate_json(response.text)
        except Exception as e:
            last = e
            text = str(e).upper()
            transient = any(x in text for x in ("429", "500", "503", "504", "UNAVAILABLE", "TIMEOUT", "RESOURCE_EXHAUSTED", "MAX_TOKENS", "BOŞ MODEL"))
            if not transient or attempt == attempt_limit - 1:
                break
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
        n = len(doc)
    prompt = f"Identify supermarket and NL/DE country and flyer START date DD-MM-YYYY. Today {dmy(date.today())}. Known markets: {markets}. Never return ending date."
    result = call_ai(LITE, images + [prompt], Meta)
    dt = parse_date(result.folder_date)
    if dt is None:
        dt = date.today()
    if abs((dt - date.today()).days) > 180:
        dt = min((dt.replace(year=y) for y in (date.today().year - 1, date.today().year, date.today().year + 1) if not (dt.month == 2 and dt.day == 29 and y % 4)), key=lambda x: abs((x - date.today()).days))
    return market_name(result.market), dt, n

EXTRACT_PROMPT = """Read ALL actual paid supermarket offers on the supplied flyer page, including food and non-food.
CRITICAL: Return only products with a clearly visible payable cash price OR an explicit per-kg/per-L sale price of at least EUR 0.10. Never infer or invent a price.
Skip coupon-only, loyalty points, stamps, free with points, deposit/Pfand, zero-price rewards, 'gratis' without a payable offer, crossed-out regular prices, and items without explicit cash price.
REASON ABOUT THE PRICE LABEL, not just nearby numbers. Classify price_role:
- total: a cash price for the entire item/pack, e.g. €2.99 for 500g.
- per_kg: the visible € amount is a per-kilogram price, e.g. €6.99/kg on variable-weight meat.
- per_l: the visible € amount is a per-litre price.
- unknown: you cannot establish what the displayed number pays for; OMIT this item.
If price_role is per_kg or per_l, put that amount in deal_price and in price_per_kg_or_l,
and leave unit_size empty unless a separately priced fixed pack is clearly offered.
NEVER turn a per-kg label into a total pack price by multiplying an approximate weight.
For multi-buy offers record TOTAL paid amount and TOTAL quantity (2 voor €5 for 500g packs => 5.00, 2x500g).
1+1 gratis: only if a clear paid cash price is printed; total quantity 2x.
Extract the exact Dutch/German original name, short Turkish translation, and category.
Categories: Et ve Balık; Meyve ve Sebze; Süt Ürünleri ve Peynir; Atıştırmalık ve İçecek; Diğer Gıda; Diğer.
Use empty string for unknown quantity or unit price. Never treat a number from another product as this product's price.
Only extract products visibly present on THIS page. Do not invent products, amounts, pack sizes or deals.
A product must have its own clearly legible name and matching cash price in the same offer.
Distinguish price PER kg/L from total pack price; approximate weight is not a pack price.
If the price belongs to a neighboring item or the offer is ambiguous, skip the item.
For printed per 100g/100ml unit price convert to per kg/L. Never include free coupons as paid products."""


def extract_pdf(pdf, progress):
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        total_pages = len(doc)
        parse_count = total_pages - SKIP_LAST_PAGES
        if parse_count <= 0:
            raise ValueError(
                f"Broşür yalnızca {total_pages} sayfa; son {SKIP_LAST_PAGES} sayfa "
                "atlanacağı için işlenecek sayfa kalmadı."
            )
        # Do not render, send to Gemini, or extract from the final four pages.
        # Indices remain original PDF indices, so source_page = i + 1 stays correct.
        pages = [page_jpeg(doc[i]) for i in range(parse_count)]
    def work(i):
        try:
            result = call_ai(LITE, [types.Part.from_bytes(data=pages[i], mime_type="image/jpeg"), EXTRACT_PROMPT], Deals, 12000)
            return i, result.deals, None
        except Exception as e:
            return i, [], str(e)[:130]
    results, failures = {}, []
    with ThreadPoolExecutor(max_workers=min(PARSE_WORKERS, max(1, len(pages)))) as pool:
        futures = [pool.submit(work, i) for i in range(len(pages))]
        for n, future in enumerate(as_completed(futures), 1):
            i, deals, err = future.result()
            results[i] = deals
            if err:
                failures.append(f"Sayfa {i+1}: {err}")
            progress.progress(n / len(pages), text=f"PDF: {n}/{len(pages)} sayfa tamamlandı")
    rows = []
    seen_offers = set()
    for i in sorted(results):
        for item in results[i]:
            d = item.model_dump()
            role = d.pop("price_role", "unknown")
            if role == "unknown":
                continue
            price = price_number(d["deal_price"])
            if price is None or price < MIN_PRICE or not str(d["product_name_tr"]).strip():
                continue
            d["deal_price"] = round(price, 2)
            if role in ("per_kg", "per_l"):
                unit = "kg" if role == "per_kg" else "L"
                d["price_per_kg_or_l"] = f"€{price:.2f}/{unit}"
                d["unit_size"] = ""
            d = reconcile_unit_claim(d)
            d["category"] = norm_category(d["category"])
            val, unit = normalized_unit_price(price, d["unit_size"], d["price_per_kg_or_l"])
            d["price_per_kg_or_l"] = f"€{val:.2f}/{unit}" if val is not None else ""
            d["source_page"] = i + 1  # PDF page number from PyMuPDF, not Gemini.
            offer_key = (i, str(d["original_name"]).strip().casefold(),
                         d["deal_price"], d["unit_size"])
            if offer_key in seen_offers:
                continue
            seen_offers.add(offer_key)
            rows.append(d)
    return rows, failures

# Multilingual product matching: conservative token families + fuzzy matching.
SYNONYMS = {
    "gehakt": "kıyma", "hackfleisch": "kıyma", "hack": "kıyma", "rundergehakt": "dana kıyma", "rind": "dana", "rund": "dana", "rundvlees": "dana", "beef": "dana", "kalb": "dana",
    "schwein": "domuz", "varken": "domuz", "pork": "domuz", "hähnchen": "tavuk", "huhn": "tavuk", "kip": "tavuk", "chicken": "tavuk", "pute": "hindi", "puten": "hindi",
    "aardappel": "patates", "aardappelen": "patates", "kartoffeln": "patates", "kartoffel": "patates", "apfel": "elma", "appel": "elma", "banane": "muz", "banaan": "muz", "tomaten": "domates", "tomaat": "domates", "gurke": "salatalık", "komkommer": "salatalık",
    "augurken": "turşu", "augurk": "turşu", "cornichons": "turşu", "pickles": "turşu", "essiggurken": "turşu", "eieren": "yumurta", "eier": "yumurta", "ei": "yumurta", "eierdoos": "yumurta", "milch": "süt", "melk": "süt", "kaas": "peynir", "käse": "peynir", "joghurt": "yoğurt", "yoghurt": "yoğurt", "chocolade": "çikolata", "schokolade": "çikolata", "chocola": "çikolata", "cola": "kola",
    "halb": "yarım", "half": "yarım", "halfomhalf": "karışık", "gemengd": "karışık", "gemischtes": "karışık", "gemengdgehakt": "karışık kıyma",
}
STOPWORDS = {"de", "het", "een", "der", "die", "das", "und", "mit", "van", "voor", "zum", "aus", "fresh", "frisch", "vers", "super", "actie", "angebot", "bio", "kg", "gram", "g", "ml", "liter", "l", "pack", "pak", "stuk", "stuks"}


def tokens(s):
    s = re.sub(r"half[- ]om[- ]half|half[- ]and[- ]half", "gemengd", str(s), flags=re.I)
    s = re.sub(r"yar[ıi] dana yar[ıi] domuz|yar[ıi] yar[ıi]ya", "karışık", s, flags=re.I)
    s = unicodedata.normalize("NFKC", str(s).lower()).replace("ß", "ss")
    s = re.sub(r"\d+(?:[.,]\d+)?\s*(?:kg|g|ml|cl|l)\b", " ", s)
    raw = re.findall(r"[^\W\d_]+", s, flags=re.UNICODE)
    return set(SYNONYMS.get(x, x) for x in raw if len(x) > 1 and x not in STOPWORDS)


def product_similarity(a, b):
    x, y = tokens(str(a["product_name_tr"]) + " " + str(a["original_name"])), tokens(str(b["product_name_tr"]) + " " + str(b["original_name"]))
    if not x or not y:
        return 0.0
    overlap = len(x & y) / min(len(x), len(y))
    fuzzy = SequenceMatcher(None, " ".join(sorted(x)), " ".join(sorted(y))).ratio()
    return 0.7 * overlap + 0.3 * fuzzy


def product_family(row):
    """Stable product type for batching; competitors are still sought globally."""
    cat = str(row["category"])
    text = (str(row["product_name_tr"]) + " " + str(row["original_name"])).lower()
    families = {
        "Et ve Balık": [
            ("Domuz eti", r"domuz|varken|schwein|pork|schweine|speklap|buikspek|karbonad"),
            ("Dana ve sığır eti", r"dana|sığır|rund|rind|beef|kalb|biefstuk"),
            ("Tavuk", r"tavuk|kip|hähnchen|huhn|chicken|poulet"),
            ("Hindi", r"hindi|pute|puten|truthahn|turkey"),
            ("Balık", r"balık|vis|fisch|fish|zalm|lachs|tonijn|thunfisch|kabeljauw"),
            ("Kuzu", r"kuzu|lamm|lamvlees|lamb"),
        ],
        "Meyve ve Sebze": [
            ("Patates", r"patates|aardappel|kartoffel"),
            ("Domates", r"domates|tomat"),
            ("Elma", r"elma|appel|apfel"),
            ("Muz", r"muz|banaan|banane"),
            ("Salatalık", r"salatalık|komkommer|gurke"),
            ("Narenciye", r"mandarin|portakal|orange|sinaasappel|citroen|limon"),
            ("Üzüm", r"üzüm|druif|traube"),
            ("Biber", r"biber|paprika"),
        ],
        "Süt Ürünleri ve Peynir": [
            ("Yoğurt", r"yoğurt|yoghurt|joghurt|yogurt|skyr|kwark"),
            ("Süt", r"süt|melk|milch"),
            ("Peynir", r"peynir|kaas|käse|cheese"),
            ("Yumurta", r"yumurta|eieren|\beier\b|\bei\b"),
            ("Tereyağı", r"tereyağ|boter|butter"),
        ],
        "Atıştırmalık ve İçecek": [
            ("Kola ve gazlı içecek", r"cola|kola|pepsi|fanta|sprite|gazoz|limonade"),
            ("Çikolata", r"çikolata|chocol|schokol"),
            ("Cips", r"cips|chips|crisps"),
            ("Kahve", r"kahve|koffie|kaffee"),
            ("Meyve suyu", r"meyve suyu|sap|saft|juice"),
        ],
        "Diğer Gıda": [
            ("Turşu", r"turşu|tursu|augurk|pickle|cornichon"),
            ("Yumurta", r"yumurta|eieren|\beier\b|\bei\b"),
            ("Makarna", r"makarna|pasta|nudel|spaghetti"),
            ("Pirinç", r"pirinç|rijst|reis"),
            ("Ekmek", r"ekmek|brood|brot"),
        ],
    }
    for label, pattern in families.get(cat, []):
        if re.search(pattern, text, re.IGNORECASE):
            return label
    return {"Et ve Balık": "Diğer et ve deniz ürünleri",
            "Meyve ve Sebze": "Diğer meyve ve sebze",
            "Süt Ürünleri ve Peynir": "Diğer süt ürünleri",
            "Atıştırmalık ve İçecek": "Diğer atıştırmalık ve içecek",
            "Diğer Gıda": "Diğer gıda", "Diğer": "Gıda dışı"}.get(cat, "Diğer")


def candidate_context(df, idx, limit=12):
    row = df.loc[idx]
    price, unit = normalized_unit_price(row["deal_price"], row["unit_size"], row["price_per_kg_or_l"])
    if price is None or unit not in ("kg", "L"):
        return "Benzer ürün karşılaştırması: güvenilir birim fiyat yok."
    matches = []
    for j, other in df.iterrows():
        if j == idx or other["category"] != row["category"]:
            continue
        p2, u2 = normalized_unit_price(other["deal_price"], other["unit_size"], other["price_per_kg_or_l"])
        if p2 is None or u2 != unit:
            continue
        if not (tokens(str(row["product_name_tr"]) + " " + str(row["original_name"])) &
                tokens(str(other["product_name_tr"]) + " " + str(other["original_name"]))):
            continue
        similarity = product_similarity(row, other)
        if similarity < 0.56:
            continue
        # Similarity is a retrieval hint, not proof of equivalent quality/type.
        matches.append((similarity, abs(p2 - price), j, other, p2))
    matches.sort(key=lambda t: (-t[0], t[1]))
    lines = []
    for sim, _, j, other, p2 in matches[:limit]:
        dt = other["folder_date"]
        direction = "GELECEK" if row["_date"] and other["_date"] and other["_date"] > row["_date"] else "aynı/önceki"
        lines.append(f"{other['market']} | {dt} ({direction}) | {other['product_name_tr']} / {other['original_name']} | €{p2:.2f}/{unit} | benzerlik {sim:.2f}")
    return "\n".join(lines) if lines else "Karşılaştırılabilir benzer ürün bulunamadı."



# Hybrid scoring: deterministic when evidence is strong, Gemini otherwise.
# Targets are user preferences, not claimed real-world market averages.
PRICE_TARGETS = {
    "Patates": (0.30, "kg"),
    "Domuz eti": (6.00, "kg"),
    "Dana ve sığır eti": (10.00, "kg"),
    "Tavuk": (8.00, "kg"),
    "Hindi": (8.00, "kg"),
    "Süt": (1.00, "L"),
    "Yoğurt": (1.00, "L"),
    "Kola": (0.50, "L"),
}


def robust_peers(df, idx):
    """Only same-family, same-unit, close-name peers; never compare meat cuts blindly."""
    row = df.loc[idx]
    family = product_family(row)
    price, unit = normalized_unit_price(row["deal_price"], row["unit_size"], row["price_per_kg_or_l"])
    if price is None:
        return []
    result = []
    candidates = df[df["_family"].eq(family)] if "_family" in df else df
    for j, other in candidates.iterrows():
        if j == idx or ("_family" not in df and product_family(other) != family):
            continue
        if "_unit_price" in df:
            other_price, other_unit = other["_unit_price"], other["_unit_kind"]
        else:
            other_price, other_unit = normalized_unit_price(other["deal_price"], other["unit_size"], other["price_per_kg_or_l"])
        if other_price is None or other_unit != unit:
            continue
        similarity = product_similarity(row, other)
        # Meat needs cut-level equivalence, not merely both being pork/beef.
        threshold = 0.87 if row["category"] == "Et ve Balık" else 0.78
        if similarity < threshold:
            continue
        result.append((other_price, other["market"], similarity))
    return result


def deterministic_score(df, idx):
    """Return score/reason only for unambiguous, high-confidence cases."""
    row = df.loc[idx]
    family = product_family(row)
    price, unit = normalized_unit_price(row["deal_price"], row["unit_size"], row["price_per_kg_or_l"])
    if price is None:
        return None
    peers = robust_peers(df, idx)
    # A direct cheaper comparable offer is strong evidence, provided the
    # comparable product is sufficiently similar (especially meat cuts).
    cheaper = [(p, market) for p, market, _ in peers if p <= price * 0.75]
    if cheaper:
        best, market = min(cheaper)
        return 3, f"{market}: €{best:.2f}/{unit}, burada pahalı."
    # Do not automatically reward meat or specialty products: fat, bone,
    # origin, cut and quality require judgment beyond a price ratio.
    if row["category"] == "Et ve Balık":
        return None
    target = PRICE_TARGETS.get(family)
    if not target or target[1] != unit:
        return None
    ideal = target[0]
    # Clear, conservative extremes; middle band stays with Gemini.
    if price <= ideal * 0.75:
        if len(peers) >= 2:
            median = float(pd.Series([p for p, _, _ in peers]).median())
            if price <= median * 0.75:
                return 9, f"€{price:.2f}/{unit}; benzer tekliflerden belirgin ucuz."
        # No comparison history yet: only very strong absolute bargains.
        if price <= ideal * 0.55:
            return 8, f"€{price:.2f}/{unit}; hedef fiyatın çok altında."
    if price >= ideal * 1.8 and len(peers) >= 2:
        median = float(pd.Series([p for p, _, _ in peers]).median())
        if price >= median * 1.3:
            return 3, f"€{price:.2f}/{unit}; benzer ürünlerden pahalı."
    return None


def reconcile_unit_claim(deal):
    """Keep printed per-unit price, but drop a contradictory inferred pack size.

    E.g. €6.99/kg printed next to 3kg and €6.99 is NOT €2.33/kg.
    Printed labels and totals may describe variable-weight products.
    """
    printed = str(deal.get("price_per_kg_or_l", ""))
    size = str(deal.get("unit_size", ""))
    if not printed or not size:
        return deal
    printed_price, printed_unit = normalized_unit_price(deal["deal_price"], "", printed)
    computed_price, computed_unit = normalized_unit_price(deal["deal_price"], size, "")
    if (printed_price is not None and computed_price is not None
            and printed_unit == computed_unit
            and abs(printed_price - computed_price) > max(0.10, 0.08 * printed_price)):
        deal["unit_size"] = ""  # Do not invent the total pack price/weight.
    return deal

def auto_filter(row):
    # Price ceilings are hard rules, even for liked products.
    # Favorites eggs/pickles remain exempt.
    name = (str(row["product_name_tr"]) + " " + str(row["original_name"])).lower()
    if re.search(r"turşu|tursu|augurk|pickle|cornichon|essiggurk|yumurta|eieren|\beier\b|\bei\b", name):
        return None
    cat = row["category"]
    price = float(row["deal_price"])
    unit_price, unit = normalized_unit_price(price, row["unit_size"], row["price_per_kg_or_l"])
    if cat == "Diğer":
        if bool(row["is_liked"]):
            return None
        if price < 15 and re.search(r"\b(tişört|shirt|broek|pantolon|jeans|kazak|trui|pullover|hoodie|mont|jas|jacke|sock|çorap|sokken|ayakkabı|schoen|schuh|ceket|elbise|jurk|kleid|sweater|fleece|underwear|ondergoed|boxer|pijama|pyjama)\b", name):
            return None
        return "Otomatik: gıda dışı"
    if unit_price is None:
        return None
    if cat == "Et ve Balık" and unit == "kg" and unit_price > 14:
        return "Otomatik: et €14/kg üzerinde"
    if cat == "Meyve ve Sebze" and unit == "kg" and unit_price > 2:
        return "Otomatik: meyve/sebze €2/kg üzerinde"
    if cat == "Atıştırmalık ve İçecek" and unit == "L" and re.search(r"\b(kola|cola|pepsi|fanta|sprite|gazoz|soda|limonade|limonata|ice tea|ijsthee|eistee)\b", name) and unit_price > 0.5:
        return "Otomatik: içecek €0.50/L üzerinde"
    if cat == "Süt Ürünleri ve Peynir" and unit in ("kg", "L") and re.search(r"\b(süt|melk|milch|yoğurt|yoghurt|yogurt|joghurt|ayran|kefir)\b", name) and not re.search(r"peynir|kaas|käse|boter|butter|çikolata|chocola|schokolade|kokos|soja|haver|badem", name) and unit_price > 1:
        return f"Otomatik: süt/yoğurt €1/{unit} üzerinde (€{unit_price:.2f}/{unit})"
    return None

def meat_value_context(row) -> str:
    """Assess overall value, not a bone/boneless classification."""
    if row["category"] != "Et ve Balık":
        return ""
    unit_price, unit = normalized_unit_price(row["deal_price"], row["unit_size"], row["price_per_kg_or_l"])
    price_info = f"€{unit_price:.2f}/kg" if unit == "kg" and unit_price is not None else "kg fiyatı bilinmiyor"
    return (
        f"Etin gerçek fiyat/kalite değeri: {price_info}. Ürünün hayvan türü, kesimi, "
        "etikette belirtilen yağ oranı, et oranı, işlenme düzeyi, tazelik/kalite "
        "ibareleri ve kullanılabilir miktarını birlikte değerlendir. "
        "Aynı veya eşdeğer kalitedeki ürünlerin diğer market ve haftalardaki "
        "fiyatlarıyla karşılaştır. Ucuz görünen ama düşük kaliteli ürüne yüksek "
        "puan verme; pahalı ama kaliteli ürünü de sırf fiyatından cezalandırma. "
        "Etikette bulunmayan kalite, yağ, fire veya verim yüzdelerini uydurma. "
        "Asıl ölçüt: ödenen paranın karşılığında alınan gerçek et kalitesi ve değer."
    )

PREFERENCES = 'You are evaluating NL/DE grocery flyer deals for a household. 1=bad, 10=excellent.\nPrioritize genuine cheap staples, eggs, pickles, chocolate, meat, fruits, vegetables. Pork target ~€6/kg, <€8/kg good; general meat <€10/kg; vegetables ideally <€1/kg, special produce up to €2/kg; potatoes only exceptional at <=€0.30/kg; cola <=€0.50/L; milk <=€1/L.\nCompare similar products across different supermarkets and earlier/future flyer weeks. Future offers matter: recommend waiting if a comparable item will be cheaper next week. Same product TYPE matters more than brand, but DO NOT compare pork to beef, premium cuts to minced meat, or unrelated varieties. Similarity hints are NOT proof of equivalence. Never claim a competitor is cheaper unless comparable type and unit price support it. If a cheaper comparable exists, name its market and €/kg or €/L in the Turkish reason. Favor liked product types only when unusually cheap. Reason max 10 Turkish words.\nFor meat, assess actual quality-for-money, cut quality, declared fat/meat content, processing, freshness indications, and comparable offers. Do not classify by bone status or invent composition percentages.\n'


def active_view(df, market, day):
    if df.empty:
        return df.copy(), {}
    chosen = df if market == ALL else df[df["market"] == market]
    active = {}
    for m, grp in chosen.groupby("market"):
        dates = [d for d in grp["_date"].dropna().unique() if 0 <= (day-d).days < 7]
        if dates:
            active[m] = max(dates)
    return chosen[chosen.apply(lambda r: r["market"] in active and r["_date"] == active[r["market"]], axis=1)].copy(), active


for key, default in {"dirty": set(), "liked_view": False, "show_all": False, "upload_stage": 0, "upload_hash": "", "upload_info": None, "report": None, "toast": None}.items():
    if key not in st.session_state:
        st.session_state[key] = default
if "df" not in st.session_state:
    try:
        refresh()
        st.session_state.load_error = None
    except Exception as e:
        st.session_state.df = pd.DataFrame(columns=COLS + ["_date"])
        st.session_state.load_error = str(e)
if "day" not in st.session_state:
    dates = st.session_state.df["_date"].dropna().tolist()
    st.session_state.day = date.today() if any(0 <= (date.today()-d).days < 7 for d in dates) else (max(dates) if dates else date.today())

if st.session_state.toast:
    st.toast(st.session_state.toast)
    st.session_state.toast = None
if st.session_state.get("load_error"):
    st.error("Google Sheets okunamadı: " + st.session_state.load_error)
    if st.button("Yeniden dene"):
        try:
            read_sheet.clear(); refresh(); st.session_state.load_error = None; st.rerun()
        except Exception as e:
            st.error(str(e))
    st.stop()

df = st.session_state.df

@st.dialog("Broşür Yükle (PDF)")
def upload_dialog():
    uploaded = st.file_uploader("PDF broşürü", type=["pdf"], key="pdf_upload")
    if uploaded is None:
        st.session_state.upload_stage = 0
        return
    pdf = uploaded.getvalue()
    file_hash = hashlib.sha256(pdf).hexdigest()[:16]
    if st.session_state.upload_hash != file_hash:
        st.session_state.upload_hash = file_hash
        st.session_state.upload_stage = 0
        st.session_state.upload_info = None
    if st.session_state.upload_stage == 0:
        if st.button("1. Market ve Tarihi Bul", type="primary", use_container_width=True):
            try:
                with st.spinner("Kapak analiz ediliyor..."):
                    market, dt, pages = detect_meta(pdf, sorted(df["market"].unique().tolist()))
                st.session_state.upload_info = (market, dt, pages)
                st.session_state.upload_stage = 1
                st.rerun(scope="fragment")
            except Exception as e:
                st.error(str(e))
        return
    market, dt, pages = st.session_state.upload_info
    st.caption(f"{pages} sayfa. Bilgileri kontrol et:")
    with st.form("confirm_upload", clear_on_submit=False):
        market_input = st.text_input("Market", value=market)
        date_input = st.date_input("Broşür başlangıcı", value=dt, format="DD-MM-YYYY")
        final_market = market_name(market_input)
        dup = not df[(df["market"] == final_market) & (df["folder_date"] == dmy(date_input))].empty
        mode = st.radio("Bu broşür zaten mevcut", ["Mevcut broşürü değiştir", "Yeni ürünleri ekle"], index=0) if dup else "Yeni ürünleri ekle"
        submitted = st.form_submit_button("2. Ürünleri Çıkar ve Kaydet", type="primary", use_container_width=True)
    if submitted:
        # Clear the form immediately in the fragment before doing long work.
        st.session_state.upload_stage = 2
        st.session_state.upload_job = (pdf, final_market, date_input, mode)
        st.rerun()

@st.dialog("Broşür İşleniyor", dismissible=False)
def processing_dialog():
    pdf, final_market, dt, mode = st.session_state.upload_job
    progress = st.progress(0, text="PDF okunuyor...")
    try:
        extracted, failures = extract_pdf(pdf, progress)
        if not extracted:
            st.session_state.upload_stage = 1
            st.session_state.upload_job = None
            st.error("Hiçbir ücretli ürün okunamadı. " + "; ".join(failures[:3]))
            if st.button("Geri dön"):
                st.rerun()
            return
        rows = pd.DataFrame([{**x, "market": final_market, "folder_date": dmy(dt), "priority_score": None, "score_reason_tr": "", "is_liked": False} for x in extracted])
        keys = ["market", "folder_date", "original_name", "unit_size", "deal_price"]
        rows = rows.drop_duplicates(subset=keys)
        base = st.session_state.df[COLS].copy()
        if mode == "Mevcut broşürü değiştir":
            base = base[~((base["market"] == final_market) & (base["folder_date"] == dmy(dt)))]
        else:
            existing = set(tuple(str(v).strip().lower() for v in vals) for vals in base[keys].itertuples(index=False, name=None))
            rows = rows[[tuple(str(v).strip().lower() for v in vals) not in existing for vals in rows[keys].itertuples(index=False, name=None)]]
        save_sheet(pd.concat([base, rows], ignore_index=True))
        refresh()
        st.session_state.day = dt
        st.session_state.upload_stage = 0
        st.session_state.upload_job = None
        st.session_state.toast = f"{len(rows)} ürün kaydedildi." + (f" {len(failures)} sayfa okunamadı!" if failures else "")
        st.rerun()
    except Exception as e:
        st.session_state.upload_stage = 1
        st.session_state.upload_job = None
        st.error(f"İşlem başarısız: {e}")
        if st.button("Kapat"):
            st.rerun()

@st.dialog("Puanlamayı Başlat")
def score_dialog():
    scope = st.radio("Tarih kapsamı", ["Aktif pencere (±2 hafta)", "Tüm broşürler"], horizontal=True)
    mode = st.radio("Ürünler", ["Tümünü yeniden puanla", "Sadece puanlanmamışlar"], horizontal=True)
    only_unscored = mode == "Sadece puanlanmamışlar"
    all_dates = scope == "Tüm broşürler"
    subset = df if all_dates else df[df["_date"].apply(lambda d: d is not None and st.session_state.day-timedelta(days=14) <= d <= st.session_state.day+timedelta(days=13))]
    st.caption("Puanlanacak ürün türleri (dokunarak aç/kapat)")
    selected_categories = st.pills(
        "Ürün türleri", CATEGORIES[1:], default=CATEGORIES[1:],
        selection_mode="multi", label_visibility="collapsed", key="score_categories",
    )
    selected_categories = set(selected_categories or [])
    subset = subset[subset["category"].isin(selected_categories)]
    if only_unscored:
        subset = subset[subset["priority_score"].isna()]
    st.info(f"{len(subset)} ürün değerlendirilecek. Python birim fiyat kontrolleri + Gemini değerlendirmesi (alt grup yok).")
    if st.button("Onayla ve Puanla", type="primary", disabled=subset.empty or not selected_categories, use_container_width=True):
        st.session_state.score_job = (all_dates, only_unscored, selected_categories)
        st.rerun()

def score_dataframe_live(df, active, all_dates, only_unscored, selected_categories, task):
    """One global offer pool. API batches are transport only, not product families."""
    out = df.copy()
    if all_dates:
        eligible = out.index.tolist()
    else:
        start, end = active - timedelta(days=14), active + timedelta(days=13)
        eligible = out.index[out["_date"].apply(
            lambda d: d is not None and start <= d <= end)].tolist()
    eligible = [i for i in eligible if out.at[i, "category"] in selected_categories]
    if only_unscored:
        eligible = [i for i in eligible if pd.isna(out.at[i, "priority_score"])]
    targets = []
    automatic = 0
    for i in eligible:
        rule = auto_filter(out.loc[i])
        if rule:
            out.at[i, "priority_score"] = 5
            out.at[i, "score_reason_tr"] = rule
            automatic += 1
        else:
            targets.append(i)
    # Small API batches avoid huge responses. No family/subgroup partitioning.
    groups = [targets[start:start + SCORE_BATCH]
              for start in range(0, len(targets), SCORE_BATCH)]

    def publish(**updates):
        with task["lock"]:
            task["status"].update(updates)

    skipped = {}
    for group_no, ids in enumerate(groups, 1):
        task["skip"].clear()
        attempts = 0
        while True:
            remaining = [i for i in ids if pd.isna(out.at[i, "priority_score"])]
            if not remaining:
                break
            if task["skip"].is_set():
                for i in remaining:
                    skipped[i] = "Kullanıcı bu API grubunu atladı"
                break
            attempts += 1
            names = ", ".join(str(out.at[i, "product_name_tr"]) for i in remaining[:3])
            if len(remaining) > 3:
                names += f" (+{len(remaining) - 3})"
            publish(category="Karışık ürünler", family="", group=group_no,
                    total=len(groups), subgroup="", products=names,
                    attempt=attempts, error="", wait=0, done=group_no-1,
                    skipped=len(skipped))
            lines = []
            for i in remaining:
                r = out.loc[i]
                lines.append(
                    f"ID {i} | {r['category']} | {r['market']} | {r['folder_date']} | "
                    f"{r['product_name_tr']} / {r['original_name']} | "
                    f"€{r['deal_price']:.2f} {r['unit_size']} | {unit_text(r)}\n"
                    f"MEAT QUALITY/VALUE: {meat_value_context(r)}\n"
                    f"GLOBAL COMPARABLE OFFERS:\n{candidate_context(out, i)}"
                )
            prompt = (PREFERENCES +
                "\nAll product types can appear in this request. Do NOT assume items "
                "are equivalent merely because they share a category or ingredient. "
                "For example half-beef-half-pork minced meat must be compared with "
                "mixed minced meat, not pure beef or pure pork. "
                "Treat different cuts, bones, fat, processing and multi-product "
                "ranges separately. Global comparison candidates come from all "
                "markets and weeks, not only this API batch. "
                "Return exactly one score per ID.\n\n" + "\n\n".join(lines))
            try:
                result = call_ai(STRONG, [prompt], Scores, 8192, attempts=1)
                returned = set()
                for score in result.scores:
                    if score.row_index in remaining and score.row_index not in returned:
                        out.at[score.row_index, "priority_score"] = score.priority_score
                        out.at[score.row_index, "score_reason_tr"] = score.score_reason_tr.strip()
                        returned.add(score.row_index)
                if len(returned) != len(remaining):
                    raise ValueError(f"Model {len(remaining)-len(returned)} ürüne puan döndürmedi")
            except Exception as exc:
                reason = f"{type(exc).__name__}: {str(exc)[:250]}"
                upper = reason.upper()
                if "429" in upper or "RESOURCE_EXHAUSTED" in upper:
                    delay = min(60, 10 * (2 ** min(attempts-1, 3)))
                elif any(x in upper for x in ("503", "504", "UNAVAILABLE", "TIMEOUT", "DEADLINE")):
                    delay = 5
                else:
                    delay = 2
                publish(error=reason, wait=delay)
                task["skip"].wait(delay)
        publish(done=group_no, error="", wait=0, skipped=len(skipped))
    for i in eligible:
        rule = auto_filter(out.loc[i])
        if rule and pd.notna(out.at[i, "priority_score"]) and out.at[i, "priority_score"] > 5:
            out.at[i, "priority_score"] = 5
            out.at[i, "score_reason_tr"] = rule
    return out, {"ai": len(targets)-len(skipped), "auto": automatic,
                 "failed": skipped, "target": len(targets)}


def launch_score_task(job):
    all_dates, only_unscored, selected_categories = job
    task = {"lock": threading.Lock(), "skip": threading.Event(),
            "finished": threading.Event(), "result": None, "exception": None,
            "status": {"category": "Hazırlanıyor", "family": "", "group": 0,
                       "total": 0, "subgroup": "", "products": "", "attempt": 0,
                       "error": "", "wait": 0, "done": 0, "skipped": 0}}
    snapshot = st.session_state.df.copy()
    day = st.session_state.day

    def run():
        try:
            task["result"] = score_dataframe_live(snapshot, day, all_dates,
                    only_unscored, set(selected_categories), task)
        except Exception as exc:
            task["exception"] = f"{type(exc).__name__}: {exc}"
        finally:
            task["finished"].set()

    task["thread"] = threading.Thread(target=run, daemon=True, name="market-score")
    task["thread"].start()
    return task


@st.fragment(run_every="1s")
def score_monitor():
    task = st.session_state.score_active
    with task["lock"]:
        status = task["status"].copy()
    if not task["finished"].is_set():
        st.progress(status["done"] / max(1, status["total"]),
                    text=f"API grubu {status['group']}/{status['total']} | Deneme {status['attempt']}")
        if status["products"]:
            st.caption(f"Bu gruptaki ürünler: {status['products']}")
        if status["error"]:
            st.warning(f"Son hata: {status['error']} | Sonraki deneme: {status['wait']} sn")
        st.caption(f"Atlanan ürün: {status['skipped']}. Başarısız gruplar kullanıcı atlayana kadar tekrar denenir.")
        if st.button("⏭️ Bu grubu atla", use_container_width=True):
            task["skip"].set()
            st.info("Atlama istendi; mevcut API çağrısı tamamlanınca sonraki gruba geçilecek.")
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
            save_sheet(scored)
            refresh()
            st.session_state.report = report
            task["saved"] = True
        except Exception as exc:
            st.error(f"Google Sheets kaydedilemedi: {exc}")
            if st.button("Kaydetmeyi yeniden dene"):
                st.rerun()
            return
    report = task["result"][1]
    st.success(f"Tamamlandı: {report['ai']} AI, {report['auto']} otomatik, "
               f"{len(report['failed'])} kullanıcı tarafından atlandı.")
    if st.button("Kapat", type="primary"):
        st.session_state.score_active = None
        st.rerun()


@st.dialog("Puanlama Devam Ediyor", dismissible=False)
def scoring_dialog():
    if st.session_state.get("score_job") and not st.session_state.get("score_active"):
        st.session_state.score_active = launch_score_task(st.session_state.score_job)
        st.session_state.score_job = None
    if st.session_state.get("score_active"):
        score_monitor()


@st.dialog("Broşür Yönetimi & Kurallar")
def manage_dialog():
    a, b = st.tabs(["Broşürler", "Kurallar"])
    with a:
        if st.button("Google Sheets'ten Yenile"):
            try:
                refresh(); st.rerun()
            except Exception as e:
                st.error(str(e))
        if not df.empty:
            summary = df.groupby(["market", "folder_date"], as_index=False).agg(Ürün=("deal_price", "size"))
            st.dataframe(summary, hide_index=True, use_container_width=True)
            options = [f"{r.market} | {r.folder_date}" for r in summary.itertuples()]
            choice = st.selectbox("Silinecek broşür", options)
            confirmed = st.checkbox("Kalıcı olarak sil")
            if st.button("Broşürü Sil", disabled=not confirmed):
                m, d = choice.split(" | ", 1)
                try:
                    save_sheet(df[~((df["market"] == m) & (df["folder_date"] == d))]); refresh(); st.rerun()
                except Exception as e:
                    st.error(str(e))
    with b:
        st.markdown("### Modeller ve çalışma sınırları")
        st.markdown(f"""
- **PDF okuma:** `{LITE}`; **puanlama:** `{LITE}`.
- **Thinking:** `thinking_budget=0` (istek yapılandırması).
- **Eşzamanlı PDF sayfası:** `{PARSE_WORKERS}`; **puanlama iş parçacığı:** `{SCORE_WORKERS}`.
- **PDF sayfa filtresi:** Son `{SKIP_LAST_PAGES}` sayfa her zaman atlanır.
- **Puanlama grup büyüklüğü:** `{SCORE_BATCH}`; **PDF API denemesi:** en fazla `{MAX_ATTEMPTS}`; **puanlama:** kullanıcı atlayana kadar sınırsız tekrar.
- **Tek API isteği zaman aşımı:** `45 saniye`.
- **Minimum kabul edilen ürün fiyatı:** `€{MIN_PRICE:.2f}`. Altındaki fiyatlar kaydedilmez.
- **Puanlama kapsamı:** seçilen kategoriler, aktif tarih ±14/13 gün veya tüm broşürler.
- **Başarısız puanlar:** kullanıcı grubu atlayana kadar tekrar denenir.
""")
        st.markdown("### Otomatik ön filtre: 5/10")
        st.markdown("""
- **Beğenilenler, turşu ve yumurta:** asla otomatik elenmez; Gemini'ye gider.
- **Diğer / gıda dışı:** yalnızca **€15 altındaki kıyafetler** Gemini'ye gider; diğerleri 5/10.
- **Et ve Balık:** **€14/kg üzeri** 5/10.
- **Meyve ve Sebze:** **€2/kg üzeri** 5/10.
- **Gazlı içecekler:** **€0.50/L üzeri** 5/10 (çikolata eşleşmez).
- **Süt ve yoğurt:** **€1.00/L üzeri** 5/10 (peynir, tereyağı, bitkisel süt hariç).
- Birim fiyat bulunamazsa bu eşiklere dayanarak otomatik eleme yapılmaz.
""")
        st.markdown("### Gemini puanlama ölçütleri (tam kullanılan metin)")
        st.code(PREFERENCES.strip(), language="text")
        st.markdown("### PDF çıkarma kuralları (tam kullanılan metin)")
        st.code(EXTRACT_PROMPT.strip(), language="text")
        st.markdown("### Kategori seçenekleri")
        st.write(", ".join(CATEGORIES[1:]))

if st.session_state.report and st.session_state.report["failed"] and not st.session_state.get("score_active"):
    with st.expander(f"⚠️ {len(st.session_state.report['failed'])} ürün puanlanamadı", expanded=True):
        for i, err in list(st.session_state.report["failed"].items())[:40]:
            st.write(f"{df.at[i, 'product_name_tr'] if i in df.index else i}: {err}")
        if st.button("Uyarıyı kapat"):
            st.session_state.report = None
            st.rerun()

markets = sorted(df["market"].dropna().unique().tolist()) if not df.empty else []
left, right = st.columns([1, 1], vertical_alignment="center")
with left:
    st.markdown('<span id="top-bar-marker" class="layout-marker"></span>', unsafe_allow_html=True)
    selected = st.selectbox("Market", [ALL] + markets, label_visibility="collapsed", disabled=not markets or st.session_state.liked_view)
with right:
    nav = df if selected == ALL else df[df["market"] == selected]
    dates = sorted(nav["_date"].dropna().unique().tolist())
    prev = [d for d in dates if d < st.session_state.day]
    nxt = [d for d in dates if d > st.session_state.day]
    c1, c2, c3 = st.columns([1, 3.2, 1], gap="small", vertical_alignment="center")
    with c1:
        if st.button("◀", disabled=not prev):
            st.session_state.day = prev[-1]; st.session_state.show_all = False; st.rerun()
    with c2:
        _, valid_flyers = active_view(df, selected, st.session_state.day)
        dot = "#16a34a" if valid_flyers else "#dc2626"
        label = "Aktif broşür var" if valid_flyers else "Aktif broşür yok"
        # st.markdown wraps block HTML in a Markdown paragraph, shifting the date pill
        # roughly 10px below the arrow buttons. st.html avoids that wrapper entirely.
        date_html = (
            f'<div id="date-row-marker" class="date-pill" title="{label}">'
            f'{dmy(st.session_state.day)}<span class="status-dot" style="background:{dot}"></span></div>'
        )
        st.html(date_html)
    with c3:
        if st.button("▶", disabled=not nxt):
            st.session_state.day = nxt[0]; st.session_state.show_all = False; st.rerun()


def toggle_like(i):
    state = st.session_state
    state.df.at[i, "is_liked"] = not bool(state.df.at[i, "is_liked"])
    if i in state.dirty:
        state.dirty.remove(i)
    else:
        state.dirty.add(i)


def render_rows(view):
    if view.empty:
        st.info("Bu filtrede ürün yok.")
        return
    limit = len(view) if st.session_state.show_all else 60
    for i, r in view.iloc[:limit].iterrows():
        a, b = st.columns([7, 1], vertical_alignment="center")
        with a:
            st.markdown('<span id="deal-row-marker" class="layout-marker"></span>', unsafe_allow_html=True)
            score = f"{int(r['priority_score'])}/10" if pd.notna(r["priority_score"]) else "—"
            unit_price_label = unit_text(r)
            is_unit_only = (not str(r["unit_size"]).strip() and unit_price_label
                            and abs(float(r["deal_price"]) - float(
                                normalized_unit_price(r["deal_price"], "", r["price_per_kg_or_l"])[0] or 0)) < 0.01)
            if is_unit_only:
                price_display = f"**{unit_price_label}**"
                suffix = ""
            else:
                price_display = f"**€{r['deal_price']:.2f}** {r['unit_size']}"
                suffix = f" ({unit_price_label})" if unit_price_label else ""
            label = f"**{score}** | {r['product_name_tr']} | {price_display}{suffix}"
            with st.expander(label):
                badge_values = [r["original_name"], r["market"], r["folder_date"], r["category"]]
                # Show source page only for products actually extracted from a PDF.
                page_num = pd.to_numeric(r.get("source_page"), errors="coerce")
                if pd.notna(page_num) and page_num >= 1 and float(page_num).is_integer():
                    badge_values.append(f"📄 Sayfa {int(page_num)}")
                badges = "".join(
                    f'<span class="deal-info-badge">{html.escape(str(v))}</span>'
                    for v in badge_values if str(v).strip()
                )
                # Show only compact product metadata. Detailed scoring instructions
                # belong in the Gemini prompt, never in the product card.
                st.html(f'<div class="deal-info-badges">{badges}</div>')
                if str(r["score_reason_tr"]).strip():
                    st.info(r["score_reason_tr"])
                else:
                    st.caption("Henüz puanlanmadı")
        with b:
            st.button("❤️" if r["is_liked"] else "🤍", key=f"like_{i}", on_click=toggle_like, args=(i,))
    if len(view) > limit and st.button(f"Tümünü Göster (+{len(view)-limit})"):
        st.session_state.show_all = True; st.rerun()

if st.session_state.liked_view:
    st.subheader("❤️ Beğenilen Ürünler")
    view = df[df["is_liked"]].copy()
else:
    view, active = active_view(df, selected, st.session_state.day)
    if not active:
        st.info("Bu tarihte aktif broşür yok. Tarih oklarını kullanın veya PDF yükleyin.")
if not view.empty:
    search_col, sort_col = st.columns([4, 1.55], gap="small", vertical_alignment="center")
    with search_col:
        query = st.text_input(
            "Ürün Ara", placeholder="🔍 Ürün ara...", label_visibility="collapsed", key="catalog_search"
        ).strip().lower()
    with sort_col:
        sort_mode = st.selectbox(
            "Sırala",
            ["Önemlilik ↓", "Fiyat ↑", "Fiyat ↓", "Birim fiyat ↑", "Birim fiyat ↓", "En yeni", "İsim A-Z"],
            label_visibility="collapsed",
            key="catalog_sort",
        )
    category = st.pills("Kategori", CATEGORIES, default="Tümü", label_visibility="collapsed") if not st.session_state.liked_view else "Tümü"
    sig = (selected, st.session_state.day, query, category, sort_mode, st.session_state.liked_view)
    if st.session_state.get("filter_sig") != sig:
        st.session_state.filter_sig = sig
        st.session_state.show_all = False
    if category != "Tümü":
        view = view[view["category"] == category]
    if query:
        mask = pd.Series(False, index=view.index)
        for col in ("product_name_tr", "original_name", "market", "score_reason_tr"):
            mask |= view[col].str.lower().str.contains(query, regex=False, na=False)
        view = view[mask]
    if sort_mode == "Önemlilik ↓":
        # Highest priority first; unscored items last. Price breaks equal-score ties.
        view = view.sort_values(["priority_score", "deal_price"], ascending=[False, True], na_position="last")
    elif sort_mode == "Fiyat ↑":
        view = view.sort_values(["deal_price", "priority_score"], ascending=[True, False], na_position="last")
    elif sort_mode == "Fiyat ↓":
        view = view.sort_values(["deal_price", "priority_score"], ascending=[False, False], na_position="last")
    elif sort_mode in ("Birim fiyat ↑", "Birim fiyat ↓"):
        # Missing/ambiguous unit prices are always last. €/kg and €/L are separate
        # measures, so this is most meaningful after choosing a product category.
        view = view.copy()
        view["_sort_unit_price"] = [
            normalized_unit_price(r.deal_price, r.unit_size, r.price_per_kg_or_l)[0]
            for r in view.itertuples()
        ]
        ascending = sort_mode == "Birim fiyat ↑"
        view = view.sort_values(
            ["_sort_unit_price", "deal_price"], ascending=[ascending, True], na_position="last"
        )
    elif sort_mode == "En yeni":
        view = view.sort_values(["_date", "priority_score", "deal_price"], ascending=[False, False, True], na_position="last")
    elif sort_mode == "İsim A-Z":
        view = view.sort_values(["product_name_tr", "deal_price"], ascending=[True, True], key=lambda col: col.str.casefold() if col.name == "product_name_tr" else col, na_position="last")
    render_rows(view)

buttons = st.columns(5 if st.session_state.dirty else 4, vertical_alignment="center")
k = 0
if st.session_state.dirty:
    with buttons[k]:
        st.markdown('<span id="floating-bar-marker" class="layout-marker"></span>', unsafe_allow_html=True)
        if st.button("💾", help="Beğenileri kaydet"):
            try:
                save_sheet(st.session_state.df); st.session_state.dirty = set(); st.toast("Kaydedildi")
            except Exception as e:
                st.error(str(e))
    k += 1
with buttons[k]:
    if k == 0:
        st.markdown('<span id="floating-bar-marker" class="layout-marker"></span>', unsafe_allow_html=True)
    if st.button("📤", help="Broşür yükle"):
        upload_dialog()
with buttons[k+1]:
    if st.button("✨", help="Puanla", disabled=df.empty):
        score_dialog()
with buttons[k+2]:
    if st.button("⚙️", help="Yönetim"):
        manage_dialog()
with buttons[k+3]:
    if st.button("↩️" if st.session_state.liked_view else "❤️", help="Beğenilenler"):
        st.session_state.liked_view = not st.session_state.liked_view
        st.session_state.show_all = False
        st.rerun()

# Processing dialogs are called in a separate full rerun so the confirmation widgets disappear.
if st.session_state.get("upload_job") and st.session_state.upload_stage == 2:
    processing_dialog()
elif st.session_state.get("score_job") or st.session_state.get("score_active"):
    scoring_dialog()
