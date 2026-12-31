# Akciové potraviny Slovensko

Automaticky aktualizovaný prehľad akciových potravín zo slovenských reťazcov v čistom Markdown formáte pre AI agentov a rýchle vyhľadávanie.

- **Posledná aktualizácia:** 2026-12-31 13:56 CET
- **Spolu položiek:** 1448
- **90-dňová cenová história:** [benchmarks.md](./benchmarks.md) (3725 produktov / 5217 unikátnych akciových záznamov)
- **Plán aktualizácie:** Pondelok a štvrtok o 06:00 CET (GitHub Actions)

## Reťazce

| Reťazec | Markdown súbor | Položiek | Aktuálny leták / platnosť | Zdroj |
|---|---|---:|---|---|
| Lidl Slovensko | [lidl.md](./lidl.md) | 9 | 28.12.2026 – 03.01.2027 | lidl.sk (oficiálne webové akcie) + endpoints.leaflets.schwarz (PDF leták) |
| Kaufland Slovensko | [kaufland.md](./kaufland.md) | 236 | aktuálne platné ponuky | zlacnene.sk (prísny filter predajcu: Kaufland) |
| Tesco Slovensko | [tesco.md](./tesco.md) | 261 | aktuálne platné ponuky | zlacnene.sk (prísny filter predajcu: Tesco) |
| Billa Slovensko | [billa.md](./billa.md) | 942 | 23.12.2026 – 29.12.2026 | billa.sk oficiálne API (KW 52/2026) |

## Cenové benchmarky (90 dní)

- [benchmarks.md](./benchmarks.md) – 90-dňové minimum, medián a maximum jednotkových cien (`€/kg`, `€/l`, `€/ks`) naprieč všetkými reťazcami.

## Použitie pre AI agentov

Každý súbor (`lidl.md`, `kaufland.md`, `tesco.md`, `billa.md`, `benchmarks.md`) je servovaný priamo ako čistý UTF-8 Markdown bez HTML obalu, zoskupený podľa potravinových kategórií.
