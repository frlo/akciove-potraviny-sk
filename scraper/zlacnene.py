"""Deterministic scraper for Kaufland SK & Tesco SK via zlacnene.sk with strict per-offer seller check."""

from __future__ import annotations

import datetime as dt
import html as htmllib
import re
import time

from .http_client import fetch_text
from .models import (
    Offer,
    StoreResult,
    classify_food_category,
    clean_whitespace,
    compute_unit_price,
    extract_packaging_from_text,
    is_non_food_name,
)

# Explicit food subcategories on zlacnene.sk -> standardized Slovak category name
FOOD_CATEGORIES: list[tuple[str, str]] = [
    ("ovocie", "Ovocie a zelenina"),
    ("zelenina", "Ovocie a zelenina"),
    ("maso", "Mäso a hydina"),
    ("udeniny-lahodky", "Údeniny a lahôdky"),
    ("mliecne-vyrobky", "Mliečne výrobky a syry"),
    ("pecivo", "Pečivo"),
    ("trvanlive", "Trvanlivé potraviny"),
    ("mrazeny-tovar", "Mrazené potraviny"),
    ("dochucovadla", "Dochucovadlá a oleje"),
    ("cukrovinky-pochutiny", "Cukrovinky a pochutiny"),
    ("napoje-nealkoholicke", "Nealkoholické nápoje"),
    ("teple-napoje", "Káva a čaj"),
    ("napoje-alkoholicke", "Alkoholické nápoje"),
    ("detska-vyziva", "Detská výživa"),
    ("ostatne-chladene", "Ostatné potraviny"),
    ("ostatne-potraviny", "Ostatné potraviny"),
]

CHAIN_CONFIG = {
    "kaufland": {
        "display_name": "Kaufland Slovensko",
        "expected_seller": "Kaufland",
        "loyalty_name": "Kaufland Card",
        "card_icon": "card91.png",
    },
    "tesco": {
        "display_name": "Tesco Slovensko",
        "expected_seller": "Tesco",
        "loyalty_name": "Tesco Clubcard",
        "card_icon": "card24.png",
    },
}


