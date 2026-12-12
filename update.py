"""Main entry point: scrapes Lidl, Kaufland, Tesco, and Billa SK, updates 90d history, writes Markdown."""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path

from scraper.billa import scrape_billa
from scraper.history import compute_benchmarks, update_price_history
from scraper.lidl import scrape_lidl
from scraper.markdown_gen import write_site_outputs
from scraper.models import StoreResult, get_sk_tz
from scraper.zlacnene import scrape_zlacnene

TZ_SK = get_sk_tz()

STORES = {
    "lidl": lambda today: scrape_lidl(today=today),
    "kaufland": lambda today: scrape_zlacnene("kaufland", today=today),
    "tesco": lambda today: scrape_zlacnene("tesco", today=today),
    "billa": lambda today: scrape_billa(today=today),
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Stiahni slovenské akciové potraviny do Markdownu.")
    parser.add_argument(
        "--out",
        default="docs",
        help="Výstupný adresár pre vygenerované .md súbory (predvolene: docs)",
    )
    parser.add_argument(
        "--history",
        default="data/price_history.json",
        help="Cesta k JSON súboru s 90-dňovou históriou cien (predvolene: data/price_history.json)",
    )
    parser.add_argument(
        "--stores",
        nargs="+",
        choices=list(STORES.keys()),
        default=list(STORES.keys()),
        help="Ktoré reťazce stiahnuť (predvolene všetky 4).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Zlyhať s exit kódom 1, ak niektorý reťazec vráti 0 položiek.",
    )
    args = parser.parse_args()

    now = dt.datetime.now(tz=TZ_SK)
    today = now.date()
    t0 = time.monotonic()
    print(f"=== Štart aktualizácie akciových potravín ({now.strftime('%Y-%m-%d %H:%M %Z')}) ===", flush=True)

    results: list[StoreResult] = []
    failed: list[str] = []

    for slug in args.stores:
        st_start = time.monotonic()
        try:
            res = STORES[slug](today)
            elapsed = time.monotonic() - st_start
            print(
                f"[OK] {res.display_name}: {len(res.offers)} položiek za {elapsed:.1f}s",
                flush=True,
            )
            if len(res.offers) == 0:
                failed.append(f"{slug} (0 položiek)")
            results.append(res)
        except Exception as exc:  # noqa: BLE001
            elapsed = time.monotonic() - st_start
            print(f"[CHYBA] {slug} zlyhal po {elapsed:.1f}s: {exc}", flush=True)
            failed.append(f"{slug} ({exc})")

    history_path = Path(args.history)
    all_records, added, pruned = update_price_history(
        results,
        history_path,
        today=today,
        now_iso=now.isoformat(timespec="seconds"),
    )
    benchmarks = compute_benchmarks(all_records)
    print(
        f"[História] {history_path}: +{added} nových, -{pruned} expirovaných (>90d), "
        f"spolu {len(all_records)} záznamov ({len(benchmarks)} produktov)",
        flush=True,
    )

    out_dir = Path(args.out)
    write_site_outputs(
        results,
        out_dir=out_dir,
        updated_at=now,
        benchmarks=benchmarks,
        history_record_count=len(all_records),
    )
    total_elapsed = time.monotonic() - t0
    print(f"=== Hotovo za {total_elapsed:.1f}s. Výstup uložený do: {out_dir.resolve()} ===", flush=True)

    for res in results:
        fsize = (out_dir / f"{res.slug}.md").stat().st_size
        print(f"  - {res.slug}.md: {len(res.offers):4d} položiek ({fsize / 1024:.1f} KB)", flush=True)
    bm_size = (out_dir / "benchmarks.md").stat().st_size
    print(f"  - benchmarks.md: {len(benchmarks):4d} produktov ({bm_size / 1024:.1f} KB)", flush=True)

    if failed:
        print(f"[UPOZORNENIE] Problémové reťazce: {', '.join(failed)}", flush=True)
        if args.strict:
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
