"""90-day unit price history persistence, canonicalization, deduplication, and benchmarks."""

from __future__ import annotations

import datetime as dt
import json
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import Offer, StoreResult, clean_whitespace

HISTORY_WINDOW_DAYS = 90
SCHEMA_VERSION = 1

# Packaging / retail filler terms stripped when building cross-store canonical keys
_FILLER_PHRASES = (
    "cena za",
    "volny predaj",
    "pultovy predaj",
    "bal.pult",
    "rozr.pult",
    "roz.pulty",
    "roz.pup.",
    "family pack",
    "viac druhov",
    "vybrane druhy",
    "rozne druhy",
    "bon via",
    "chute slovenska",
    "chute sk",
    "v slan.nal",
    "bez kosti a koze",
    "bez kosti",
    "bez drobov",
    "s kostou a kozou",
    "s kozou",
    "bez koze",
    "bez hlavy",
    "od 4 kusov",
    "od 10 kusov",
    "t. v s.",
    "t.v s.",
    "v susine",
    "podiel masa",
)

_FILLER_WORDS = {
    "balenie", "baleny", "balena", "balene", "bal",
    "chladene", "chladena", "chladeny",
    "mrazene", "mrazena", "mrazeny", "mraz",
    "volne", "volny", "volna",
    "pult", "kus", "ks", "pet", "plech", "sklo",
    "xxl", "mini", "maxi", "premium", "selection",
    "bonvia", "bv", "cca", "ca", "bod", "svk", "bk", "vr",
    "ku", "p", "alk", "alkoholu", "tuku",
}


def strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def canonicalize_product_name(name: str) -> str:
    """Create a deterministic, accent-free, packaging-free product key for cross-store matching."""
    s = strip_diacritics(name or "").lower()
    # Replace punctuation/slashes/parens with spaces (keep decimals temporarily for qty stripping)
    s = re.sub(r"[()\[\]{}/\\|,+*\"'’`–—:;!?]", " ", s)
    # Remove multi-pack and single weights/volumes/counts e.g. "5 x 37 g", "500 g", "1,5 l", "1kg"
    s = re.sub(r"\b\d+\s*[x×]\s*\d+(?:[.,]\d+)?\s*(?:kg|g|ml|l|cl|dl|ks)\b", " ", s)
    s = re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:kg|g|ml|l|cl|dl|ks|cm)\b", " ", s)
    # Remove attached weights like "70g", "400g", "200g"
    s = re.sub(r"(?<=[a-z])\d+(?:[.,]\d+)?(?:kg|g|ml|l|ks)\b", " ", s)
    # Remove percentages e.g. "30 %", "37,5%"
    s = re.sub(r"\b\d+(?:[.,]\d+)?\s*%", " ", s)
    # Remove standalone numeric dimensions or codes like "6-9cm" or "100"
    s = re.sub(r"\b\d+(?:[-.,]\d+)?\b", " ", s)
    # Collapse whitespace before phrase stripping
    s = re.sub(r"\s+", " ", s).strip()

    for phrase in _FILLER_PHRASES:
        s = re.sub(rf"(?<!\w){re.escape(phrase)}(?!\w)", " ", s)

    # Remove remaining dots/hyphens
    s = re.sub(r"[.\-]+", " ", s)
    tokens = [t for t in s.split() if t and t not in _FILLER_WORDS]

    # Normalize common Slovak spelling variants
    norm_tokens = []
    for tok in tokens:
        if tok == "kiwi":
            tok = "kivi"
        elif tok == "rajciaky":
            tok = "paradajky"
        norm_tokens.append(tok)

    result = " ".join(norm_tokens).strip()
    if not result:
        # Fallback: accent-free alphanumeric words
        fallback = re.sub(r"[^a-z0-9]+", " ", strip_diacritics(name or "").lower()).strip()
        return fallback
    return result


def clean_display_name(name: str) -> str:
    """Produce a tidy human-readable product label for benchmarks.md."""
    txt = clean_whitespace(name)
    # Strip trailing parenthetical pack descriptions if long
    txt = re.sub(r"\s*\([^)]*(?:\d+\s*(?:g|kg|ml|l|ks)|pult|alk\.)[^)]*\)\s*$", "", txt, flags=re.I)
    txt = re.sub(r"\s*/\s*(?:bon\s*via|bv)\b.*$", "", txt, flags=re.I)
    txt = re.sub(r"\s+chute\s+(?:slovenska|sk)\b.*$", "", txt, flags=re.I)
    txt = re.sub(r"\s+(?:volny\s+predaj|voľný\s+predaj|balen[ýáé]|chladen[ýáé]|kus)\b.*$", "", txt, flags=re.I)
    txt = re.sub(r",?\s*\b\d+(?:[,\.]\d+)?\s*(?:kg|g|ml|l|ks)\b.*$", "", txt, flags=re.I)
    txt = re.sub(r"^\((?:ku|p)\)\s*", "", txt, flags=re.I)
    txt = txt.strip(" ,-/–")
    return txt or clean_whitespace(name)


