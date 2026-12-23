"""Market Indirimleri - Streamlit / Google Sheets / Gemini.
Run: streamlit run market_indirimleri.py
"""
import hashlib
import html
import math
import random
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Optional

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
SCORE_WORKERS = 4
SCORE_BATCH = 24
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


def call_ai(model, contents, schema, max_tokens=8192):
    last = None
    for attempt in range(MAX_ATTEMPTS):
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
            if not transient or attempt == MAX_ATTEMPTS - 1:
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
CRITICAL: Return only products with a clearly visible final CASH price of at least EUR 0.10. Never infer or invent a price.
Skip coupon-only, loyalty points, stamps, free with points, deposit/Pfand, zero-price rewards, 'gratis' without a payable offer, crossed-out regular prices, and items without explicit cash price.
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
    for i in sorted(results):
        for item in results[i]:
            d = item.model_dump()
            price = price_number(d["deal_price"])
            if price is None or price < MIN_PRICE or not str(d["product_name_tr"]).strip():
                continue
            d["deal_price"] = round(price, 2)
            d["category"] = norm_category(d["category"])
            val, unit = normalized_unit_price(price, d["unit_size"], d["price_per_kg_or_l"])
            d["price_per_kg_or_l"] = f"€{val:.2f}/{unit}" if val is not None else ""
            d["source_page"] = i + 1  # PDF page number from PyMuPDF, not Gemini.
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


def candidate_context(df, idx, limit=7):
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


def score_dataframe(df, active, all_dates, only_unscored, progress, selected_categories=None):
    out = df.copy()
    if not all_dates:
        start, end = active - timedelta(days=14), active + timedelta(days=13)
        eligible = out.index[out["_date"].apply(lambda d: d is not None and start <= d <= end)].tolist()
    else:
        eligible = out.index.tolist()
    if selected_categories is not None:
        eligible = [i for i in eligible if out.at[i, "category"] in selected_categories]
    if only_unscored:
        eligible = [i for i in eligible if pd.isna(out.at[i, "priority_score"])]
    auto, targets = 0, []
    for i in eligible:
        reason = auto_filter(out.loc[i])
        if reason:
            out.at[i, "priority_score"] = 5
            out.at[i, "score_reason_tr"] = reason
            auto += 1
        else:
            targets.append(i)
    # Product families stay together where possible, while global per-row comparisons are included.
    groups = []
    for cat in CATEGORIES[1:]:
        cat_ids = [i for i in targets if out.at[i, "category"] == cat]
        cat_ids.sort(key=lambda i: " ".join(sorted(tokens(out.at[i, "product_name_tr"]))))
        groups.extend((cat, cat_ids[k:k+SCORE_BATCH]) for k in range(0, len(cat_ids), SCORE_BATCH))
    def worker(cat, ids):
        model = STRONG if cat in ("Et ve Balık", "Meyve ve Sebze") else LITE
        successes, errors = {}, {}
        def recurse(part):
            if not part:
                return
            text = []
            for i in part:
                r = out.loc[i]
                text.append(f"ID {i} | {r['market']} | {r['folder_date']} | {r['product_name_tr']} / {r['original_name']} | €{r['deal_price']:.2f} {r['unit_size']} | {unit_text(r)}\nMEAT QUALITY/VALUE: {meat_value_context(r)}\nCOMPARABLE CANDIDATES:\n{candidate_context(out, i)}")
            prompt = PREFERENCES + "\nReturn exactly one score per ID.\n\n" + "\n\n".join(text)
            try:
                result = call_ai(model, [prompt], Scores, 12000)
                expected = set(part)
                for s in result.scores:
                    if s.row_index in expected:
                        successes[s.row_index] = (s.priority_score, s.score_reason_tr.strip())
                missing = [i for i in part if i not in successes]
                if missing:
                    if len(missing) == len(part) and len(part) > 1:
                        mid = len(part)//2
                        recurse(part[:mid]); recurse(part[mid:])
                    elif len(missing) < len(part):
                        recurse(missing)
                    else:
                        errors[part[0]] = "Model ürüne puan döndürmedi"
            except Exception as e:
                if len(part) > 1:
                    mid = len(part)//2
                    recurse(part[:mid]); recurse(part[mid:])
                else:
                    errors[part[0]] = str(e)[:100]
        recurse(ids)
        return successes, errors
    failures = {}
    with ThreadPoolExecutor(max_workers=min(SCORE_WORKERS, max(1, len(groups)))) as pool:
        futures = [pool.submit(worker, cat, ids) for cat, ids in groups]
        for n, fut in enumerate(as_completed(futures), 1):
            scored, errors = fut.result()
            for i, (score, reason) in scored.items():
                out.at[i, "priority_score"] = score
                out.at[i, "score_reason_tr"] = reason
            failures.update(errors)
            progress.progress(n / len(groups), text=f"Puanlama: {n}/{len(groups)} grup; {len(failures)} hata")
    # Enforce hard thresholds after all model responses, including liked items.
    for idx in eligible:
        rule_reason = auto_filter(out.loc[idx])
        if rule_reason and pd.notna(out.at[idx, "priority_score"]) and out.at[idx, "priority_score"] > 5:
            out.at[idx, "priority_score"] = 5.0
            out.at[idx, "score_reason_tr"] = rule_reason
    return out, {"ai": len(targets)-len(failures), "auto": auto, "failed": failures, "target": len(targets)}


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
    st.info(f"{len(subset)} ürün değerlendirilecek. Model: 3.1 Flash-Lite.")
    if st.button("Onayla ve Puanla", type="primary", disabled=subset.empty or not selected_categories, use_container_width=True):
        st.session_state.score_job = (all_dates, only_unscored, selected_categories)
        st.rerun()

