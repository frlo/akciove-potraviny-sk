"""Data models, formatting helpers, unit price computation, and category mapping."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def get_sk_tz() -> dt.tzinfo:
    """Return Europe/Bratislava timezone, with stdlib CET/CEST fallback on Windows without tzdata."""
    try:
        return ZoneInfo("Europe/Bratislava")
    except ZoneInfoNotFoundError:
        now_utc = dt.datetime.now(dt.timezone.utc)
        year = now_utc.year
        mar31 = dt.datetime(year, 3, 31, 1, 0, tzinfo=dt.timezone.utc)
        dst_start = mar31 - dt.timedelta(days=(mar31.weekday() + 1) % 7)
        oct31 = dt.datetime(year, 10, 31, 1, 0, tzinfo=dt.timezone.utc)
        dst_end = oct31 - dt.timedelta(days=(oct31.weekday() + 1) % 7)
        if dst_start <= now_utc < dst_end:
            return dt.timezone(dt.timedelta(hours=2), name="CEST")
        return dt.timezone(dt.timedelta(hours=1), name="CET")


CATEGORY_ORDER = [
    "Ovocie a zelenina",
    "Mäso a hydina",
    "Údeniny a lahôdky",
    "Ryby a morské plody",
    "Mliečne výrobky a syry",
    "Pečivo",
    "Trvanlivé potraviny",
    "Mrazené potraviny",
    "Dochucovadlá a oleje",
    "Cukrovinky a pochutiny",
    "Nealkoholické nápoje",
    "Káva a čaj",
    "Alkoholické nápoje",
    "Detská výživa",
    "Ostatné potraviny",
]


@dataclass
class Offer:
    store: str
    name: str
    category: str
    packaging: str = ""
    price: float | None = None
    old_price: float | None = None
    unit_price: str = ""
    discount_pct: int | None = None
    valid_from: str = ""
    valid_to: str = ""
    loyalty_price: float | None = None
    loyalty_note: str = ""
    extra_note: str = ""
    regular_is_promo: bool = True


@dataclass
class StoreResult:
    slug: str
    display_name: str
    source_label: str
    source_url: str
    offers: list[Offer] = field(default_factory=list)
    leaflet_title: str = ""
    leaflet_validity: str = ""
    leaflet_pdf_url: str = ""
    notes: list[str] = field(default_factory=list)


def format_eur(value: float | None) -> str:
    if value is None:
        return "–"
    return f"{value:.2f}".replace(".", ",") + " €"


def clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").replace("﹪", "%").strip()


def extract_packaging_from_text(text: str) -> str:
    """Extract packaging/weight/volume snippet from product title or description."""
    if not text:
        return ""
    patterns = [
        r"\b\d+\s*[x×]\s*\d+(?:[,\.]\d+)?\s*(?:kg|g|ml|l|ks)\b",
        r"\b\d+(?:[,\.]\d+)?\s*(?:kg|g|ml|l|ks)\b",
        r"\bcena\s+za\s+\d+\s*(?:kg|g|ml|l|ks)\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return clean_whitespace(m.group(0)).replace("×", "x")
    return ""


def compute_unit_price(price: float | None, packaging: str, context_text: str = "") -> str:
    """Deterministically compute €/kg or €/l when price and unambiguous weight/volume exist."""
    if price is None or price <= 0 or not packaging:
        return ""

    ctx = (context_text or "").lower()
    pkg = packaging.lower().replace("×", "x")

    # Skip counter-sold / dual-weight labels where 100g is listed next to a per-kg price
    if any(tok in ctx for tok in ("pultový predaj", "/pult", "/1kg", "/ 1kg", "/cca", "cca ")) or "/" in pkg:
        return ""
    if "od " in pkg or "cca" in pkg:
        return ""

    m_multi = re.search(r"(\d+)\s*x\s*(\d+(?:[,\.]\d+)?)\s*(kg|g|ml|l)\b", pkg)
    if m_multi:
        count = float(m_multi.group(1))
        qty = float(m_multi.group(2).replace(",", "."))
        unit = m_multi.group(3)
        total = count * qty
    else:
        m_single = re.search(r"(\d+(?:[,\.]\d+)?)\s*(kg|g|ml|l)\b", pkg)
        if not m_single:
            return ""
        total = float(m_single.group(1).replace(",", "."))
        unit = m_single.group(2)

    if total <= 0:
        return ""

    # Sanity guard: if packaging is 100g and price >= 4 €, on SK aggregators this is almost always a per-kg counter price
    if unit == "g" and total <= 100 and price >= 4.0 and "cena za 100" not in pkg:
        return ""

    if unit == "g":
        per_kg = price / (total / 1000.0)
        return f"{per_kg:.2f}".replace(".", ",") + " €/kg"
    if unit == "kg":
        per_kg = price / total
        return f"{per_kg:.2f}".replace(".", ",") + " €/kg"
    if unit == "ml":
        per_l = price / (total / 1000.0)
        return f"{per_l:.2f}".replace(".", ",") + " €/l"
    if unit == "l":
        per_l = price / total
        return f"{per_l:.2f}".replace(".", ",") + " €/l"
    return ""


NON_FOOD_KEYWORDS = (
    "šampón", "sampon", "sprchov", "zubná pasta", "zubna pasta", "zubná kefka",
    "ústna voda", "ustna voda",
    "dezodorant", "antiperspirant", "telové mlieko", "krém na ruky", "krém na tvár",
    "micelárna", "pleťov", "kozmetik", "make-up", "lak na vlasy", "balzam na vlasy",
    "kondicionér", "farba na vlasy", "holiac", "žiletk", "pena na holenie", "mydlo ",
    "prací gél", "praci gel", "prací prášok", "pracie kapsul", "aviváž", "avivaz",
    "prostriedok na riad", "tablety do umývačky", "kapsuly do umývačky",
    "jar platinum", "jar na riad", "jar sensitive", "jar lemon", "jar tea", "jar extra",
    "jar granát", "jar jablk", "jar pomaranč", "jar citrón", "jar malina", "jar levanduľ",
    "pur bals", "pur power", "pur secrets",
    "čistiaci prostriedok", "čistič", "wc blok", "wc gél", "savo", "domestos", "cif ",
    "bref ", "persil", "ariel", "lenor", "coccolino", "somat", "finish ", "perwoll",
    "silan", "woolite", "lanz", "bonux", "rex ", "tide ", "palmex",
    "toaletný papier", "toaletny papier", "kuchynské utierky", "papierové vreckovky",
    "vlhčené obrúsky", "hygienické vložky", "tampóny", "plienky", "pampers",
    "krmivo pre", "pre psy", "pre mačky", "pre mačiatka", "pre šteniatka",
    "whiskas", "pedigree", "friskies", "felix ", "purina", "brit ", "paštéta pre psy",
    "sheba ", "gourmet gold", "kitekat", "chappi", "darling ", "cesar ",
    "kapsička pre", "stelivo", "maškrt pre ps", "granule pre",
    "sviečka", "sviečky", "kvetináč", "batérie ", "žiarovk", "alobal", "papier na pečenie",
    "potravinová fólia", "vrecia na odpad", "hubky na riad", "utierka z mikrovlákna",
    "panvica", "hrniec", "pohár na", "tanier", "príbor", "termoska", "dóza",
    "ponožky", "tričko", "pyžamo", "papuče", "hračka", "lego ", "puzzle",
    "nivea", "dove ", "colgate", "oral-b", "elmex", "sensodyne", "garnier",
    "head & shoulders", "pantene", "syoss", "gliss", "schwarzkopf", "fa ",
    "old spice", "rexona", "axe ", "palmolive", "lactacyd", "always", "ob ",
    "l'oreal", "loreal", "gillette", "wilkinson", "str8", "adidas ", "borotalco",
    "zewa", "tento", "harmasan", "regina ", "paloma", "bella ", "naturella", "libresse",
    "frosch", "ajax", "mr. proper", "pronto", "vanish", "calgon", "clin ", "duck ",
    "air wick", "glade", "ambi pur", "vileda", "spontex",
)


def is_non_food_name(name: str) -> bool:
    low = f" {name.lower()} "
    if any(kw in low for kw in NON_FOOD_KEYWORDS):
        return True
    # Catch standalone "Jar <size>" dishwashing liquid (not "jarná cibuľka")
    if re.match(r"^jar\s+", name.lower()) and any(u in name.lower() for u in ("ml", " l", "ks", "kaps", "tabl")):
        return True
    return False


def classify_food_category(name: str) -> str:
    """Deterministic Slovak food category classifier (compound/processed foods before raw produce)."""
    low = f" {name.lower()} "

    # 1. Detská výživa
    if any(k in low for k in (
        "sunar", "hipp", "hami", "nutrilon", "beba", "dojčensk", "kapsička ovocn",
        "detská výživa", "ovocná desiata", "ovocné pyré", "príkrm", "hello ovocn",
    )):
        return "Detská výživa"

    # 2. Káva a čaj (+ kakao / granko)
    if any(k in low for k in (
        "káva", "kava", "espresso", "nescafe", "nescafé", "jacobs", "lavazza", "tchibo",
        "popradská", "popradska", "dolce gusto", "tassimo", "l'or", " l or ", "cappuccino",
        "čaj ", " čaj", "pickwick", "teekanne", "lipton", "rooibos", "bylinný", "bercoff",
        "caro ", "granko",
    )):
        return "Káva a čaj"

    # 3. Alkoholické nápoje (before produce so marhuľovica / ron banana / ovocné víno land here!)
    if any(k in low for k in (
        "pivo", "ležiak", "radler", "pilsner", "kozel", "zlatý bažant", "šariš", "saris",
        "corgoň", "krušovice", "budvar", "heineken", "stella artois", "staropramen", "birell",
        "víno", "vino", "prosecco", "sekt", "hubert", "cabernet", "merlot", "rizling",
        "frankovka", "rulandsk", "chardonnay", "sauvignon", "tramín", "veltlín", "muškát",
        "vodka", "rum ", "ron ", "gin ", "whisky", "whiskey", "bourbon", "borovička", "borovicka",
        "slivovica", "hruškovica", "marhuľovica", "čerešňovica", "malinovica", "pálenka", "destilát",
        "fernet", "becherovka", "jägermeister", "jagermeister", "likér", "liker", "baileys",
        "aperol", "martini", "campari", "tequila", "koňak", "brandy", "spisska", "spišská",
        "nicolaus", "božkov", "captain morgan", "jameson", "jack daniel", "ballantine",
        "absolut", "finlandia", "alk.", "% alk",
    )):
        return "Alkoholické nápoje"

    # 4. Nealkoholické nápoje (before produce so citrón/mango/hruška drinks land here!)
    if any(k in low for k in (
        "mineráln", "pramenit", "voda ", "budiš", "mitická", "rajec", "mattoni", "magnesia",
        "fatra", "zlatá studňa", "drwitt", "dr.witt", "dr witt", "vitamin water", "oshee",
        "coca-cola", "coca cola", "pepsi", "kofola", "vinea", "fanta", "sprite", "7up",
        "mirinda", "schweppes", "kinley", "džús", "dzus", "nektár", "nektar", "happy day",
        "rauch", "pfanner", "relax ", "caprio", "jupí", "jupi", "sirup", "ľadový čaj",
        "ice tea", "fuzetea", "fuze tea", "red bull", "monster ", "hell ", "semtex",
        "energetický nápoj", "limonáda", "tonic", "tonik", "nealko", "aloe vera", "smoothie",
    )):
        return "Nealkoholické nápoje"

    # 5. Mrazené potraviny (before produce so Algida mango ice cream lands here!)
    if any(k in low for k in (
        "mrazen", "zmrzlin", "nanuk", "algida", "viennetta", "magnum ", "cornetto",
        "míša", "prima ", "hranolky", "pizza ", "pirohy", "knedličky", "lístkové cesto",
        "rybie prsty",
    )):
        return "Mrazené potraviny"

    # 6. Ryby a morské plody (before produce so Rio Mare citrón lands here!)
    if any(k in low for k in (
        "losos", "kapor", "treska", "tuniak", "makrela", "sardink", "pstruh", "zubáč",
        "pangasius", "sumček", "krevety", "kalamár", "rybí", "rybie", "ryba", "fileta z ",
        "filé ", "sleď", "zavináč", "šproty", "kaviár", "surimi", "rio mare",
    )):
        return "Ryby a morské plody"

    # 7. Údeniny a lahôdky (before produce so parížsky/lahôdkový/diabolský šalát & cesnakový bok land here!)
    if any(k in low for k in (
        "šunka", "sunka", "saláma", "salama", "klobása", "klobasa", "párky", "parky",
        "slanina", "paštéta", "pasteta", "tlačenka", "jaternica", "krvavnička", "špekáčky",
        "spekacky", "moravské mäso", "údené", "udene", "údený", "udeny", "bôčik", "bocik",
        "cesnakový bok", "nátierka", "natierka", "parížsky šalát", "vlašský šalát",
        "lahôdkový šalát", "diabolský šalát", "bulharský šalát", "vajíčkový šalát",
        "feferónový šalát", "zemiakový šalát", "treska v majonéze", "hummus", "bageta ",
        "wrap ", "sendvič", "sandwich", "onigiri", "sushi", "olivy", "huspenina",
    )):
        return "Údeniny a lahôdky"

    # 8. Mäso a hydina
    if any(k in low for k in (
        "kuracie", "kurča", "kurca", "mork", "morčacie", "kačica", "kacica", "hus ",
        "bravčov", "bravcov", "hovädzi", "hovadzi", "teľaci", "telaci", "jahňac", "králik",
        "jelen", "divin", "karé", "kare", "krkovička", "pliecko", "plece", "stehno", "stehná",
        "krídla", "prsia", "prsné", "rezne", "steak", "mleté mäso", "mäso ", "maso ",
        "pečeň", "rebierka", "koleno", "guláš",
    )):
        return "Mäso a hydina"

    # 9. Mliečne výrobky a syry (before produce so Pribináček banán/jahoda & ovocné jogurty land here!)
    if any(k in low for k in (
        "mlieko", "jogurt", "smotan", "tvaroh", "maslo", "margarín", "margarin", "hera",
        "rama ", "flora ", "syr ", "syry", "eidam", "gouda", "ementál", "cheddar", "čedar",
        "parmezán", "mozzarella", "camembert", "hermelín", "encian", "niva", "bryndza",
        "parenica", "korbáčik", "nite ", "oštiepok", "lučina", "philadelphia", "mascarpone",
        "ricotta", "cottage", "kefír", "kefir", "acidko", "zakysan", "puding", "pribináč",
        "pribinacek", "monte ", "actimel", "activia", "rajo", "tami ", "sabi ", "zvolenský",
        "liptov ", "karička", "bambino", "vajcia", "vajíčka", "salko", "termix", "miláčik",
    )):
        return "Mliečne výrobky a syry"

    # 10. Pečivo
    if any(k in low for k in (
        "chlieb", "rožok", "rožky", "bageta", "bagetka", "žemľa", "žemle", "kajzerka",
        "ciabatta", "croissant", "donut", "šiška", "koláč", "bábovka", "vianočka", "mazanec",
        "závin", "pagáč", "praclík", "toast", "toust", "tortilla", "knäckebrot", "sucháre",
        "strúhanka", "makovka", "knedla", "knedľa", "halušky", "halusky",
    )):
        return "Pečivo"

    # 11. Dochucovadlá a oleje
    if any(k in low for k in (
        "olej", "ocot", "kečup", "horčica", "majonéza", "tatárska", "dresing", "omáčka",
        "pesto", "soľ ", "korenie", "vegeta", "podravka", "bujón", "masox", "polievka vrec",
        "pretlak", "pasírované", "chren", "sójová", "hellmann",
    )):
        return "Dochucovadlá a oleje"

    # 12. Cukrovinky a pochutiny (before produce so zemiakové lupienky/tyčinky, sušené ovocie/semienka land here!)
    if any(k in low for k in (
        "čokolád", "cokolad", "milka", "lindt", "orion", "studentská", "figaro", "kinder",
        "ferrero", "raffaello", "merci", "toffifee", "bonboniéra", "pralink", "cukríky",
        "haribo", "jojo ", "mentos", "orbit", "žuvačk", "sušienk", "oblátk", "horalky",
        "mila ", "tatranky", "kavenky", "opavia", "be-be", "bebe ", "oreo", "piškóty",
        "perník", "tyčink", "snickers", "twix", "mars ", "bounty", "kitkat", "lion ",
        "chips", "čipsy", "lupienky", "lays", "slovakia ", "pringles", "chrumk", "krekry",
        "orechy", "mandle", "kešu", "pistácie", "arašidy", "lieskov", "semienka", "semená",
        "pukance", "popcorn", "marcipán", "nugát", "nutella", "sušené mrazom", "sušené ",
        "susené", "nice bites", "mogyi",
    )):
        return "Cukrovinky a pochutiny"

    # 13. Trvanlivé potraviny (before produce so džem, ovsená kaša, sterilizované uhorky/hrášok land here!)
    if any(k in low for k in (
        "múka", "muka", "cukor", "ryža", "ryza", "cestovin", "špagety", "kolienka", "penne",
        "fusilli", "rezance", "krúpy", "krupica", "ovsené vločky", "vločky", "müsli", "musli",
        "cereálie", "cornflakes", "kaša", "kasa ", "strukovin", "šošovica", "cícer", "konzerv",
        "kompót", "lekvár", "džem", "dzem", "med ", "pudink", "kypriaci", "vanilínový",
        "droždie", "kakao", "škrob", "sójov", "tofu", "bonduelle", "steril", "kvas.kapusta",
        "kvasená kapusta", "v slan.nál", "farmer uhorky", "nakladan",
    )):
        return "Trvanlivé potraviny"

    # 14. Ovocie a zelenina (fresh produce)
    if any(k in low for k in (
        "jablk", "hrušk", "banán", "banan", "pomaranč", "mandarín", "citrón", "limetk",
        "grep", "hrozno", "jahod", "čučoriedk", "cucoriedk", "malin", "černic", "kivi", "kiwi",
        "mango", "ananás", "avokád", "melón", "slivk", "broskyň", "nektárink", "marhuľ",
        "čerešn", "datle", "figy", "granátové", "paradajk", "rajčiak", "uhork", "paprik",
        "zemiak", "cibuľ", "cesnak", "mrkv", "petržlen", "zeler", "kapust", "karfiol",
        "brokolic", "šalát ", "salat ", "rukola", "špenát", "cuketa", "baklažán", "tekvic",
        "reďkovk", "pór", "kukurica", "hrášok", "fazuľ", "šampiňón", "hliva", "bylinky",
        "zázvor", "zelenina",
    )):
        return "Ovocie a zelenina"

    return "Ostatné potraviny"