def _to_iso_date(date_str: str) -> str:
    """Convert DD.MM.YYYY -> YYYY-MM-DD (or keep ISO date / ISO week untouched)."""
    s = (date_str or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) or re.fullmatch(r"\d{4}-W\d{2}", s):
        return s
    m = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{4})$", s)
    if m:
        return f"{int(m.group(3)):04d}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    return s


def _parse_packaging_to_base_qty(packaging: str) -> tuple[float, str] | None:
    """Return (quantity_in_base_unit, base_unit) where base_unit is '€/kg', '€/l', or '€/ks'."""
    if not packaging:
        return None
    pkg = packaging.lower().replace("×", "x").strip()
    if "/" in pkg or "od " in pkg or "cca" in pkg:
        return None

    # Multipack weight/volume e.g. "5 x 37 g", "6 x 0,5 l"
    m_multi = re.search(r"(\d+)\s*x\s*(\d+(?:[,\.]\d+)?)\s*(kg|g|ml|l|ks)\b", pkg)
    if m_multi:
        cnt = float(m_multi.group(1))
        qty = float(m_multi.group(2).replace(",", "."))
        unit = m_multi.group(3)
        total = cnt * qty
    else:
        m_single = re.search(r"(\d+(?:[,\.]\d+)?)\s*(kg|g|ml|l|ks)\b", pkg)
        if m_single:
            total = float(m_single.group(1).replace(",", "."))
            unit = m_single.group(2)
        elif re.search(r"\b(?:kus|ks)\b", pkg):
            total = 1.0
            unit = "ks"
        else:
            return None

    if total <= 0:
        return None
    if unit == "g":
        return total / 1000.0, "€/kg"
    if unit == "kg":
        return total, "€/kg"
    if unit == "ml":
        return total / 1000.0, "€/l"
    if unit == "l":
        return total, "€/l"
    if unit == "ks":
        return total, "€/ks"
    return None


def parse_unit_price_string(unit_price_str: str) -> tuple[float, str, bool] | None:
    """Normalize an existing unit price string to (value, '€/kg'|'€/l'|'€/ks', is_drained_weight).

    Examples:
      '100 g = 1,51 €'     -> (15.10, '€/kg', False)
      '6,72 €/kg (PP)'     -> (6.72, '€/kg', True)
      '2,58 €/l'           -> (2.58, '€/l', False)
      '1,29 €/ks'          -> (1.29, '€/ks', False)
      '100 ml = 0,45 €'    -> (4.50, '€/l', False)
    """
    if not unit_price_str:
        return None
    raw = clean_whitespace(unit_price_str)
    low = raw.lower()
    is_drained = ("(pp)" in low) or ("/pp" in low) or ("pevný podiel" in low) or ("pevny podiel" in low)

    # Pattern 1: "<qty> <unit> = <price> €" (e.g. "100 g = 1,51 €", "1 kg = 6,65 €", "100 ml = 0,45 €")
    m_eq = re.search(r"(\d+(?:[,\.]\d+)?)\s*(kg|g|ml|l|ks)\s*=\s*(\d+(?:[,\.]\d+)?)", low)
    if m_eq:
        qty = float(m_eq.group(1).replace(",", "."))
        unit = m_eq.group(2)
        val = float(m_eq.group(3).replace(",", "."))
        if qty <= 0 or val <= 0:
            return None
        if unit == "g":
            return round(val * (1000.0 / qty), 2), "€/kg", is_drained
        if unit == "kg":
            return round(val / qty, 2), "€/kg", is_drained
        if unit == "ml":
            return round(val * (1000.0 / qty), 2), "€/l", is_drained
        if unit == "l":
            return round(val / qty, 2), "€/l", is_drained
        if unit == "ks":
            return round(val / qty, 2), "€/ks", is_drained

    # Pattern 2: "<price> €/<unit>" (e.g. "6,65 €/kg", "1,29 €/ks", "0,55 €/100 g")
    m_slash = re.search(r"(\d+(?:[,\.]\d+)?)\s*€\s*/\s*(?:(\d+)\s*)?(kg|g|ml|l|ks)\b", low)
    if m_slash:
        val = float(m_slash.group(1).replace(",", "."))
        mult = float(m_slash.group(2)) if m_slash.group(2) else 1.0
        unit = m_slash.group(3)
        if val <= 0 or mult <= 0:
            return None
        if unit == "g":
            return round(val * (1000.0 / mult), 2), "€/kg", is_drained
        if unit == "kg":
            return round(val / mult, 2), "€/kg", is_drained
        if unit == "ml":
            return round(val * (1000.0 / mult), 2), "€/l", is_drained
        if unit == "l":
            return round(val / mult, 2), "€/l", is_drained
        if unit == "ks":
            return round(val / mult, 2), "€/ks", is_drained

    return None


