"""Оценка по витринам. Не смешивать с адресными и демонстрационными ценами."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from fractions import Fraction
from math import ceil
from pathlib import Path
from urllib.parse import urlsplit

from . import model
from .magnit_catalog import package
from .market_feeds import NAMES


DB = Path(__file__).resolve().parents[1] / "retail-live.sqlite3"
STORES = {"magnit": "Магнит", "vkusvill": "ВкусВилл", **NAMES}
HOSTS = {"magnit.ru", "vkusvill.ru", "5ka.ru", "perekrestok.ru", "shopoclick.ru",
         "msk-dom.svetoforonline.ru", "mos.proshoper.ru"}
MOSCOW = timezone(timedelta(hours=3))
# Explicit SKU bindings only. Search hits may be cooked dishes, mixes or substitutes.
MATCHES = {
    "magnit": {
        "rice": "1000191853", "chicken": "1999900058", "eggs": "2047000007 2047000014",
        "onion": "9072651204 3413351102", "carrot": "9072651201 1445100176",
        "oil": "3020860002 2400010295", "buckwheat": "1000175641",
    },
    "vkusvill": {
        "rice": "89213 65824 56124", "chicken": "488 83024 24950", "eggs": "54978 69187",
        "onion": "605", "carrot": "606 18735", "oil": "35889", "lentils": "36616 46157",
        "buckwheat": "54124 28617", "mushrooms": "15263 23719 38956", "potatoes": "18941 97355",
        "olive-oil": "46047 46050 46052 46626 67366", "water": "371 373 43733 79663",
        "salt": "103071 66801", "yeast": "49988 73364", "soft-curd": "1698 37483 98015",
        "spaghetti": "116670 35197 781", "bacon": "128027 31952 61613 63071",
        "beef-mince": "62798 62809 78365", "arugula": "122384 1334 29850",
        "eggplant": "38412", "beet": "611 24010", "cream20": "122752 74057",
        "pumpkin": "1212 125538 17081 19365", "green-beans": "16091 33825",
        "dark-chocolate": "92780", "walnuts": "121295 15217 30584 70711",
        "brown-sugar": "18396 32706", "tomatoes": "58067", "peas": "29706 35212", "milk": "56484",
        "butter": "16306 43701", "sour-cream": "14526 63659 143", "curd": "185 27695 58940",
        "flour": "34306 43204 71556", "sugar": "35192 67632",
    },
}
SKU = {f"{store}:{code}": ingredient for store, items in MATCHES.items()
       for ingredient, codes in items.items() for code in codes.split()}
COMPARISON_SKU = {"sc-moloko-domik-v-derevne-0-95-l": "milk",
                  "sc-moloko-prostokvashino-0-93-l": "milk",
                  "sc-ris-natsional-900-g": "rice", "sc-ris-uvelka-400-g": "rice",
                  "sc-smetana-domik-v-derevne-300-g": "sour-cream",
                  "sc-smetana-prostokvashino-300-g": "sour-cream",
                  "sc-slivochnoe-maslo-ekomilk-180-g": "butter",
                  "sc-voda-svyatoy-istochnik-1-5-l": "water",
                  "sc-grudka-petelinka-450-g": "chicken",
                  "sc-maslo-podsolnechnoe-oleyna-1-l": "oil",
                  "sc-yaytsa-s1-okskoe-10-sht": "eggs", "sc-yaytsa-s1-selo-zelenoe-10-sht": "eggs"}


def products(path=DB, now=None):
    if not path.exists():
        snapshot = DB.parent / "pages" / "offers.json"
        return json.loads(snapshot.read_text(encoding="utf8")) if path == DB and snapshot.exists() else []
    now = now or datetime.now(UTC)
    today = now.astimezone(MOSCOW).date().isoformat()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("""SELECT data FROM (
            SELECT data, row_number() OVER (PARTITION BY product_id ORDER BY observed_at DESC, rowid DESC) AS n
            FROM observations WHERE scope='public_catalog') WHERE n=1""").fetchall()
    result = []
    for (raw,) in rows:
        row = json.loads(raw)
        url = urlsplit(row.get("url") or "")
        if url.scheme != "https" or url.netloc.removeprefix("www.") not in HOSTS:
            continue
        age = now - datetime.fromisoformat(row["observed_at"])
        item = {k: row.get(k) for k in ("product_id", "name", "retailer", "price_kopecks", "url",
                "promotion_text", "catalog_unit", "observed_at", "catalog_availability",
                "publisher", "region", "price_date", "valid_from", "valid_until")}
        item["ingredient"] = SKU.get(row["product_id"])
        if url.netloc == "shopoclick.ru":
            item["ingredient"] = COMPARISON_SKU.get(row["sku"])
        item["stale"] = not timedelta() <= age <= timedelta(hours=24)
        if item["price_date"] and item["price_date"] != today:
            item["stale"] = True
        if item["valid_until"] and not item["valid_from"] <= today <= item["valid_until"]:
            item["stale"] = True
        unit = row.get("catalog_unit")
        size = row.get("package") or package(row["name"])
        if unit == "кг":
            size = model.package("1 кг")
        elif unit and unit != "шт":
            size = package(unit)
        elif not size and item["ingredient"] not in ("eggs", "oil"):
            size = row.get("catalog_weight")
        item["size"] = size
        result.append(item)
    return result


def search(rows, query, stores=()):
    aliases = {"гречка": "греч", "яйца": "яйц", "курица": "филе грудки", "картошка": "картоф"}
    def normalize(text):
        return text.lower().replace("ё", "е").replace("’", "").replace("'", "")
    terms = [aliases.get(t, t) for t in normalize(query).split()]
    return [row for row in rows if (not stores or row["product_id"].split(":")[0] in stores)
            and all(t in normalize(row["name"] + " " + row["retailer"]) for t in terms)]


def quote(row, need):
    size = row["size"]
    price = row["price_kopecks"]
    if (row["ingredient"] != need["id"] or row["stale"] or not price or not size
            or size["unit"] != need["unit"] or row["catalog_availability"] == "out_of_stock"):
        return None
    amount = Fraction(str(need["to_buy"])) / (size["count"] * Fraction(str(size["amount_each"])))
    count = amount if row["catalog_unit"] == "кг" else ceil(amount)
    return {**row, "cost_kopecks": ceil(price * count), "count": float(count)}


def estimate(rows, basket, stores=()):
    needs = [n for n in basket["retailers"][0]["ingredients"] if n["status"] != "covered_by_pantry"]
    output = []
    available = {row["product_id"].split(":")[0] for row in rows if row["ingredient"] and not row["stale"]}
    for store in stores or tuple(k for k in STORES if k in MATCHES or k in available):
        offers = search(rows, "", [store])
        selected, missing = [], []
        for need in needs:
            options = [q for row in offers if (q := quote(row, need))]
            if options:
                selected.append(min(options, key=lambda q: q["cost_kopecks"]))
            else:
                missing.append(need["name"])
        output.append({"retailer": STORES[store], "items": selected, "missing": missing,
                       "total_kopecks": None if missing else sum(q["cost_kopecks"] for q in selected)})
    return {"kind": "public_catalog", "estimates": output}


def for_menu(result, stores=()):
    active = result.get("replacement") or result
    return estimate(products(), active["basket"], stores)
