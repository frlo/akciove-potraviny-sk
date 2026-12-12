"""Unit tests for 90-day unit price history normalization, canonicalization, deduplication, and pruning."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from scraper.history import (
    canonicalize_product_name,
    compute_benchmarks,
    normalize_offer_unit_price,
    parse_unit_price_string,
    update_price_history,
)
from scraper.models import Offer, StoreResult


def test_unit_price_normalization():
    assert parse_unit_price_string("100 g = 1,51 €") == (15.10, "€/kg", False)
    assert parse_unit_price_string("6,72 €/kg (PP)") == (6.72, "€/kg", True)
    assert parse_unit_price_string("100 ml = 0,45 €") == (4.50, "€/l", False)
    assert parse_unit_price_string("1,29 €/ks") == (1.29, "€/ks", False)

    # Computed from packaging when unit_price string is empty
    o_weight = Offer(store="Lidl", name="Aljašská treska", category="Ryby a morské plody", packaging="600 g", price=3.99)
    assert normalize_offer_unit_price(o_weight) == (6.65, "€/kg", False)

    o_vol = Offer(store="Lidl", name="Pilsner Urquell", category="Alkoholické nápoje", packaging="0,5 l", price=1.29)
    assert normalize_offer_unit_price(o_vol) == (2.58, "€/l", False)

    o_pcs = Offer(store="Tesco", name="Ananás", category="Ovocie a zelenina", packaging="1 ks", price=1.99)
    assert normalize_offer_unit_price(o_pcs) == (1.99, "€/ks", False)


def test_canonicalize_product_name_cross_store():
    assert canonicalize_product_name("Aljašská treska 600 g") == "aljasska treska"
    assert canonicalize_product_name("Aljašská treska 500 g") == "aljasska treska"
    assert canonicalize_product_name("Čučoriedky balené, 300 g") == "cucoriedky"
    assert canonicalize_product_name("Cucoriedky 125 g chute slovenska") == "cucoriedky"
    assert canonicalize_product_name("Brokolica 500 g / bon via") == "brokolica"
    assert canonicalize_product_name("Kiwi kus / bon via") == "kivi"
    assert canonicalize_product_name("Kivi voľný predaj 1 ks") == "kivi"


def test_history_deduplication_and_90_day_pruning(tmp_path: Path):
    hist_path = tmp_path / "price_history.json"
    today = dt.date(2026, 12, 12)

    # Seed one expired (>90 days old) record to confirm pruning
    old_record = {
        "chain": "Lidl",
        "canonical_key": "stara polozka",
        "display_name": "Stará položka",
        "category": "Ostatné potraviny",
        "base_unit": "€/kg",
        "unit_price": 5.00,
        "is_drained_weight": False,
        "requires_app": False,
        "valid_from": "2026-08-01",
        "valid_to": "2026-08-07",
        "seen_date": "2026-08-02",
    }
    hist_path.write_text(
        json.dumps({"schema_version": 1, "window_days": 90, "updated_at": "2026-08-02", "records": [old_record]}),
        encoding="utf-8",
    )

    offers = [
        Offer(
            store="Lidl",
            name="Aljašská treska",
            category="Ryby a morské plody",
            packaging="600 g",
            price=3.99,
            unit_price="6,65 €/kg",
            valid_from="10.12.2026",
            valid_to="13.12.2026",
        ),
        # Offer without validity dates -> falls back to ISO week 2026-W50
        Offer(
            store="Lidl",
            name="Bravčové karé",
            category="Mäso a hydina",
            packaging="cena za 1 kg",
            price=2.99,
            unit_price="2,99 €/kg",
        ),
    ]
    sr = [StoreResult(slug="lidl", display_name="Lidl Slovensko", source_label="lidl.sk", source_url="https://lidl.sk", offers=offers)]

    recs1, added1, pruned1 = update_price_history(sr, hist_path, today=today, now_iso="2026-12-12T22:00:00+01:00")
    assert pruned1 == 1
    assert added1 == 2
    assert len(recs1) == 2
    first_bytes = hist_path.read_text(encoding="utf-8")

    # Verify ISO week fallback on offer without dates
    kare = [r for r in recs1 if r["canonical_key"] == "bravcove kare"][0]
    assert kare["valid_from"] == "2026-W50"
    assert kare["valid_to"] == "2026-W50"

    # Second run on same data -> 0 added, 0 pruned, byte-identical file!
    recs2, added2, pruned2 = update_price_history(sr, hist_path, today=today, now_iso="2026-12-12T22:05:00+01:00")
    assert added2 == 0
    assert pruned2 == 0
    assert len(recs2) == 2
    assert hist_path.read_text(encoding="utf-8") == first_bytes

    bms = compute_benchmarks(recs2)
    assert ("aljasska treska", "€/kg") in bms
    bm = bms[("aljasska treska", "€/kg")]
    assert bm.min_price == 6.65
    assert bm.min_chain == "Lidl"
    assert bm.sample_count == 1
