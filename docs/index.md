# Akciové potraviny Slovensko

Automaticky aktualizovaný prehľad akciových potravín zo slovenských reťazcov v čistom Markdown formáte pre AI agentov a rýchle vyhľadávanie.

- **Posledná aktualizácia:** 2026-12-13 00:15 CET
- **Spolu položiek:** 1525
- **90-dňová cenová história:** [benchmarks.md](./benchmarks.md) (1431 produktov / 1677 unikátnych akciových záznamov)
- **Plán aktualizácie:** Pondelok a štvrtok o 06:00 CET (GitHub Actions)

## Reťazce

| Reťazec | Markdown súbor | Položiek | Aktuálny leták / platnosť | Zdroj |
|---|---|---:|---|---|
| Lidl Slovensko | [lidl.md](./lidl.md) | 29 | 07.12.2026 – 13.12.2026 | lidl.sk (oficiálne webové akcie) + endpoints.leaflets.schwarz (PDF leták) |
| Kaufland Slovensko | [kaufland.md](./kaufland.md) | 274 | aktuálne platné ponuky | zlacnene.sk (prísny filter predajcu: Kaufland) |
| Tesco Slovensko | [tesco.md](./tesco.md) | 267 | aktuálne platné ponuky | zlacnene.sk (prísny filter predajcu: Tesco) |
| Billa Slovensko | [billa.md](./billa.md) | 955 | 09.12.2026 – 15.12.2026 | billa.sk oficiálne API (KW 50/2026) |

## Cenové benchmarky (90 dní)

- [benchmarks.md](./benchmarks.md) – 90-dňové minimum, medián a maximum jednotkových cien (`€/kg`, `€/l`, `€/ks`) naprieč všetkými reťazcami.

## Použitie pre AI agentov

Každý súbor (`lidl.md`, `kaufland.md`, `tesco.md`, `billa.md`, `benchmarks.md`) je servovaný priamo ako čistý UTF-8 Markdown bez HTML obalu, zoskupený podľa potravinových kategórií.
