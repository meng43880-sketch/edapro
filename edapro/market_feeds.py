"""Public, dated price comparisons and store-specific product listings."""

import re
from datetime import UTC, datetime
from html import unescape

from . import model
from .magnit_catalog import package


NAMES = {"lenta": "Лента", "metro": "Метро", "globus": "Глобус", "ashan": "Ашан",
         "chizhik": "Чижик", "pyaterochka": "Пятёрочка", "perekrestok": "Перекрёсток",
         "svetofor": "Светофор", "okey": "О’КЕЙ"}


def clean(text):
    return " ".join(unescape(re.sub("<[^>]+>", " ", text)).split())


def item(address, store, code, name, price, **fields):
    return {"sku": code, "name": name, "package": package(name), "retailer": NAMES[store],
            "url": address.url, "source": address.url, "source_kind": "public_catalog",
            "publisher": address.source.retailer, "catalog_price_kopecks": model.kopecks(price),
            "price_status": "catalog", "availability": "unknown",
            "context": model.context("Москва", None, None, None),
            "observed_at": model.timestamp(datetime.now(UTC).isoformat()), **fields}


def comparison(address, html):
    date = re.search(r"Цены на (\d\d\.\d\d\.\d{4})", html)
    if not date or "в Москве" not in html:
        raise ValueError("нет города или даты сравнения")
    day = datetime.strptime(date[1], "%d.%m.%Y").date().isoformat()
    stores = address.url.rsplit("/", 1)[1].split("-")
    groups = {}
    for row in re.findall(r'<div class="bk-r">(.*?)</div>', html, re.S):
        product = re.search(r'<span class="bk-n">(.*?)<a href="/items/produkty/[^"]*/([a-z0-9-]+)">(.*?)</a>', row, re.S)
        if not product:
            continue
        name = clean(product[1] + " " + product[3])
        for label, amount in re.findall(r'<span class="bk-p[^"]*" data-l="([^"]+)">([^<]+)</span>', row):
            store = next((s for s in stores if NAMES[s] == clean(label)), None)
            price = clean(amount).replace(" ", "")
            if store and re.fullmatch(r"\d+(?:[,.]\d{1,2})?₽", price):
                groups.setdefault(store, []).append(item(address, store, "sc-" + product[2], name,
                    price[:-1], price_date=day, region="Москва"))
    return groups


def svetofor(address, html):
    if "Домодедовская" not in html or "Москва" not in html:
        raise ValueError("не подтверждён магазин Светофор")
    rows = []
    for block in re.split(r'<div [^>]*\bitid="', html)[1:]:
        code = re.match(r'(\d+)"', block)
        price = re.search(r'<span>(\d+[,.]\d\d)\s*руб\./(шт|кг)\.?</span>', block)
        name = re.search(r'<a href="/[^"]+\.htm">([^<]+)</a>', block)
        if code and price and name:
            rows.append(item(address, "svetofor", code[1], clean(name[1]), price[1],
                             catalog_unit=price[2], region="Москва, Домодедовская, 7к1"))
    return {"svetofor": rows} if rows else {}


MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()


def okey(address, html):
    dates = re.search(r"с (\d+) (?:([а-я]+) )?по (\d+) ([а-я]+) (20\d\d)", html)
    if not dates or "Окей Гипермаркет" not in html or "Москва" not in html:
        raise ValueError("нет срока действия каталога О’КЕЙ")
    end = datetime(int(dates[5]), MONTHS.index(dates[4])+1, int(dates[3])).date()
    month = MONTHS.index(dates[2] or dates[4])+1
    start = datetime(end.year - int(month > end.month), month, int(dates[1])).date()
    rows = []
    for block in re.findall(r'<article\b(.*?)</article>', html, re.S):
        sku = re.search(r'id="id_product_(\d+)"', block)
        price = re.search(r'product__price-new">\s*(\d+)<span[^>]*>(\d{2})</span>', block)
        name = re.search(r'class="product__name">(.*?)</div>', block, re.S)
        if sku and name and price:
            if "/moskva/" in address.url and not re.match(
                r"^(молоко|творог|кефир|сметана|масло |рис |греч|крупа|филе|курица|яйц|морковь|лук |сыр |томат|картофель|макарон|перец |огур|шампиньон)",
                clean(name[1]), re.I):
                continue
            rows.append(item(address, "okey", "ps-" + sku[1], clean(name[1]), price[1]+"."+price[2],
                             valid_from=start.isoformat(), valid_until=end.isoformat(), region="Москва"))
    return {"okey": rows} if rows else {}


def parse(address, html):
    return {"shopoclick": comparison, "svetofor": svetofor, "proshoper": okey}[address.source.provider](address, html)
