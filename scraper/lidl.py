"""Official Lidl Slovakia structured web offers + endpoints.leaflets.schwarz metadata."""

from __future__ import annotations

import datetime as dt
import html as htmllib
import json
import re
from typing import Any

from .http_client import fetch_json, fetch_text
from .models import (
    Offer,
    StoreResult,
    classify_food_category,
    clean_whitespace,
    compute_unit_price,
    extract_packaging_from_text,
    get_sk_tz,
    is_non_food_name,
)

TZ_SK = get_sk_tz()
LIDL_FOOD_URL = "https://www.lidl.sk/c/jedlo-a-napoje/s10068374"
LIDL_LEAFLET_OVERVIEW_URL = "https://www.lidl.sk/c/online-letak/s10008489"
SCHWARZ_FLYER_API = "https://endpoints.leaflets.schwarz/v4/flyer"

# Matches regular discount badge texts such as "Ušetri -25%", "Ušetri* -45 ﹪", "Zľava 30 %", "-25 %"
DISCOUNT_BADGE_RE = re.compile(
    r"(?:(?:ušetri|zľava|zlava)\*?\s*-?\s*|\B-\s*)(\d{1,2})\s*[%﹪]",
    re.IGNORECASE,
)


def extract_discount_pct_from_text(text: str | None) -> int | None:
    """Extract a 1..99 discount percentage from a discount badge/label string."""
    if not text:
        return None
    cleaned = clean_whitespace(text)
    m = DISCOUNT_BADGE_RE.search(cleaned)
    if not m:
        return None
    pct = int(m.group(1))
    return pct if 1 <= pct <= 99 else None


def _get_default_region_price(obj: dict[str, Any]) -> dict[str, Any]:
    """Return the default SK region currentPrice dict from regionsPrices/regionsV2."""
    regions_prices = obj.get("regionsPrices") or {}
    if not isinstance(regions_prices, dict) or not regions_prices:
        return {}

    region_price_id: str | None = None
    regions_v2 = obj.get("regionsV2") or {}
    if isinstance(regions_v2, dict):
        for rinfo in regions_v2.values():
            if isinstance(rinfo, dict) and rinfo.get("isDefault"):
                rid = rinfo.get("regionPriceId")
                if rid is not None and str(rid) in regions_prices:
                    region_price_id = str(rid)
                    break

    if region_price_id is None:
        region_price_id = "1" if "1" in regions_prices else next(iter(regions_prices))

    entry = regions_prices.get(region_price_id) or {}
    return entry.get("currentPrice") or {}


def _extract_regular_discount_pct(
    obj: dict[str, Any],
    price: float | None,
    old_price: float | None,
) -> int | None:
    """Extract regular (non-Lidl-Plus) discount percentage from all official Lidl sources.

    Priority:
      1. Numeric `percentageDiscount` in `price.discount` or `regionsPrices.<default>.currentPrice.discount`
      2. Strikethrough price calculation (`oldPrice` / `deletedPrice` vs `price`)
      3. Text discount badges (`discountText`, `bargainHintText`, `ribbons`) matching
         e.g. "Ušetri -25%", "Ušetri* -45 ﹪", "Zľava 20 %", "-35 %"
    """
    if price is None:
        # Lidl Plus-only offer (no regular store price) -> do not report in regular Zľava column
        return None

    price_obj = obj.get("price") or {}
    disc_obj = price_obj.get("discount") or {}
    region_cp = _get_default_region_price(obj)
    region_disc = region_cp.get("discount") or {}

    # 1. Explicit numeric percentageDiscount
    for d_src in (disc_obj, region_disc):
        pct = d_src.get("percentageDiscount")
        if isinstance(pct, (int, float)) and 1 <= round(pct) <= 99:
            return int(round(pct))

    # 2. Strikethrough old/deleted price vs regular promo price
    eff_old = old_price
    if eff_old is None:
        for cand in (
            disc_obj.get("deletedPrice"),
            region_cp.get("oldPrice"),
            region_disc.get("deletedPrice"),
        ):
            if isinstance(cand, (int, float)) and cand > price:
                eff_old = float(cand)
                break
    if eff_old is not None and eff_old > price > 0:
        pct = int(round((1.0 - price / eff_old) * 100))
        if 1 <= pct <= 99:
            return pct

    # 3. Text discount badges (e.g. "Ušetri -25%", "Ušetri* -45 ﹪", "-30%")
    text_candidates: list[str] = []
    for d_src in (disc_obj, region_disc):
        for key in ("discountText", "bargainHintText"):
            val = d_src.get(key)
            if isinstance(val, str) and val.strip():
                text_candidates.append(val)

    for ribbon in obj.get("ribbons") or []:
        if isinstance(ribbon, dict):
            val = ribbon.get("text")
            if isinstance(val, str) and val.strip():
                text_candidates.append(val)
        elif isinstance(ribbon, str) and ribbon.strip():
            text_candidates.append(ribbon)

    for txt in text_candidates:
        pct = extract_discount_pct_from_text(txt)
        if pct is not None:
            return pct

    return None


