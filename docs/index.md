# Akciové potraviny Slovensko

Automaticky aktualizovaný prehľad akciových potravín zo slovenských reťazcov v čistom Markdown formáte pre AI agentov a rýchle vyhľadávanie.

- **Posledná aktualizácia:** 2026-12-17 12:31 CET
- **Spolu položiek:** 1728
- **90-dňová cenová história:** [benchmarks.md](./benchmarks.md) (2755 produktov / 3535 unikátnych akciových záznamov)
- **Plán aktualizácie:** Pondelok a štvrtok o 06:00 CET (GitHub Actions)

## Reťazce

| Reťazec | Markdown súbor | Položiek | Aktuálny leták / platnosť | Zdroj |
|---|---|---:|---|---|
| Lidl Slovensko | [lidl.md](./lidl.md) | 22 | 14.12.2026 – 20.12.2026 | lidl.sk (oficiálne webové akcie) + endpoints.leaflets.schwarz (PDF leták) |
| Kaufland Slovensko | [kaufland.md](./kaufland.md) | 248 | aktuálne platné ponuky | zlacnene.sk (prísny filter predajcu: Kaufland) |
| Tesco Slovensko | [tesco.md](./tesco.md) | 284 | aktuálne platné ponuky | zlacnene.sk (prísny filter predajcu: Tesco) |
| Billa Slovensko | [billa.md](./billa.md) | 1174 | 16.12.2026 – 22.12.2026 | billa.sk oficiálne API (KW 51/2026) |

## Cenové benchmarky (90 dní)

- [benchmarks.md](./benchmarks.md) – 90-dňové minimum, medián a maximum jednotkových cien (`€/kg`, `€/l`, `€/ks`) naprieč všetkými reťazcami.

## Použitie pre AI agentov

Každý súbor (`lidl.md`, `kaufland.md`, `tesco.md`, `billa.md`, `benchmarks.md`) je servovaný priamo ako čistý UTF-8 Markdown bez HTML obalu, zoskupený podľa potravinových kategórií.
