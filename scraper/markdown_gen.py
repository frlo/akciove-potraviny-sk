"""Compact, AI-agent-friendly Markdown generator for Slovak grocery deals and 90d benchmarks."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from pathlib import Path

from .history import (
    HISTORY_WINDOW_DAYS,
    BenchmarkStats,
    canonicalize_product_name,
    format_inline_benchmark,
    normalize_offer_unit_price,
)
from .models import CATEGORY_ORDER, Offer, StoreResult, format_eur, get_sk_tz

TZ_SK = get_sk_tz()


def _esc_cell(text: str) -> str:
    return (text or "").replace("|", "/").replace("\n", " ").strip() or "–"


def _format_price_cell(o: Offer) -> str:
    parts: list[str] = []
    if o.price is not None:
        p_str = format_eur(o.price)
        if o.old_price is not None and o.old_price > o.price:
            p_str += f" (pôv. {format_eur(o.old_price)})"
        parts.append(p_str)
    if o.loyalty_price is not None:
        if o.price is None:
            parts.append(f"{format_eur(o.loyalty_price)}*")
        elif abs(o.loyalty_price - o.price) > 0.001:
            parts.append(f"appka: {format_eur(o.loyalty_price)}")
    return " / ".join(parts) if parts else "–"


def _format_validity(o: Offer) -> str:
    if o.valid_from and o.valid_to:
        return f"{o.valid_from} – {o.valid_to}"
    if o.valid_to:
        return f"do {o.valid_to}"
    if o.valid_from:
        return f"od {o.valid_from}"
    return "–"


def _format_loyalty(o: Offer) -> str:
    pieces: list[str] = []
    if o.loyalty_note:
        pieces.append(o.loyalty_note)
    if o.extra_note:
        pieces.append(o.extra_note)
    return "; ".join(pieces) if pieces else "–"


def _lookup_offer_benchmark(
    offer: Offer,
    benchmarks: dict[tuple[str, str], BenchmarkStats] | None,
) -> BenchmarkStats | None:
    if not benchmarks:
        return None
    ckey = canonicalize_product_name(offer.name)
    if not ckey:
        return None
    norm = normalize_offer_unit_price(offer, use_loyalty=(offer.price is None or not offer.regular_is_promo))
    if norm is None and offer.loyalty_price is not None:
        norm = normalize_offer_unit_price(offer, use_loyalty=True)
    if norm is None:
        return None
    _, base_unit, _ = norm
    return benchmarks.get((ckey, base_unit))


def render_store_markdown(
    result: StoreResult,
    updated_at: dt.datetime,
    benchmarks: dict[tuple[str, str], BenchmarkStats] | None = None,
) -> str:
    ts_str = updated_at.strftime("%Y-%m-%d %H:%M %Z")
    lines: list[str] = [
        f"# {result.display_name} – Aktuálne akciové potraviny",
        "",
        f"- **Posledná aktualizácia:** {ts_str}",
        f"- **Počet položiek:** {len(result.offers)}",
        f"- **Zdroj:** [{result.source_label}]({result.source_url})",
    ]
    if result.leaflet_title or result.leaflet_pdf_url:
        lbl = result.leaflet_title or "Aktuálny leták (PDF)"
        val = f" ({result.leaflet_validity})" if result.leaflet_validity else ""
        if result.leaflet_pdf_url:
            lines.append(f"- **Aktuálny leták:** [{lbl}{val}]({result.leaflet_pdf_url})")
        else:
            lines.append(f"- **Aktuálny leták:** {lbl}{val}")
    if benchmarks:
        lines.append("- **Cenová história:** [90-dňové benchmarky jednotkových cien](./benchmarks.md)")
    for note in result.notes:
        lines.append(f"- **Poznámka:** {note}")

    lines.append("")

    grouped: dict[str, list[Offer]] = defaultdict(list)
    for off in result.offers:
        grouped[off.category].append(off)

    ordered_cats = [c for c in CATEGORY_ORDER if c in grouped]
    for c in sorted(grouped):
        if c not in ordered_cats:
            ordered_cats.append(c)

    for cat in ordered_cats:
        items = sorted(
            grouped[cat],
            key=lambda x: (x.name.lower(), x.price if x.price is not None else 9999.0),
        )
        lines.append(f"## {cat} ({len(items)})")
        lines.append("")
        lines.append(
            "| Produkt | Balenie | Akciová cena | Jednotková cena | Zľava | Platnosť | Vernostná appka | 90d benchmark |"
        )
        lines.append("|---|---|---:|---:|---:|---|---|---|")
        for o in items:
            disc = f"-{o.discount_pct} %" if o.discount_pct else "–"
            bm_str = format_inline_benchmark(_lookup_offer_benchmark(o, benchmarks))
            lines.append(
                f"| {_esc_cell(o.name)} "
                f"| {_esc_cell(o.packaging)} "
                f"| {_esc_cell(_format_price_cell(o))} "
                f"| {_esc_cell(o.unit_price)} "
                f"| {disc} "
                f"| {_esc_cell(_format_validity(o))} "
                f"| {_esc_cell(_format_loyalty(o))} "
                f"| {_esc_cell(bm_str)} |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_benchmarks_markdown(
    benchmarks: dict[tuple[str, str], BenchmarkStats],
    updated_at: dt.datetime,
    total_records: int,
) -> str:
    ts_str = updated_at.strftime("%Y-%m-%d %H:%M %Z")
    stats_list = list(benchmarks.values())
    mature_cnt = sum(1 for s in stats_list if s.sample_count >= 3)

    lines: list[str] = [
        "# 90-dňové benchmarky jednotkových cien (SK reťazce)",
        "",
        f"- **Posledná aktualizácia:** {ts_str}",
        f"- **Sledované okno:** posledných {HISTORY_WINDOW_DAYS} dní",
        f"- **Počet sledovaných produktov:** {len(stats_list)} (reprezentatívna vzorka n≥3: {mature_cnt})",
        f"- **Počet unikátnych akciových záznamov v histórii:** {total_records}",
        "- **Jednotky:** všetky ceny sú prepočítané na základnú jednotku `€/kg`, `€/l` alebo `€/ks` (`(PP)` = pevný podiel).",
        "- **Prehľad reťazcov:** [index.md](./index.md)",
        "",
    ]

    grouped: dict[str, list[BenchmarkStats]] = defaultdict(list)
    for st in stats_list:
        grouped[st.category].append(st)

    ordered_cats = [c for c in CATEGORY_ORDER if c in grouped]
    for c in sorted(grouped):
        if c not in ordered_cats:
            ordered_cats.append(c)

    for cat in ordered_cats:
        items = sorted(grouped[cat], key=lambda s: (s.display_name.lower(), s.base_unit))
        lines.append(f"## {cat} ({len(items)})")
        lines.append("")
        lines.append("| Produkt | Jednotka | 90d min. | 90d medián | 90d max. | Vzorka | Posledná akcia |")
        lines.append("|---|---|---:|---:|---:|---|---|")
        for s in items:
            min_pp = " (PP)" if s.min_is_drained else ""
            max_pp = " (PP)" if s.max_is_drained else ""
            min_cell = f"{format_eur(s.min_price)} ({s.min_chain}){min_pp}"
            med_cell = format_eur(s.median_price)
            max_cell = f"{format_eur(s.max_price)} ({s.max_chain}){max_pp}"
            sample_cell = f"n={s.sample_count}" if s.sample_count >= 3 else f"málo dát (n={s.sample_count})"
            latest_cell = f"{s.latest_date} ({s.latest_chain})"
            lines.append(
                f"| {_esc_cell(s.display_name)} "
                f"| {_esc_cell(s.base_unit)} "
                f"| {_esc_cell(min_cell)} "
                f"| {_esc_cell(med_cell)} "
                f"| {_esc_cell(max_cell)} "
                f"| {_esc_cell(sample_cell)} "
                f"| {_esc_cell(latest_cell)} |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_index_markdown(
    results: list[StoreResult],
    updated_at: dt.datetime,
    *,
    benchmark_count: int = 0,
    history_record_count: int = 0,
) -> str:
    ts_str = updated_at.strftime("%Y-%m-%d %H:%M %Z")
    total_offers = sum(len(r.offers) for r in results)
    lines: list[str] = [
        "# Akciové potraviny Slovensko",
        "",
        "Automaticky aktualizovaný prehľad akciových potravín zo slovenských reťazcov v čistom Markdown formáte pre AI agentov a rýchle vyhľadávanie.",
        "",
        f"- **Posledná aktualizácia:** {ts_str}",
        f"- **Spolu položiek:** {total_offers}",
        f"- **90-dňová cenová história:** [benchmarks.md](./benchmarks.md) ({benchmark_count} produktov / {history_record_count} unikátnych akciových záznamov)",
        "- **Plán aktualizácie:** Pondelok a štvrtok o 06:00 CET (GitHub Actions)",
        "",
        "## Reťazce",
        "",
        "| Reťazec | Markdown súbor | Položiek | Aktuálny leták / platnosť | Zdroj |",
        "|---|---|---:|---|---|",
    ]
    for r in results:
        validity = r.leaflet_validity or "aktuálne platné ponuky"
        lines.append(
            f"| {r.display_name} "
            f"| [{r.slug}.md](./{r.slug}.md) "
            f"| {len(r.offers)} "
            f"| {_esc_cell(validity)} "
            f"| {_esc_cell(r.source_label)} |"
        )

    lines.extend(
        [
            "",
            "## Cenové benchmarky (90 dní)",
            "",
            f"- [benchmarks.md](./benchmarks.md) – 90-dňové minimum, medián a maximum jednotkových cien (`€/kg`, `€/l`, `€/ks`) naprieč všetkými reťazcami.",
            "",
            "## Použitie pre AI agentov",
            "",
            "Každý súbor (`lidl.md`, `kaufland.md`, `tesco.md`, `billa.md`, `benchmarks.md`) je servovaný priamo ako čistý UTF-8 Markdown bez HTML obalu, zoskupený podľa potravinových kategórií.",
            "",
        ]
    )
    return "\n".join(lines)


def write_site_outputs(
    results: list[StoreResult],
    out_dir: Path,
    updated_at: dt.datetime | None = None,
    *,
    benchmarks: dict[tuple[str, str], BenchmarkStats] | None = None,
    history_record_count: int = 0,
) -> None:
    updated_at = updated_at or dt.datetime.now(tz=TZ_SK)
    out_dir.mkdir(parents=True, exist_ok=True)

    # .nojekyll ensures GitHub Pages serves raw .md files directly without Jekyll HTML wrapping
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    for res in results:
        md = render_store_markdown(res, updated_at, benchmarks=benchmarks)
        (out_dir / f"{res.slug}.md").write_text(md, encoding="utf-8")

    bm_map = benchmarks or {}
    bm_md = render_benchmarks_markdown(bm_map, updated_at, total_records=history_record_count)
    (out_dir / "benchmarks.md").write_text(bm_md, encoding="utf-8")

    index_md = render_index_markdown(
        results,
        updated_at,
        benchmark_count=len(bm_map),
        history_record_count=history_record_count,
    )
    (out_dir / "index.md").write_text(index_md, encoding="utf-8")

    # Lightweight index.html for human browser visitors at root URL `/`
    links_html = "\n".join(
        f'      <li><a href="./{r.slug}.md">{r.display_name} ({len(r.offers)} položiek)</a> – <code>/{r.slug}.md</code></li>'
        for r in results
    )
    html_content = f"""<!DOCTYPE html>
<html lang="sk">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Akciové potraviny Slovensko (Markdown feed)</title>
  <style>
    body {{ font-family: system-ui, sans-serif; max-width: 720px; margin: 2rem auto; padding: 0 1rem; line-height: 1.6; }}
    code {{ background: #f3f4f6; padding: 0.15rem 0.35rem; border-radius: 4px; }}
  </style>
</head>
<body>
  <h1>Akciové potraviny Slovensko</h1>
  <p>Posledná aktualizácia: <strong>{updated_at.strftime("%Y-%m-%d %H:%M %Z")}</strong></p>
  <p>Čisté Markdown súbory pre AI agentov:</p>
  <ul>
      <li><a href="./index.md">Prehľad všetkých reťazcov</a> – <code>/index.md</code></li>
      <li><a href="./benchmarks.md">90-dňové benchmarky jednotkových cien ({len(bm_map)} produktov)</a> – <code>/benchmarks.md</code></li>
{links_html}
  </ul>
</body>
</html>
"""
    (out_dir / "index.html").write_text(html_content, encoding="utf-8")
