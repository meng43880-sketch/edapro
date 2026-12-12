"""SQLite-каталог и сравнение наблюдений в заданном контексте."""

import json
import sqlite3
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import chain, groupby

from .model import fields, key, offer, product, retailer_key


SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    scope TEXT NOT NULL,
    id TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (scope, id)
);
CREATE TABLE IF NOT EXISTS retailer_skus (
    scope TEXT NOT NULL,
    retailer TEXT NOT NULL,
    sku TEXT NOT NULL,
    product_id TEXT NOT NULL,
    PRIMARY KEY (scope, retailer, sku),
    FOREIGN KEY (scope, product_id) REFERENCES products (scope, id)
);
CREATE TABLE IF NOT EXISTS observations (
    scope TEXT NOT NULL,
    product_id TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (scope, product_id, data),
    FOREIGN KEY (scope, product_id) REFERENCES products (scope, id)
);
CREATE INDEX IF NOT EXISTS observations_timeline ON observations(scope, product_id, observed_at);
"""


def connect(path):
    database = sqlite3.connect(path)
    try:
        database.execute("PRAGMA foreign_keys = ON")
        database.executescript(SCHEMA)
    except sqlite3.Error:
        database.close()
        raise
    return database


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def import_file(database, path):
    with path.open(encoding="utf-8-sig") as stream:
        batch = json.load(stream, parse_float=Decimal)
    return import_batch(database, batch)


def normalized_batch(batch):
    fields(batch, ("version", "kind", "products", "offers"), "пакет импорта")
    if type(batch["version"]) is not int or batch["version"] != 1:
        raise ValueError("поддерживается только версия JSON 1")
    kind = batch["kind"]
    if kind not in ("demo", "manual", "archive"):
        raise ValueError("kind — ожидается demo, manual или archive")
    if not isinstance(batch["products"], list) or not isinstance(batch["offers"], list):
        raise ValueError("products и offers должны быть массивами")
    products = []
    for index, value in enumerate(batch["products"], 1):
        try:
            products.append(product(value))
        except ValueError as error:
            raise ValueError(f"товар №{index}: {error}") from error
    offers = []
    for index, value in enumerate(batch["offers"], 1):
        try:
            offers.append(offer(value, kind))
        except ValueError as error:
            raise ValueError(f"предложение №{index}: {error}") from error
    return kind, products, offers


def put_product(database, scope, item):
    code = item["id"]
    cursor = database.execute("INSERT OR IGNORE INTO products VALUES (?, ?, ?)", (scope, code, encode(item)))
    if cursor.rowcount:
        return 1
    if scope == "public_catalog":
        database.execute("UPDATE products SET data = ? WHERE scope = ? AND id = ?", (encode(item), scope, code))
        return 0
    stored, = database.execute("SELECT data FROM products WHERE scope = ? AND id = ?", (scope, code)).fetchone()
    current = json.loads(stored)
    for field in ("name", "brand"):
        if current[field] and item[field] and current[field].casefold() != item[field].casefold():
            raise ValueError(f"код {code} уже используется для товара с другим значением {field}")
    if current["package"] and item["package"] and current["package"] != item["package"]:
        raise ValueError(f"код {code} уже используется для другой фасовки")
    updated = {field: value if value is not None else item[field] for field, value in current.items()}
    if updated != current:
        database.execute("UPDATE products SET data = ? WHERE scope = ? AND id = ?", (encode(updated), scope, code))
    return 0


def put_offer(database, scope, item):
    code = item["product_id"]
    sku_key = (scope, item["retailer_key"], item["sku"])
    existing = database.execute("SELECT product_id FROM retailer_skus WHERE scope = ? AND retailer = ? AND sku = ?", sku_key).fetchone()
    if existing and existing[0] != code:
        raise ValueError(f"артикул {item['sku']} сети {item['retailer']} уже связан с другим товаром")
    try:
        if existing is None:
            database.execute("INSERT INTO retailer_skus VALUES (?, ?, ?, ?)", (*sku_key, code))
        cursor = database.execute(
            "INSERT OR IGNORE INTO observations VALUES (?, ?, ?, ?)",
            (scope, code, item["observed_at"], encode(item)),
        )
    except sqlite3.IntegrityError as error:
        raise ValueError(f"неизвестный код товара {code}") from error
    return cursor.rowcount


def import_batch(database, batch):
    kind, products, offers = normalized_batch(batch)
    scope = "demo" if kind == "demo" else "real"
    return {"kind": kind, **save_batch(database, scope, products, offers)}


def save_batch(database, scope, products, offers):
    # Блокировка до первого чтения связи между артикулом и товаром.
    with database:
        database.execute("BEGIN IMMEDIATE")
        new_products = sum(put_product(database, scope, item) for item in products)
        new_offers = sum(put_offer(database, scope, item) for item in offers)
    return {"products_added": new_products, "offers_added": new_offers}


def save_public(database, items, provider="vkusvill"):
    products = []
    offers = []
    for item in items:
        code = key(f"{provider}:{item['sku']}", "код товара")
        products.append({"id": code, "name": item["name"], "brand": item.get("brand"),
                         "package": item.get("package")})
        observation = dict(item)
        price = observation.pop("catalog_price_kopecks")
        offers.append({
            **observation,
            "product_id": code,
            "retailer_key": retailer_key(item["retailer"]),
            "price_kopecks": price,
            "promotion": None,
        })
    return save_batch(database, "public_catalog", products, offers)


def search(database, query, scope="real"):
    terms = key(query, "запрос").replace("ё", "е").split()
    rows = database.execute("SELECT data FROM products WHERE scope = ? ORDER BY id", (scope,))
    matches = []
    for row, in rows:
        item = json.loads(row)
        searchable = " ".join((item["name"], item["brand"] or "", item["id"])).casefold().replace("ё", "е")
        if all(term in searchable for term in terms):
            matches.append(item)
    return matches


def offer_history(database, code, scope="real"):
    rows = database.execute(
        "SELECT data FROM observations WHERE scope = ? AND product_id = ? ORDER BY observed_at DESC, data",
        (scope, key(code, "код товара")),
    )
    return [json.loads(data) for (data,) in rows]


def latest_offers(observations, where, at):
    matching = []
    for data in observations:
        item = json.loads(data)
        if item["context"] != where:
            continue
        item["retailer_key"] = retailer_key(item["retailer"])
        matching.append(item)
    matching.sort(key=lambda item: (item["retailer_key"], item["sku"], item["observed_at"]))
    for _, group in groupby(matching, key=lambda item: (item["retailer_key"], item["sku"])):
        history = list(group)
        # Архив остаётся в истории и не вытесняет ручное наблюдение.
        observed = [item for item in history if item["source_kind"] != "archive"]
        history = observed or history
        history_at_time = [item for item in history if item["observed_at"] <= at]
        available = history_at_time or history
        latest = available[-1]["observed_at"] if history_at_time else available[0]["observed_at"]
        yield [item for item in available if item["observed_at"] == latest]


def reason(item, cutoff, at, demo, has_package):
    if item["observed_at"] > at:
        return "future_observation"
    if not demo and item["source_kind"] != "manual":
        return "archived_observation"
    if item["price_status"] != "confirmed":
        return "price_not_confirmed"
    if item["observed_at"] < cutoff:
        return "stale_observation"
    if item["availability"] != "in_stock":
        return "stock_not_confirmed"
    if not has_package:
        return "package_unknown"
    return None


def comparison_cutoff(where, at, max_age_hours):
    if None in where.values():
        raise ValueError("для сравнения укажите город, место и канал")
    if where["location_kind"] not in ("address", "zone"):
        raise ValueError("для межсетевого сравнения используйте общий адрес или зону")
    if type(max_age_hours) is not int or not 1 <= max_age_hours <= 24 * 365:
        raise ValueError("срок свежести — от 1 до 8760 часов")
    return (datetime.fromisoformat(at) - timedelta(hours=max_age_hours)).isoformat(timespec="microseconds")


def confirmed_offers(observation_rows, where, at, cutoff, demo, has_package):
    candidates = []
    excluded = []
    for observations in latest_offers(observation_rows, where, at):
        terms = {(item["price_status"], item["price_kopecks"], item["availability"]) for item in observations}
        if len(terms) > 1:
            excluded.extend({"reason": "conflicting_observations", "offer": item} for item in observations)
            continue
        eligible = []
        for item in observations:
            exclusion = reason(item, cutoff, at, demo, has_package)
            if exclusion:
                excluded.append({"reason": exclusion, "offer": item})
            else:
                eligible.append(item)
        if eligible:
            candidates.append(eligible[0])

    candidates.sort(key=lambda item: (item["price_kopecks"], item["retailer_key"], item["sku"]))
    return candidates, excluded


def offer_candidates(database, codes, where, at, max_age_hours, demo=False):
    """Снимок предложений по всем выбранным товарам, включая разные артикулы одной сети."""
    cutoff = comparison_cutoff(where, at, max_age_hours)
    scope = "demo" if demo else "real"
    product_ids = sorted({key(code, "код товара") for code in codes})
    if not product_ids:
        return {}
    placeholders = ", ".join("?" for _ in product_ids)
    rows = database.execute(
        f"""
        SELECT products.id, products.data, observations.data
        FROM products
        LEFT JOIN observations ON observations.scope = products.scope AND observations.product_id = products.id
        WHERE products.scope = ? AND products.id IN ({placeholders})
        ORDER BY products.id
        """,
        (scope, *product_ids),
    )
    results = {}
    for product_id, group in groupby(rows, key=lambda row: row[0]):
        row = next(group)
        saved_product = json.loads(row[1])
        observations = (observation for _, _, observation in chain((row,), group) if observation is not None)
        candidates, excluded = confirmed_offers(observations, where, at, cutoff, demo, saved_product["package"] is not None)
        results[product_id] = saved_product, candidates, excluded
    return results


def comparison(database, code, where, at, max_age_hours, demo=False):
    scope = "demo" if demo else "real"
    product_id = key(code, "код товара")
    offers = offer_candidates(database, (product_id,), where, at, max_age_hours, demo)
    if product_id not in offers:
        raise ValueError(f"товар {product_id!r} отсутствует в выбранном каталоге")
    saved_product, candidates, excluded = offers[product_id]
    cheapest_by_retailer = {}
    for item in candidates:
        cheapest_by_retailer.setdefault(item["retailer_key"], item)
    comparable = list(cheapest_by_retailer.values())
    winners = []
    if len(comparable) >= 2:
        lowest = comparable[0]["price_kopecks"]
        winners = [item["retailer"] for item in comparable if item["price_kopecks"] == lowest]
    return {
        "kind": scope,
        "product": saved_product,
        "context": where,
        "as_of": at,
        "max_age_hours": max_age_hours,
        "comparable": comparable,
        "excluded": excluded,
        "status": "compared" if winners else "insufficient_comparable_retailers",
        "lowest_price_retailers": winners,
    }
