"""Official Lidl Slovakia structured web offers + endpoints.leaflets.schwarz metadata."""

from __future__ import annotations

import datetime as dt
import html as htmllib
import json
import re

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
    # Name classifier catches obvious Lidl backend misfilings (e.g. Kurča celé under dairy, Kapor under vegetables)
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
    # Normalize "1 kg = 6,72/PP" -> "6,72 €/kg (PP)"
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

    # Fallback: parse badge text like "V predajniach iba 10.12. - 13.12."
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


def scrape_lidl(today: dt.date | None = None) -> StoreResult:
    today = today or dt.date.today()
    print("[Lidl] Zisťujem aktuálny leták z endpoints.leaflets.schwarz...", flush=True)
    leaflet_title, leaflet_validity, leaflet_pdf_url = _discover_active_leaflet(today)

    # Discover dynamic store promo links + main food category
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

                raw_title = clean_whitespace(obj.get("fullTitle") or obj.get("title") or "")
                name = re.sub(r"^[-–•]+\s*", "", raw_title).strip()
                if not name or is_non_food_name(name):
                    continue

                vf, vt, end_date = _extract_validity(obj, today)
                # Skip expired offers
                if end_date is not None and end_date < today:
                    continue

                price_obj = obj.get("price") or {}
                price = price_obj.get("price")
                old_price = price_obj.get("oldPrice")
                disc_obj = price_obj.get("discount") or {}
                disc_pct = disc_obj.get("percentageDiscount")
                if isinstance(disc_pct, (int, float)) and disc_pct > 0:
                    disc_pct = int(round(disc_pct))
                else:
                    disc_pct = None

                packaging = clean_whitespace((price_obj.get("packaging") or {}).get("text") or "")
                unit_price = _format_base_price(price_obj.get("basePrice"))

                # Lidl Plus offer details
                lp_list = obj.get("lidlPlus") or []
                loyalty_price: float | None = None
                loyalty_note = ""
                if lp_list:
                    lp0 = lp_list[0]
                    lp_price_obj = lp0.get("price") or {}
                    loyalty_price = lp_price_obj.get("price")
                    lp_text = clean_whitespace(lp0.get("lidlPlusText") or "s Lidl Plus")
                    lp_hi = clean_whitespace(lp0.get("highlightText") or "")
                    loyalty_note = f"{lp_text} ({lp_hi})" if lp_hi else lp_text
                    if not packaging:
                        packaging = clean_whitespace((lp_price_obj.get("packaging") or {}).get("text") or "")
                    if not unit_price:
                        unit_price = _format_base_price(lp_price_obj.get("basePrice"))
                    if disc_pct is None and lp_hi:
                        m_pct = re.search(r"-(\d+)\s*%", lp_hi)
                        if m_pct:
                            disc_pct = int(m_pct.group(1))

                if price is None and loyalty_price is None:
                    continue

                if not packaging:
                    packaging = extract_packaging_from_text(name)

                # Compute discount if missing and both prices exist
                if disc_pct is None and old_price and price and old_price > price:
                    disc_pct = int(round((1.0 - price / old_price) * 100))

                if not unit_price:
                    unit_price = compute_unit_price(price if price is not None else loyalty_price, packaging)

                won_cat = (obj.get("keyfacts") or {}).get("wonCategoryPrimary") or ""
                cat = _map_lidl_category(won_cat, name)

                offers.append(
                    Offer(
                        store="Lidl",
                        name=name,
                        category=cat,
                        packaging=packaging,
                        price=float(price) if price is not None else None,
                        old_price=float(old_price) if old_price is not None else None,
                        unit_price=unit_price,
                        discount_pct=disc_pct,
                        valid_from=vf,
                        valid_to=vt,
                        loyalty_price=float(loyalty_price) if loyalty_price is not None else None,
                        loyalty_note=loyalty_note,
                    )
                )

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