def _discover_active_leaflet(today: dt.date) -> tuple[str, str, str]:
    """Return (leaflet_title, validity_str, pdf_url) from endpoints.leaflets.schwarz."""
    try:
        overview_html = fetch_text(LIDL_LEAFLET_OVERVIEW_URL, timeout=15)
        slugs = sorted(
            set(re.findall(r"/l/sk/letak/(online-letak-platny-od-[0-9\-]+)/", overview_html))
        )
        if not slugs:
            home_html = fetch_text("https://www.lidl.sk/", timeout=15)
            slugs = sorted(
                set(re.findall(r"/l/sk/letak/(online-letak-platny-od-[0-9\-]+)/", home_html))
            )

        best_fallback: tuple[str, str, str] = ("", "", "")
        for slug in slugs:
            try:
                data = fetch_json(
                    f"{SCHWARZ_FLYER_API}?flyer_identifier={slug}&region_id=0&region_code=0",
                    timeout=15,
                )
            except Exception:
                continue
            flyer = data.get("flyer") or {}
            start_s = flyer.get("offerStartDate") or flyer.get("startDate") or ""
            end_s = flyer.get("offerEndDate") or flyer.get("endDate") or ""
            pdf_url = flyer.get("pdfUrl") or flyer.get("flyerUrlAbsolute") or ""
            title = clean_whitespace(f"{flyer.get('name', 'Aktuálny leták')} – {flyer.get('title', '')}")

            validity = ""
            if start_s and end_s:
                try:
                    d1 = dt.date.fromisoformat(start_s[:10])
                    d2 = dt.date.fromisoformat(end_s[:10])
                    validity = f"{d1.strftime('%d.%m.%Y')} – {d2.strftime('%d.%m.%Y')}"
                    if not best_fallback[0]:
                        best_fallback = (title, validity, pdf_url)
                    if d1 <= today <= d2:
                        return title, validity, pdf_url
                except ValueError:
                    pass
            elif not best_fallback[0]:
                best_fallback = (title, validity, pdf_url)
        return best_fallback
    except Exception:
        return ("", "", "")


def _map_lidl_category(won_cat: str, name: str) -> str:
    by_name = classify_food_category(name)
    if by_name in ("Ryby a morské plody", "Mäso a hydina", "Údeniny a lahôdky", "Alkoholické nápoje"):
        return by_name
    low = (won_cat or "").lower()
    if "ryby" in low or "morské" in low:
        return "Ryby a morské plody"
    if "mäso" in low or "hydina" in low:
        return "Mäso a hydina"
    if "údenin" in low or "salám" in low:
        return "Údeniny a lahôdky"
    if "ovocie" in low or "zelenina" in low:
        return "Ovocie a zelenina"
    if "pekáreň" in low or "pečivo" in low:
        return "Pečivo"
    if "mlieč" in low or "syry" in low or "vajcia" in low:
        return "Mliečne výrobky a syry"
    if "víno" in low or "pivo" in low or "liehovin" in low or "alkohol" in low:
        return "Alkoholické nápoje"
    if "nápoje" in low:
        return by_name if by_name != "Ostatné potraviny" else "Nealkoholické nápoje"
    if "sladkosti" in low or "snack" in low or "čokolád" in low:
        return "Cukrovinky a pochutiny"
    if "mrazen" in low:
        return "Mrazené potraviny"
    if "oleje" in low or "dochucovadl" in low or "omáčky" in low:
        return "Dochucovadlá a oleje"
    if "káva" in low or "čaj" in low:
        return "Káva a čaj"
    return by_name


