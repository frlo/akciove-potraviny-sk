"""Compact, AI-agent-friendly Markdown generator for Slovak grocery deals."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from pathlib import Path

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


def render_store_markdown(result: StoreResult, updated_at: dt.datetime) -> str:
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
        lines.append("| Produkt | Balenie | Akciová cena | Jednotková cena | Zľava | Platnosť | Vernostná appka |")
        lines.append("|---|---|---:|---:|---:|---|---|")
        for o in items:
            disc = f"-{o.discount_pct} %" if o.discount_pct else "–"
            lines.append(
                f"| {_esc_cell(o.name)} "
                f"| {_esc_cell(o.packaging)} "
                f"| {_esc_cell(_format_price_cell(o))} "
                f"| {_esc_cell(o.unit_price)} "
                f"| {disc} "
                f"| {_esc_cell(_format_validity(o))} "
                f"| {_esc_cell(_format_loyalty(o))} |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_index_markdown(results: list[StoreResult], updated_at: dt.datetime) -> str:
    ts_str = updated_at.strftime("%Y-%m-%d %H:%M %Z")
    total_offers = sum(len(r.offers) for r in results)
    lines: list[str] = [
        "# Akciové potraviny Slovensko",
        "",
        "Automaticky aktualizovaný prehľad akciových potravín zo slovenských reťazcov v čistom Markdown formáte pre AI agentov a rýchle vyhľadávanie.",
        "",
        f"- **Posledná aktualizácia:** {ts_str}",
        f"- **Spolu položiek:** {total_offers}",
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
            "## Použitie pre AI agentov",
            "",
            "Každý súbor (`lidl.md`, `kaufland.md`, `tesco.md`, `billa.md`) je servovaný priamo ako čistý UTF-8 Markdown bez HTML obalu, zoskupený podľa potravinových kategórií.",
            "",
        ]
    )
    return "\n".join(lines)


def write_site_outputs(results: list[StoreResult], out_dir: Path, updated_at: dt.datetime | None = None) -> None:
    updated_at = updated_at or dt.datetime.now(tz=TZ_SK)
    out_dir.mkdir(parents=True, exist_ok=True)

    # .nojekyll ensures GitHub Pages serves raw .md files directly without Jekyll HTML wrapping
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    for res in results:
        md = render_store_markdown(res, updated_at)
        (out_dir / f"{res.slug}.md").write_text(md, encoding="utf-8")

    index_md = render_index_markdown(results, updated_at)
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
{links_html}
  </ul>
</body>
</html>
"""
    (out_dir / "index.html").write_text(html_content, encoding="utf-8")