def normalize_offer_unit_price(
    offer: Offer,
    *,
    use_loyalty: bool = False,
) -> tuple[float, str, bool] | None:
    """Return normalized (unit_price, base_unit, is_drained_weight) for an Offer."""
    target_price = offer.loyalty_price if use_loyalty else offer.price
    if target_price is None or target_price <= 0:
        return None

    parsed = parse_unit_price_string(offer.unit_price)
    if parsed is not None:
        base_val, base_unit, is_drained = parsed
        # If computing loyalty unit price when offer also has regular price, scale proportionally
        if use_loyalty and offer.price and offer.price > 0 and offer.loyalty_price:
            scaled = round(base_val * (offer.loyalty_price / offer.price), 2)
            return scaled, base_unit, is_drained
        return base_val, base_unit, is_drained

    # Otherwise compute directly from target_price + packaging
    # Guard against counter-sold ambiguous 100g labels priced per kg
    low_name = offer.name.lower()
    if any(tok in low_name for tok in ("pultový predaj", "/pult", "/1kg", "/ 1kg")):
        if "1 kg (pult)" in offer.packaging.lower():
            return round(target_price, 2), "€/kg", False
        return None

    qty_info = _parse_packaging_to_base_qty(offer.packaging)
    if qty_info is None:
        return None
    qty, base_unit = qty_info
    # Guard against unflagged 100g counter prices (>= 4 €)
    if base_unit == "€/kg" and qty <= 0.1 and target_price >= 4.0 and "cena za 100" not in offer.packaging.lower():
        return None
    return round(target_price / qty, 2), base_unit, False


def _dedup_key(rec: dict[str, Any]) -> tuple[Any, ...]:
    return (
        rec["chain"],
        rec["canonical_key"],
        rec["base_unit"],
        rec["valid_from"],
        rec["valid_to"],
        round(float(rec["unit_price"]), 2),
        bool(rec["requires_app"]),
    )


def _record_ref_date(rec: dict[str, Any]) -> dt.date | None:
    for field_name in ("valid_to", "seen_date"):
        val = (rec.get(field_name) or "").strip()
        if not val:
            continue
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", val):
            try:
                return dt.date.fromisoformat(val)
            except ValueError:
                pass
        m_wk = re.fullmatch(r"(\d{4})-W(\d{2})", val)
        if m_wk:
            try:
                return dt.date.fromisocalendar(int(m_wk.group(1)), int(m_wk.group(2)), 7)
            except ValueError:
                pass
    return None


