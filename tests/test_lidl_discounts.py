"""Unit tests for Lidl SK discount parsing (strikethrough prices, badges, and Lidl Plus separation)."""

from __future__ import annotations

import datetime as dt

from scraper.lidl import extract_discount_pct_from_text, parse_lidl_item
from scraper.markdown_gen import render_store_markdown
from scraper.models import StoreResult


TODAY = dt.date(2026, 12, 12)


def test_extract_discount_pct_from_badge_texts():
    assert extract_discount_pct_from_text("Ušetri -25%") == 25
    assert extract_discount_pct_from_text("Ušetri* -45 ﹪") == 45
    assert extract_discount_pct_from_text("Zľava 30 %") == 30
    assert extract_discount_pct_from_text("-28%") == 28
    assert extract_discount_pct_from_text("Supercena") is None
    assert extract_discount_pct_from_text("Cenový hit") is None
    assert extract_discount_pct_from_text("3+1 zadarmo") is None


def test_parse_lidl_badge_discount_without_strikethrough_price():
    """Real Lidl payload: Aljašská treska 600 g (3,99 €) has no oldPrice, only 'Ušetri -25%' badge."""
    sample = {
        "category": "Food",
        "erpNumber": "11430498",
        "fullTitle": "Aljašská treska",
        "price": {
            "basePrice": {"prefix": False, "text": "1 kg = 6,65"},
            "currencyCode": "EUR",
            "currencySymbol": "€",
            "packaging": {"text": "600 g"},
            "price": 3.99,
        },
        "regionsV2": {
            "1": {"regionName": "SK Region 1", "isDefault": True, "regionPriceId": "1"},
        },
        "regionsPrices": {
            "1": {
                "currentPrice": {
                    "price": 3.99,
                    "discount": {
                        "discountHasStar": False,
                        "discountText": "Ušetri -25%",
                        "showDiscount": False,
                        "showPercentage": False,
                    },
                }
            }
        },
        "lidlPlus": [],
        "ribbons": [],
        "keyfacts": {
            "wonCategoryPrimary": "Svety potrieb/Potraviny/Mrazené potraviny/Mrazené ryby a morské plody"
        },
        "stockAvailability": {
            "badgeInfo": {"badges": [{"text": "Iba v predajniach od 10.12. - 13.12."}]}
        },
    }

    offer = parse_lidl_item(sample, today=TODAY)
    assert offer is not None
    assert offer.name == "Aljašská treska"
    assert offer.price == 3.99
    # Must NOT invent a strikethrough old_price when web has none
    assert offer.old_price is None
    assert offer.discount_pct == 25
    assert offer.loyalty_price is None
    assert offer.loyalty_note == ""

    md = render_store_markdown(
        StoreResult(slug="lidl", display_name="Lidl Slovensko", source_label="lidl.sk", source_url="https://lidl.sk", offers=[offer]),
        dt.datetime(2026, 12, 12, 12, 0),
    )
    # Row must show plain 3,99 € (no invented pôv. price) and -25 % in Zľava column
    assert "| Aljašská treska | 600 g | 3,99 € | 6,65 €/kg | -25 % |" in md


def test_parse_lidl_strikethrough_price_and_separate_lidl_plus():
    """Real Lidl payload: Celá fileta z lososa has both strikethrough (-39%) and Lidl Plus (-43%)."""
    sample = {
        "category": "Food",
        "erpNumber": "11252791",
        "fullTitle": "Čerstvá ryba Celá fileta z lososa",
        "price": {
            "currencyCode": "EUR",
            "currencySymbol": "€",
            "packaging": {"text": "cena za 100 g"},
            "price": 1.39,
            "oldPrice": 2.29,
            "discount": {
                "absoluteDiscount": 0.9,
                "deletedPrice": 2.29,
                "percentageDiscount": 39,
                "showDiscount": True,
                "showPercentage": True,
            },
        },
        "lidlPlus": [
            {
                "price": {"packaging": {"text": "cena za 100 g"}, "price": 1.29},
                "lidlPlusText": "s Lidl Plus",
                "highlightText": "-43%",
            }
        ],
        "keyfacts": {"wonCategoryPrimary": "Svety potrieb/Potraviny/Ryby a morské plody"},
        "stockAvailability": {
            "badgeInfo": {"badges": [{"text": "Iba v predajniach od 17.12. - 20.12."}]}
        },
    }

    offer = parse_lidl_item(sample, today=TODAY)
    assert offer is not None
    assert offer.price == 1.39
    assert offer.old_price == 2.29
    assert offer.discount_pct == 39
    assert offer.loyalty_price == 1.29
    assert offer.loyalty_note == "s Lidl Plus (-43%)"


def test_parse_lidl_dual_badge_keeps_regular_and_app_discounts_distinct():
    """Real Lidl payload: Jägermeister has regular 'Ušetri* -25﹪' and Lidl Plus 'Ušetri -31%'."""
    sample = {
        "category": "Food",
        "erpNumber": "999001",
        "fullTitle": "Jägermeister Retro",
        "price": {
            "basePrice": {"prefix": False, "text": "1 l = 17,13"},
            "packaging": {"text": "0,7 l"},
            "price": 11.99,
        },
        "regionsPrices": {
            "1": {
                "currentPrice": {
                    "price": 11.99,
                    "discount": {"discountText": "Ušetri* -25﹪"},
                }
            }
        },
        "lidlPlus": [
            {
                "price": {"packaging": {"text": "0,7 l"}, "price": 10.99},
                "lidlPlusText": "s Lidl Plus",
                "highlightText": "Ušetri -31%",
            }
        ],
        "keyfacts": {"wonCategoryPrimary": "Svety potrieb/Víno, pivo a liehoviny"},
        "stockAvailability": {
            "badgeInfo": {"badges": [{"text": "Iba v predajniach od 14.12. - 20.12."}]}
        },
    }

    offer = parse_lidl_item(sample, today=TODAY)
    assert offer is not None
    assert offer.old_price is None
    assert offer.discount_pct == 25  # Regular badge, NOT overwritten by Lidl Plus -31%
    assert offer.loyalty_price == 10.99
    assert offer.loyalty_note == "s Lidl Plus (Ušetri -31%)"


def test_parse_lidl_plus_only_does_not_leak_into_regular_discount():
    """Lidl Plus-only offer (no regular price) keeps Zľava empty and app discount in Vernostná appka."""
    sample = {
        "category": "Food",
        "erpNumber": "5502499",
        "fullTitle": "Aljašská treska",
        "price": {"currencyCode": "EUR", "currencySymbol": "€"},
        "lidlPlus": [
            {
                "price": {
                    "basePrice": {"prefix": False, "text": "1 kg = 6,72/PP"},
                    "packaging": {"text": "500 g"},
                    "price": 3.19,
                },
                "lidlPlusText": "s Lidl Plus",
                "highlightText": "-28%",
            }
        ],
        "keyfacts": {"wonCategoryPrimary": "Svety potrieb/Potraviny/Mrazené ryby"},
        "stockAvailability": {
            "badgeInfo": {"badges": [{"text": "Iba v predajniach od 17.12. - 20.12."}]}
        },
    }

    offer = parse_lidl_item(sample, today=TODAY)
    assert offer is not None
    assert offer.price is None
    assert offer.discount_pct is None
    assert offer.loyalty_price == 3.19
    assert offer.loyalty_note == "s Lidl Plus (-28%)"
    assert offer.unit_price == "6,72 €/kg (PP)"