def _format_base_price(bp_obj: dict | None) -> str:
    if not bp_obj:
        return ""
    txt = clean_whitespace(bp_obj.get("text") or "")
    if not txt:
        return ""
    m_pp = re.match(r"1\s*(kg|l)\s*=\s*([0-9,]+)\s*/\s*PP$", txt, re.I)
    if m_pp:
        return f"{m_pp.group(2)} €/{m_pp.group(1).lower()} (PP)"
    m_std = re.match(r"1\s*(kg|l)\s*=\s*([0-9,]+)\s*€?$", txt, re.I)
    if m_std:
        return f"{m_std.group(2)} €/{m_std.group(1).lower()}"
    if "€" not in txt:
        txt = f"{txt} €"
    return txt


def _extract_validity(obj: dict, today: dt.date) -> tuple[str, str, dt.date | None]:
    sa = obj.get("stockAvailability") or {}
    v2 = sa.get("badgeInfoV2") or []
    for entry in v2:
        vf_ts = entry.get("validFrom")
        vt_ts = entry.get("validUntil")
        if isinstance(vf_ts, (int, float)) and isinstance(vt_ts, (int, float)):
            d1 = dt.datetime.fromtimestamp(vf_ts, tz=TZ_SK).date()
            d2 = dt.datetime.fromtimestamp(vt_ts, tz=TZ_SK).date()
            return d1.strftime("%d.%m.%Y"), d2.strftime("%d.%m.%Y"), d2

    badges = (sa.get("badgeInfo") or {}).get("badges") or []
    for b in badges:
        txt = b.get("text") or ""
        m = re.search(r"(\d{1,2})\.(\d{1,2})\.\s*[-–]\s*(\d{1,2})\.(\d{1,2})\.", txt)
        if m:
            d1_day, d1_mon, d2_day, d2_mon = map(int, m.groups())
            y1 = today.year
            y2 = today.year + (1 if d2_mon < d1_mon else 0)
            try:
                d1 = dt.date(y1, d1_mon, d1_day)
                d2 = dt.date(y2, d2_mon, d2_day)
                return d1.strftime("%d.%m.%Y"), d2.strftime("%d.%m.%Y"), d2
            except ValueError:
                pass
    return "", "", None