def load_history(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": SCHEMA_VERSION, "window_days": HISTORY_WINDOW_DAYS, "updated_at": "", "records": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        return {"schema_version": SCHEMA_VERSION, "window_days": HISTORY_WINDOW_DAYS, "updated_at": "", "records": []}
    return data


def update_price_history(
    results: list[StoreResult],
    history_path: Path,
    *,
    today: dt.date,
    now_iso: str,
) -> tuple[list[dict[str, Any]], int, int]:
    """Append deduplicated normalized unit-price records, prune >90 days, save JSON.

    Returns (all_active_records, added_count, pruned_count).
    """
    payload = load_history(history_path)
    existing: list[dict[str, Any]] = payload.get("records", [])

    cutoff = today - dt.timedelta(days=HISTORY_WINDOW_DAYS)
    kept: list[dict[str, Any]] = []
    pruned = 0
    seen_keys: set[tuple[Any, ...]] = set()

    for rec in existing:
        ref = _record_ref_date(rec)
        if ref is not None and ref < cutoff:
            pruned += 1
            continue
        dk = _dedup_key(rec)
        if dk in seen_keys:
            continue
        seen_keys.add(dk)
        kept.append(rec)

    iso_year, iso_week, _ = today.isocalendar()
    iso_week_token = f"{iso_year}-W{iso_week:02d}"
    seen_str = today.isoformat()
    added = 0

    for store_res in results:
        for offer in store_res.offers:
            ckey = canonicalize_product_name(offer.name)
            if not ckey:
                continue

            vf = _to_iso_date(offer.valid_from)
            vt = _to_iso_date(offer.valid_to)
            if not vf and not vt:
                vf = iso_week_token
                vt = iso_week_token

            variants: list[bool] = []
            if offer.price is not None and offer.regular_is_promo:
                variants.append(False)
            if offer.loyalty_price is not None:
                variants.append(True)

            for req_app in variants:
                norm = normalize_offer_unit_price(offer, use_loyalty=req_app)
                if norm is None:
                    continue
                unit_val, base_unit, is_drained = norm
                if unit_val <= 0:
                    continue

                rec = {
                    "chain": offer.store,
                    "canonical_key": ckey,
                    "display_name": clean_display_name(offer.name),
                    "category": offer.category,
                    "base_unit": base_unit,
                    "unit_price": unit_val,
                    "is_drained_weight": is_drained,
                    "requires_app": req_app,
                    "valid_from": vf,
                    "valid_to": vt,
                    "seen_date": seen_str,
                }
                dk = _dedup_key(rec)
                if dk in seen_keys:
                    continue
                seen_keys.add(dk)
                kept.append(rec)
                added += 1

    # Deterministic ordering so git diffs remain clean and minimal
    kept.sort(
        key=lambda r: (
            r["canonical_key"],
            r["base_unit"],
            r["chain"],
            r["valid_to"],
            r["valid_from"],
            r["unit_price"],
            r["requires_app"],
        )
    )

    # Preserve existing updated_at when nothing changed so repeated runs are byte-identical
    updated_at = now_iso if (added > 0 or pruned > 0 or not payload.get("updated_at")) else payload["updated_at"]
    out_obj = {
        "schema_version": SCHEMA_VERSION,
        "window_days": HISTORY_WINDOW_DAYS,
        "updated_at": updated_at,
        "records": kept,
    }
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(
        json.dumps(out_obj, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return kept, added, pruned


@dataclass
class BenchmarkStats:
    canonical_key: str
    display_name: str
    category: str
    base_unit: str
    sample_count: int
    min_price: float
    min_chain: str
    min_is_drained: bool
    median_price: float
    max_price: float
    max_chain: str
    max_is_drained: bool
    latest_date: str
    latest_chain: str


def _pick_best_display_name(names: list[str]) -> str:
    """Prefer clean names with Slovak diacritics and sensible length."""
    counts = Counter(names)
    def score(n: str) -> tuple[int, int, int]:
        has_diacritics = 1 if strip_diacritics(n) != n else 0
        freq = counts[n]
        # Prefer medium length (not overly abbreviated, not full paragraph)
        length_ok = 1 if 3 <= len(n) <= 45 else 0
        return (has_diacritics, length_ok, freq)
    return max(counts.keys(), key=score)


def _format_iso_to_sk(date_str: str) -> str:
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str or ""):
        d = dt.date.fromisoformat(date_str)
        return d.strftime("%d.%m.%Y")
    return date_str or "–"


def compute_benchmarks(records: list[dict[str, Any]]) -> dict[tuple[str, str], BenchmarkStats]:
    """Aggregate 90-day unit price records into per-(canonical_key, base_unit) benchmarks."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        groups[(rec["canonical_key"], rec["base_unit"])].append(rec)

    benchmarks: dict[tuple[str, str], BenchmarkStats] = {}
    for (ckey, base_unit), recs in groups.items():
        prices = [float(r["unit_price"]) for r in recs]
        min_rec = min(recs, key=lambda r: (float(r["unit_price"]), r["chain"]))
        max_rec = max(recs, key=lambda r: (float(r["unit_price"]), r["chain"]))
        med_val = round(float(statistics.median(prices)), 2)

        latest_rec = max(
            recs,
            key=lambda r: (
                r.get("seen_date") or "",
                r.get("valid_to") or "",
                r["chain"],
            ),
        )
        cat_counts = Counter(r.get("category") or "Ostatné potraviny" for r in recs)
        non_other = {k: v for k, v in cat_counts.items() if k != "Ostatné potraviny"}
        best_cat = max(non_other or cat_counts, key=(non_other or cat_counts).get)

        benchmarks[(ckey, base_unit)] = BenchmarkStats(
            canonical_key=ckey,
            display_name=_pick_best_display_name([r.get("display_name") or ckey for r in recs]),
            category=best_cat,
            base_unit=base_unit,
            sample_count=len(recs),
            min_price=round(float(min_rec["unit_price"]), 2),
            min_chain=min_rec["chain"],
            min_is_drained=bool(min_rec.get("is_drained_weight")),
            median_price=med_val,
            max_price=round(float(max_rec["unit_price"]), 2),
            max_chain=max_rec["chain"],
            max_is_drained=bool(max_rec.get("is_drained_weight")),
            latest_date=_format_iso_to_sk(latest_rec.get("seen_date") or latest_rec.get("valid_to") or ""),
            latest_chain=latest_rec["chain"],
        )

    return benchmarks


def format_inline_benchmark(stats: BenchmarkStats | None) -> str:
    """Compact inline benchmark string for individual store tables."""
    if stats is None:
        return "–"
    if stats.sample_count == 1:
        return "nové (n=1)"
    min_s = f"{stats.min_price:.2f}".replace(".", ",")
    med_s = f"{stats.median_price:.2f}".replace(".", ",")
    return f"min {min_s} / med {med_s} (n={stats.sample_count})"
