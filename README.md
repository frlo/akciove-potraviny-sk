# Akciové potraviny Slovensko

Bezúdržbový cloudový pipeline (GitHub Actions + GitHub Pages), ktorý 2× týždenne (pondelok a štvrtok o 06:00 CET) sťahuje aktuálne slovenské akciové ponuky potravín pre reťazce **Lidl**, **Kaufland**, **Tesco** a **Billa** a publikuje ich ako čisté, pre AI agentov ľahko čitateľné Markdown súbory.

## Výstupné súbory

- `/index.md` – prehľad všetkých reťazcov, počty položiek a dátum poslednej aktualizácie
- `/benchmarks.md` – 90-dňové benchmarky jednotkových cien (`€/kg`, `€/l`, `€/ks`) naprieč reťazcami (min., medián, max., veľkosť vzorky, posledná akcia)
- `/lidl.md` – aktuálne akciové potraviny Lidl SK (`lidl.sk` + odkaz na aktuálny PDF leták cez `endpoints.leaflets.schwarz`)
- `/kaufland.md` – aktuálne akciové potraviny Kaufland SK (`zlacnene.sk` s prísnym overením predajcu `Kaufland`)
- `/tesco.md` – aktuálne akciové potraviny Tesco SK (`zlacnene.sk` s prísnym overením predajcu `Tesco`)
- `/billa.md` – aktuálne akciové potraviny Billa SK (oficiálne `billa.sk/api/product-discovery` JSON API pre aktuálny týždenný leták)
- `data/price_history.json` – deduplikovaná 90-dňová história normalizovaných jednotkových cien (automaticky commitovaná späť do repozitára)

## Lokálne spustenie

Skript využíva výhradne štandardnú knižnicu Pythonu (žiadne externé balíčky, žiadny headless browser, žiadne platené API):

```bash
python -u update.py --strict
```

Výstupné Markdown súbory sa vygenerujú do priečinka `docs/`.

## Automatizácia

- Plánované spúšťanie cez GitHub Actions (`.github/workflows/update.yml`): pondelok a štvrtok o 06:00 CET (`0 5 * * 1,4` UTC)
- Manuálne spustenie kedykoľvek (aj z mobilnej aplikácie GitHub) cez `workflow_dispatch`
- Publikácia priamo na GitHub Pages vrátane `.nojekyll`, takže `.md` súbory sú servované ako čistý UTF-8 Markdown bez HTML obalu.