def _strip_tags(fragment: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", fragment)
    return clean_whitespace(htmllib.unescape(txt))


def _parse_euro_price(text: str) -> float | None:
    m = re.search(r"(\d+)[,\.](\d{2})", text)
    if not m:
        return None
    return float(f"{m.group(1)}.{m.group(2)}")


def _parse_sk_date(date_str: str) -> dt.date | None:
    m = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{4})$", date_str.strip())
    if not m:
        return None
    try:
        return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _parse_product_cards(
    page_html: str,
    *,
    expected_seller: str,
    loyalty_name: str,
    card_icon: str,
    category: str,
    today: dt.date,
) -> tuple[list[Offer], int]:
    """Parse schema.org/Product blocks and STRICTLY filter offers by seller name."""
    offers: list[Offer] = []
    rejected_foreign = 0

    # Split page into individual schema.org/Product blocks
    product_chunks = re.split(
        r'(?=<div[^>]+itemtype="http://schema\.org/Product")',
        page_html,
    )
    for chunk in product_chunks[1:]:
        # Trim at footer/main end so we never bleed outside
        end_idx = chunk.find("</main>")
        if end_idx != -1:
            chunk = chunk[:end_idx]

        # Extract product title from header (before first zbozi-nabidka offer block)
        header_part = chunk.split('<div class="col-12 zbozi-nabidka', 1)[0]
        h2_m = re.search(r"<h2[^>]*>(.*?)</h2>", header_part, re.S)
        if not h2_m:
            continue
        name = _strip_tags(h2_m.group(1))
        if not name or is_non_food_name(name):
            continue

        # Optional subtitle / description (contains gramáž/variants like "kakao Family pack 5 x 37 g")
        subtitle = ""
        # On zlacnene.sk, product variant text sits in a <p class="col-12"> or <div class="... popis ..."> inside header
        for p_m in re.finditer(r'<p[^>]*class="[^"]*(?:col-12|popis|text-muted)[^"]*"[^>]*>(.*?)</p>', header_part, re.S):
            cand = _strip_tags(p_m.group(1))
            if (
                cand
                and "predajc" not in cand.lower()
                and "strážiť" not in cand.lower()
                and "€" not in cand
                and not re.fullmatch(r"-\d+\s*%", cand)
            ):
                subtitle = cand
                break

        # Split into individual Offer blocks and strictly validate seller!
        offer_blocks = chunk.split('<div class="col-12 zbozi-nabidka')[1:]
        for ob in offer_blocks:
            # Stop before collapse/next product
            seller_m = re.search(
                r'itemprop="seller"[^>]*>.*?<span[^>]*itemprop="name"[^>]*content="([^"]+)"',
                ob,
                re.S,
            )
            if not seller_m:
                continue
            seller_name = clean_whitespace(htmllib.unescape(seller_m.group(1)))
            if seller_name.lower() != expected_seller.lower():
                rejected_foreign += 1
                continue

            # Extract prices strictly from this offer block
            price_m = re.search(r'itemprop="price"\s+content="([0-9\.]+)"', ob)
            price: float | None = float(price_m.group(1)) if price_m else None

            # Check for dual-price (regular + loyalty card icon like card24.png / card91.png)
            loyalty_price: float | None = None
            loyalty_note = ""

            price_paras = re.findall(
                r'<p[^>]*class="[^"]*fs-20[^"]*color-red[^"]*"[^>]*>(.*?)</p>',
                ob,
                re.S,
            )
            if len(price_paras) >= 2:
                p1 = _parse_euro_price(_strip_tags(price_paras[0]))
                p2 = _parse_euro_price(_strip_tags(price_paras[1]))
                if card_icon in price_paras[1] or "card" in price_paras[1].lower():
                    if p1 is not None:
                        price = p1
                    if p2 is not None:
                        loyalty_price = p2
                        loyalty_note = loyalty_name
                elif price is None and p1 is not None:
                    price = p1
            elif len(price_paras) == 1:
                if card_icon in price_paras[0] or "card" in price_paras[0].lower():
                    loyalty_note = loyalty_name
                if price is None:
                    price = _parse_euro_price(_strip_tags(price_paras[0]))

            # Footnote inside this offer block (e.g. "* cena s kupónom v aplikácii clubcard 0.65", "* 2+1")
            fn_m = re.search(r'<p[^>]*class="[^"]*fs-10[^"]*col-12[^"]*"[^>]*>(.*?)</p>', ob, re.S)
            extra_note = ""
            if fn_m:
                fn_txt = _strip_tags(fn_m.group(1)).lstrip("* ").strip()
                if fn_txt:
                    if any(k in fn_txt.lower() for k in ("clubcard", "kaufland card", "aplik", "kupón", "kupon", "kart")):
                        loyalty_note = fn_txt
                        m_lp = re.search(r"(\d+[,\.]\d{2})\s*€?", fn_txt)
                        if m_lp and loyalty_price is None:
                            loyalty_price = float(m_lp.group(1).replace(",", "."))
                    else:
                        extra_note = fn_txt

            if price is None and loyalty_price is None:
                continue

            # Discount percentage inside this offer block
            disc_pct: int | None = None
            disc_m = re.search(r"badge\s+bg-red[^>]*>\s*-(\d+)\s*(?:<[^>]+>)?%", ob, re.S)
            if disc_m:
                disc_pct = int(disc_m.group(1))
            elif loyalty_price is not None and price and price > loyalty_price:
                disc_pct = int(round((1.0 - loyalty_price / price) * 100))

            # Validity dates inside this offer block
            valid_from = ""
            valid_to = ""
            m_from = re.search(r"Platí od:\s*<[^>]*>(\d{1,2}\.\d{1,2}\.\d{4})", ob)
            if m_from:
                valid_from = m_from.group(1)
            m_to = re.search(r"Platí do:\s*<[^>]*>(\d{1,2}\.\d{1,2}\.\d{4})", ob)
            if m_to:
                valid_to = m_to.group(1)
                d_to = _parse_sk_date(valid_to)
                if d_to is not None and d_to < today:
                    continue

            # Packaging extraction (check subtitle first, then product name)
            ctx_text = f"{name} {subtitle}"
            packaging = extract_packaging_from_text(subtitle) or extract_packaging_from_text(name)
            # Counter-sold items on zlacnene often show "100 g/1kg" or "100 g/PULT" next to the per-kg price
            low_ctx = ctx_text.lower()
            if any(tok in low_ctx for tok in ("pultový predaj", "/pult", "/1kg", "/ 1kg")) and (price or 0) >= 3.0:
                packaging = "1 kg (pult)"

            # Enrich name if subtitle has useful short flavor/variant not already in name
            display_name = name
            if subtitle and len(subtitle) <= 55 and subtitle.lower() not in name.lower():
                if subtitle.strip().lower() != packaging.strip().lower():
                    display_name = f"{name} ({subtitle})"

            eff_price = loyalty_price if (loyalty_price is not None and price is None) else price
            unit_price = compute_unit_price(eff_price, packaging, context_text=ctx_text)

            # Refine category when zlacnene places fish under meat, or items under generic Ostatné
            final_category = category
            if category == "Ostatné potraviny":
                final_category = classify_food_category(ctx_text)
            elif category == "Mäso a hydina":
                by_name = classify_food_category(ctx_text)
                if by_name in ("Ryby a morské plody", "Mliečne výrobky a syry"):
                    final_category = by_name

            offers.append(
                Offer(
                    store=expected_seller,
                    name=display_name,
                    category=final_category,
                    packaging=packaging,
                    price=price,
                    old_price=None,
                    unit_price=unit_price,
                    discount_pct=disc_pct,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    loyalty_price=loyalty_price,
                    loyalty_note=loyalty_note,
                    extra_note=extra_note,
                )
            )

    return offers, rejected_foreign