@st.dialog("Puanlama Devam Ediyor", dismissible=False)
def scoring_dialog():
    # Consume once before running: a rerun must not restart the same job.
    job = st.session_state.score_job
    st.session_state.score_job = None
    if not job:
        st.rerun()
        return
    all_dates, only_unscored, selected_categories = job
    progress = st.progress(0, text="Fiyatlar karşılaştırılıyor...")
    try:
        scored, report = score_dataframe(st.session_state.df, st.session_state.day, all_dates, only_unscored, progress, selected_categories)
        save_sheet(scored)
        refresh()
        # Confirm that Sheets actually returned the scores we just wrote.
        expected_scores = scored["priority_score"].notna().sum()
        observed_scores = st.session_state.df["priority_score"].notna().sum()
        if observed_scores < expected_scores:
            raise RuntimeError(f"Kaydedilen puanlar Google Sheets'ten geri okunamadı ({observed_scores}/{expected_scores}).")
        st.session_state.report = report
        st.session_state.score_job = None
        st.session_state.toast = f"{report['ai']} AI + {report['auto']} otomatik puanlandı. {len(report['failed'])} başarısız."
        st.rerun()
    except Exception as e:
        st.session_state.score_job = None
        st.error(str(e))
        if st.button("Kapat"):
            st.rerun()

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
- **Eşzamanlı PDF sayfası:** `{PARSE_WORKERS}`; **puanlama grubu:** `{SCORE_WORKERS}`.
- **PDF sayfa filtresi:** Son `{SKIP_LAST_PAGES}` sayfa her zaman atlanır.
- **Puanlama grup büyüklüğü:** `{SCORE_BATCH}`; **API denemesi:** en fazla `{MAX_ATTEMPTS}`.
- **Tek API isteği zaman aşımı:** `45 saniye`.
- **Minimum kabul edilen ürün fiyatı:** `€{MIN_PRICE:.2f}`. Altındaki fiyatlar kaydedilmez.
- **Puanlama kapsamı:** seçilen kategoriler, aktif tarih ±14/13 gün veya tüm broşürler.
- **Başarısız puanlar:** yeniden denenir; çözülemeyenler raporlanır.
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

if st.session_state.report and st.session_state.report["failed"]:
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
            suffix = f" ({unit_price_label})" if unit_price_label else ""
            label = f"**{score}** | {r['product_name_tr']} | **€{r['deal_price']:.2f}** {r['unit_size']}{suffix}"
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
elif st.session_state.get("score_job"):
    scoring_dialog()