def parse_lidl_item(obj: dict[str, Any], today: dt.date) -> Offer | None:
    """Parse a single Lidl `data-grid-data` JSON dict into a normalized Offer."""
    if obj.get("category") != "Food":
        return None

    raw_title = clean_whitespace(obj.get("fullTitle") or obj.get("title") or "")
    name = re.sub(r"^[-–•]+\s*", "", raw_title).strip()
    if not name or is_non_food_name(name):
        return None

    vf, vt, end_date = _extract_validity(obj, today)
    if end_date is not None and end_date < today:
        return None

    price_obj = obj.get("price") or {}
    raw_price = price_obj.get("price")
    price = float(raw_price) if isinstance(raw_price, (int, float)) else None

    raw_old = price_obj.get("oldPrice")
    old_price = float(raw_old) if isinstance(raw_old, (int, float)) else None

    packaging = clean_whitespace((price_obj.get("packaging") or {}).get("text") or "")
    unit_price = _format_base_price(price_obj.get("basePrice"))

    # Regular discount only (never mixes in Lidl Plus highlightText, never invents old_price)
    disc_pct = _extract_regular_discount_pct(obj, price=price, old_price=old_price)

    # Lidl Plus offer details stay cleanly separated in loyalty fields
    lp_list = obj.get("lidlPlus") or []
    loyalty_price: float | None = None
    loyalty_note = ""
    if lp_list:
        lp0 = lp_list[0]
        lp_price_obj = lp0.get("price") or {}
        raw_lp = lp_price_obj.get("price")
        if isinstance(raw_lp, (int, float)):
            loyalty_price = float(raw_lp)
        lp_text = clean_whitespace(lp0.get("lidlPlusText") or "s Lidl Plus")
        lp_hi = clean_whitespace(lp0.get("highlightText") or "")
        loyalty_note = f"{lp_text} ({lp_hi})" if lp_hi else lp_text
        if not packaging:
            packaging = clean_whitespace((lp_price_obj.get("packaging") or {}).get("text") or "")
        if not unit_price:
            unit_price = _format_base_price(lp_price_obj.get("basePrice"))

    if price is None and loyalty_price is None:
        return None

    if not packaging:
        packaging = extract_packaging_from_text(name)

    if not unit_price:
        unit_price = compute_unit_price(price if price is not None else loyalty_price, packaging)

    won_cat = (obj.get("keyfacts") or {}).get("wonCategoryPrimary") or ""
    cat = _map_lidl_category(won_cat, name)

    return Offer(
        store="Lidl",
        name=name,
        category=cat,
        packaging=packaging,
        price=price,
        old_price=old_price,
        unit_price=unit_price,
        discount_pct=disc_pct,
        valid_from=vf,
        valid_to=vt,
        loyalty_price=loyalty_price,
        loyalty_note=loyalty_note,
    )


def scrape_lidl(today: dt.date | None = None) -> StoreResult:
    today = today or dt.date.today()
    print("[Lidl] Zisťujem aktuálny leták z endpoints.leaflets.schwarz...", flush=True)
    leaflet_title, leaflet_validity, leaflet_pdf_url = _discover_active_leaflet(today)

    urls_to_crawl = [LIDL_FOOD_URL]
    try:
        home_html = fetch_text("https://www.lidl.sk/", timeout=15)
        for path in sorted(set(re.findall(r'href="(/c/store/[^"]+/[as]\d+)"', home_html))):
            full = f"https://www.lidl.sk{path}"
            if full not in urls_to_crawl:
                urls_to_crawl.append(full)
    except Exception:
        pass

    seen_ids: set[str] = set()
    offers: list[Offer] = []

    for base_url in urls_to_crawl:
        offset = 0
        while offset <= 120:
            url = f"{base_url}?offset={offset}" if offset else base_url
            try:
                page_html = fetch_text(url, timeout=15)
            except Exception:
                break

            grid_raw = re.findall(r'data-grid-data="([^"]+)"', page_html)
            if not grid_raw:
                break

            for raw_item in grid_raw:
                try:
                    obj = json.loads(htmllib.unescape(raw_item))
                except json.JSONDecodeError:
                    continue

                if obj.get("category") != "Food":
                    continue

                pid = str(obj.get("erpNumber") or obj.get("productId") or obj.get("canonicalPath") or "")
                if pid in seen_ids:
                    continue
                seen_ids.add(pid)

                offer = parse_lidl_item(obj, today=today)
                if offer is not None:
                    offers.append(offer)

            if len(grid_raw) < 12:
                break
            offset += 12

        print(f"[Lidl] Spracované {base_url}: spolu {len(offers)} aktuálnych potravinových akcií", flush=True)

    return StoreResult(
        slug="lidl",
        display_name="Lidl Slovensko",
        source_label="lidl.sk (oficiálne webové akcie) + endpoints.leaflets.schwarz (PDF leták)",
        source_url=LIDL_FOOD_URL,
        offers=offers,
        leaflet_title=leaflet_title,
        leaflet_validity=leaflet_validity,
        leaflet_pdf_url=leaflet_pdf_url,
        notes=[
            "Lidl na webe zverejňuje v štruktúrovanej forme výber TOP týždenných potravinových akcií; kompletný grafický leták je dostupný v PDF odkaze vyššie."
        ],
    )