def _extract_top_product_names(page_html: str, limit: int = 5) -> list[str]:
    names: list[str] = []
    chunks = re.split(r'(?=<div[^>]+itemtype="http://schema\.org/Product")', page_html)
    for ch in chunks[1 : limit + 1]:
        header = ch.split('<div class="col-12 zbozi-nabidka', 1)[0]
        m = re.search(r"<h2[^>]*>(.*?)</h2>", header, re.S)
        if m:
            names.append(_strip_tags(m.group(1)).lower())
    return names


def scrape_zlacnene(chain_slug: str, today: dt.date | None = None) -> StoreResult:
    today = today or dt.date.today()
    cfg = CHAIN_CONFIG[chain_slug]
    expected_seller = cfg["expected_seller"]
    loyalty_name = cfg["loyalty_name"]
    card_icon = cfg["card_icon"]

    print(f"[{expected_seller}] Sťahujem potravinové kategórie zo zlacnene.sk...", flush=True)

    # Fetch generic chain page 1 first to detect zlacnene's silent empty-category fallback
    generic_sig: set[str] = set()
    try:
        gen_html = fetch_text(f"https://www.zlacnene.sk/akciovy-tovar/{chain_slug}/", timeout=20)
        generic_sig = set(_extract_top_product_names(gen_html, limit=5))
    except Exception:
        pass

    all_offers: list[Offer] = []
    seen_keys: set[tuple[str, float | None, str, str]] = set()
    total_rejected_foreign = 0
    skipped_fallback_cats: list[str] = []

    for idx, (cat_slug, cat_label) in enumerate(FOOD_CATEGORIES, start=1):
        base_url = f"https://www.zlacnene.sk/akciovy-tovar/{chain_slug}/{cat_slug}/"
        try:
            first_html = fetch_text(base_url, timeout=20)
        except Exception as exc:
            print(f"[{expected_seller}] Upozornenie: kategória {cat_slug} zlyhala ({exc})", flush=True)
            continue

        # Detect silent category fallback (empty subcategory returns generic chain page 1)
        if generic_sig:
            top_names = _extract_top_product_names(first_html, limit=5)
            if len(top_names) >= 3 and sum(1 for n in top_names if n in generic_sig) >= 3:
                skipped_fallback_cats.append(cat_slug)
                continue

        pnums = [
            int(x)
            for x in re.findall(
                rf"/akciovy-tovar/{chain_slug}/{cat_slug}/strana-(\d+)/",
                first_html,
            )
        ]
        max_page = min(max(pnums) if pnums else 1, 20)

        for page_num in range(1, max_page + 1):
            if page_num == 1:
                page_html = first_html
            else:
                page_url = f"{base_url}strana-{page_num}/"
                try:
                    page_html = fetch_text(page_url, timeout=20)
                except Exception:
                    break
                time.sleep(0.15)

            page_offers, rejected = _parse_product_cards(
                page_html,
                expected_seller=expected_seller,
                loyalty_name=loyalty_name,
                card_icon=card_icon,
                category=cat_label,
                today=today,
            )
            total_rejected_foreign += rejected

            if not page_offers:
                break

            for off in page_offers:
                dedup_key = (
                    re.sub(r"\W+", "", off.name.lower()),
                    off.price,
                    off.valid_to,
                    off.packaging.lower(),
                )
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                all_offers.append(off)

        if idx % 4 == 0 or idx == len(FOOD_CATEGORIES):
            print(
                f"[{expected_seller}] Kategórie {idx}/{len(FOOD_CATEGORIES)}: "
                f"overených položiek {len(all_offers)} (odfiltrovaných cudzích: {total_rejected_foreign}, "
                f"preskočených fallback kategórií: {len(skipped_fallback_cats)})",
                flush=True,
            )

    notes = [
        f"Overená zhoda predajcu == {expected_seller} na každej karte (odfiltrovaných cudzích/fallback ponúk: {total_rejected_foreign})."
    ]
    if skipped_fallback_cats:
        notes.append(
            f"Detekovaný a preskočený prázdny fallback kategórií na zlacnene.sk: {', '.join(skipped_fallback_cats)}."
        )

    return StoreResult(
        slug=chain_slug,
        display_name=cfg["display_name"],
        source_label=f"zlacnene.sk (prísny filter predajcu: {expected_seller})",
        source_url=f"https://www.zlacnene.sk/akciovy-tovar/{chain_slug}/sk-potraviny/",
        offers=all_offers,
        notes=notes,
    )
