"""Official BILLA Slovakia JSON API scraper (billa.sk/api/product-discovery)."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from .http_client import fetch_json, fetch_text
from .models import (
    Offer,
    StoreResult,
    classify_food_category,
    clean_whitespace,
    compute_unit_price,
    is_non_food_name,
)

BASE_API = "https://www.billa.sk/api/product-discovery"

NON_FOOD_BILLA_CATEGORIES = {
    "hair",
    "oral",
    "body",
    "cleaning",
    "toilet paper",
    "tissues",
    "kitchen towels",
    "baby diapers",
    "cat food",
    "dog food",
    "laundry",
    "cosmetics",
    "pet food",
    "household",
    "paper",
    "stationery",
    "non food",
    "feminine hygiene",
    "shaving",
    "skin care",
    "dishwashing",
    "air fresheners",
    "detergents",
    "baby care",
}

BILLA_CATEGORY_MAP = {
    "fruits": "Ovocie a zelenina",
    "vegetables": "Ovocie a zelenina",
    "pork": "Mäso a hydina",
    "beef": "Mäso a hydina",
    "poultry": "Mäso a hydina",
    "special meat": "Mäso a hydina",
    "preserved meat": "Údeniny a lahôdky",
    "cold buffet cheese": "Mliečne výrobky a syry",
    "yogurt": "Mliečne výrobky a syry",
    "milk based drinks": "Mliečne výrobky a syry",
    "smotana & tvaroh": "Mliečne výrobky a syry",
    "hard cheese": "Mliečne výrobky a syry",
    "soft cheese (molded)": "Mliečne výrobky a syry",
    "fresh cheese": "Mliečne výrobky a syry",
    "processed cheese": "Mliečne výrobky a syry",
    "cheese spreads": "Mliečne výrobky a syry",
    "butter, margarine & cream": "Mliečne výrobky a syry",
    "milk": "Mliečne výrobky a syry",
    "dessert": "Mliečne výrobky a syry",
    "preserved fish": "Ryby a morské plody",
    "frozen fish": "Ryby a morské plody",
    "rolls": "Pečivo",
    "bread": "Pečivo",
    "dough and fresh pastry products": "Pečivo",
    "sweet snacks b&b": "Pečivo",
    "salty snacks b&b": "Pečivo",
    "baking products": "Trvanlivé potraviny",
    "preserved fruit": "Trvanlivé potraviny",
    "preserved vegetables": "Trvanlivé potraviny",
    "flour&starch": "Trvanlivé potraviny",
    "pasta": "Trvanlivé potraviny",
    "rice": "Trvanlivé potraviny",
    "sugar": "Trvanlivé potraviny",
    "oil": "Dochucovadlá a oleje",
    "frozen fruit&vegetables": "Mrazené potraviny",
    "ice cream": "Mrazené potraviny",
    "waffers": "Cukrovinky a pochutiny",
    "candies": "Cukrovinky a pochutiny",
    "choco tablets": "Cukrovinky a pochutiny",
    "choco bars": "Cukrovinky a pochutiny",
    "nut snacks": "Cukrovinky a pochutiny",
    "popcorn": "Cukrovinky a pochutiny",
    "juices": "Nealkoholické nápoje",
    "coffee": "Káva a čaj",
    "tea": "Káva a čaj",
    "wine": "Alkoholické nápoje",
    "sparkling wine": "Alkoholické nápoje",
    "spirits": "Alkoholické nápoje",
    "beer": "Alkoholické nápoje",
}


def _billa_week_dates(iso_year: int, iso_week: int) -> tuple[str, str]:
    """BILLA SK weekly leaflets run Wednesday (day 3) to next Tuesday (day 2)."""
    wednesday = dt.date.fromisocalendar(iso_year, iso_week, 3)
    tuesday = wednesday + dt.timedelta(days=6)
    return wednesday.strftime("%d.%m.%Y"), tuesday.strftime("%d.%m.%Y")


def _discover_active_kw(today: dt.date) -> tuple[str, str, str, str]:
    """Return (slug, label, valid_from, valid_to) for the currently active BILLA leaflet week."""
    # Wed–Sun -> current ISO week; Mon–Tue -> previous week's Wed–Tue leaflet is still active
    ref_day = today if today.weekday() >= 2 else (today - dt.timedelta(days=2))
    iso_year, iso_week, _ = ref_day.isocalendar()
    preferred_slug = f"kw-{iso_week:02d}{iso_year}"

    # Verify against API
    try:
        probe = fetch_json(f"{BASE_API}/categories/{preferred_slug}/products?pageSize=1&page=0")
        if probe.get("total", 0) > 0:
            vf, vt = _billa_week_dates(iso_year, iso_week)
            return preferred_slug, f"KW {iso_week:02d}/{iso_year}", vf, vt
    except Exception:
        pass

    # Fallback: discover available kw-* slugs from leaflet-99000000
    data = fetch_json(f"{BASE_API}/categories/leaflet-99000000/products?pageSize=60&page=0")
    candidates: dict[str, tuple[int, int, str]] = {}
    for item in data.get("results", []):
        for path in item.get("parentCategories", []):
            if len(path) >= 2 and path[0].get("slug") == "leaflet-99000000":
                slug = path[1].get("slug", "")
                m = re.match(r"kw-(\d{2})(\d{4})$", slug)
                if m:
                    wk, yr = int(m.group(1)), int(m.group(2))
                    candidates[slug] = (yr, wk, path[1].get("name", slug.upper()))

    if not candidates:
        vf, vt = _billa_week_dates(iso_year, iso_week)
        return "leaflet-99000000", "Aktuálny leták", vf, vt

    # Pick earliest active or closest week
    best_slug = min(candidates, key=lambda s: (candidates[s][0], candidates[s][1]))
    yr, wk, label = candidates[best_slug]
    vf, vt = _billa_week_dates(yr, wk)
    return best_slug, label, vf, vt


def _discover_pdf_url() -> str:
    try:
        html = fetch_text("https://www.billa.sk/letaky-a-akcie/letaky", timeout=15)
        m = re.search(r"https://view\.publitas\.com/\d+/\d+/pdfs/[^\"'\s<>]+?\.pdf", html)
        if m:
            return m.group(0)
    except Exception:
        pass
    return ""


def _format_packaging(amount: Any, vol: str | None) -> str:
    if not amount and not vol:
        return ""
    amt_str = str(amount or "").strip()
    unit = (vol or "").strip().lower()
    try:
        num = float(amt_str.replace(",", "."))
        if unit == "g" and num >= 1000 and num % 1000 == 0:
            return f"{int(num // 1000)} kg"
        if unit == "ml" and num >= 1000 and num % 1000 == 0:
            return f"{int(num // 1000)} l"
        if num.is_integer():
            return f"{int(num)} {unit}".strip()
        return f"{num:g}".replace(".", ",") + (f" {unit}" if unit else "")
    except ValueError:
        return clean_whitespace(f"{amt_str} {unit}")


def _clean_billa_name(raw_name: str) -> str:
    name = clean_whitespace(raw_name)
    # Remove trailing internal cutting/article codes like "ROZRAB71/175026", "-84/175438", " 176330"
    name = re.sub(r"\s*ROZRAB\d+/\d+\b", "", name, flags=re.I)
    name = re.sub(r"\s*ROZRÁBKA\b", "", name, flags=re.I)
    name = re.sub(r"-\d{1,3}/\d{5,6}\b", "", name)
    name = re.sub(r"\s+\d{6}\b", "", name)
    name = re.sub(r"^KU\s+", "", name)
    name = clean_whitespace(name)
    # Normalize ALL-CAPS strings into readable casing while keeping units lowercase
    letters = [c for c in name if c.isalpha()]
    if letters and sum(1 for c in letters if c.isupper()) / len(letters) > 0.85:
        name = name.capitalize()
        name = re.sub(r"\b(\d+(?:[,\.]\d+)?)\s*(G|KG|ML|L|KS)\b", lambda m: f"{m.group(1)} {m.group(2).lower()}", name, flags=re.I)
    return name


def _map_billa_category(item: dict[str, Any], name: str) -> str | None:
    """Return Slovak category or None if item is non-food."""
    non_leaflet_tops: list[str] = []
    for path in item.get("parentCategories", []):
        if path and path[0].get("name") != "LEAFLET":
            non_leaflet_tops.append(path[0].get("name", ""))

    for top in non_leaflet_tops:
        low = top.strip().lower()
        if low in NON_FOOD_BILLA_CATEGORIES:
            return None
        if low in BILLA_CATEGORY_MAP:
            if is_non_food_name(name):
                return None
            return BILLA_CATEGORY_MAP[low]

    if is_non_food_name(name):
        return None
    return classify_food_category(name)


def scrape_billa(today: dt.date | None = None) -> StoreResult:
    today = today or dt.date.today()
    kw_slug, kw_label, valid_from, valid_to = _discover_active_kw(today)
    pdf_url = _discover_pdf_url()
    print(f"[Billa] Sťahujem {kw_label} ({kw_slug}, platnosť {valid_from} – {valid_to})...", flush=True)

    offers: list[Offer] = []
    seen_skus: set[str] = set()
    page = 0
    page_size = 200
    skipped_non_food = 0
    skipped_non_promo = 0

    while True:
        url = f"{BASE_API}/categories/{kw_slug}/products?pageSize={page_size}&page={page}"
        data = fetch_json(url)
        results = data.get("results", [])
        total = data.get("total", 0)
        if not results:
            break

        for item in results:
            sku = str(item.get("sku") or item.get("productId") or "")
            if sku and sku in seen_skus:
                continue
            if sku:
                seen_skus.add(sku)

            raw_name = item.get("name") or ""
            if not raw_name:
                continue

            name = _clean_billa_name(raw_name)
            cat = _map_billa_category(item, name)
            if cat is None:
                skipped_non_food += 1
                continue

            price_obj = item.get("price") or {}
            reg = price_obj.get("regular") or {}
            loy = price_obj.get("loyalty") or {}

            reg_val_cents = reg.get("value")
            loy_val_cents = loy.get("value")
            crossed_cents = price_obj.get("crossed")
            disc_pct = price_obj.get("discountPercentage")
            reg_tags = reg.get("tags") or []
            loy_tags = loy.get("tags") or []

            regular_is_promo = bool(
                disc_pct
                or crossed_cents
                or ("SO" in reg_tags)
                or (item.get("inPromotion") and not loy_val_cents)
            )
            is_promo = bool(regular_is_promo or loy_val_cents or ("SO" in loy_tags))
            if not is_promo:
                skipped_non_promo += 1
                continue

            price = (reg_val_cents / 100.0) if isinstance(reg_val_cents, (int, float)) else None
            old_price = (crossed_cents / 100.0) if isinstance(crossed_cents, (int, float)) else None
            loyalty_price = (loy_val_cents / 100.0) if isinstance(loy_val_cents, (int, float)) else None

            loyalty_note = ""
            if loyalty_price is not None:
                loyalty_note = "BILLA Bonus"

            # Compute discount % if missing
            final_disc: int | None = None
            if isinstance(disc_pct, (int, float)) and disc_pct != 0:
                final_disc = abs(int(round(disc_pct)))
            elif loyalty_price is not None and price and price > loyalty_price:
                final_disc = int(round((1.0 - loyalty_price / price) * 100))
            elif old_price and price and old_price > price:
                final_disc = int(round((1.0 - price / old_price) * 100))

            # Unit price from API (cents per baseUnitShort)
            base_unit = (price_obj.get("baseUnitShort") or "").strip()
            std_cents = (
                loy.get("perStandardizedQuantity")
                if (loyalty_price is not None and not crossed_cents and not disc_pct and loy.get("perStandardizedQuantity"))
                else reg.get("perStandardizedQuantity")
            )
            unit_price = ""
            if isinstance(std_cents, (int, float)) and std_cents > 0 and base_unit:
                unit_price = f"{std_cents / 100.0:.2f}".replace(".", ",") + f" €/{base_unit}"

            packaging = _format_packaging(item.get("amount"), item.get("volumeLabelShort"))
            if not unit_price:
                unit_price = compute_unit_price(loyalty_price or price, packaging)

            offers.append(
                Offer(
                    store="Billa",
                    name=name,
                    category=cat,
                    packaging=packaging,
                    price=price,
                    old_price=old_price,
                    unit_price=unit_price,
                    discount_pct=final_disc,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    loyalty_price=loyalty_price,
                    loyalty_note=loyalty_note,
                    regular_is_promo=regular_is_promo,
                )
            )

        page += 1
        print(
            f"[Billa] Strana {page}: spracovaných {min(page * page_size, total)}/{total}, "
            f"potravín v akcii: {len(offers)}",
            flush=True,
        )
        if page * page_size >= total:
            break

    return StoreResult(
        slug="billa",
        display_name="Billa Slovensko",
        source_label=f"billa.sk oficiálne API ({kw_label})",
        source_url="https://www.billa.sk/produkty/leaflet-99000000",
        offers=offers,
        leaflet_title=f"BILLA leták {kw_label}",
        leaflet_validity=f"{valid_from} – {valid_to}",
        leaflet_pdf_url=pdf_url,
        notes=[
            f"Vyfiltrované nepotravinové položky (drogéria, krmivá a pod.): {skipped_non_food}.",
            f"Položky bez akcie preskočené: {skipped_non_promo}.",
        ],
    )
