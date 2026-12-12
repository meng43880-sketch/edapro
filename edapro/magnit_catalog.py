"""Чтение открытых HTML-страниц каталога «Магнит»."""

import json
import re
from collections import defaultdict
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import model


HOSTS = {"magnit.ru", "www.magnit.ru"}
PRODUCT_PATH = re.compile(r"/product/([0-9]+)-[a-zA-Z0-9_-]+/?")
CATALOG_PATH = re.compile(r"/catalog(?:/[0-9]+-[a-zA-Z0-9_-]+)?/?")
SIZE = re.compile(
    r"(?<![\w.,])(?:(?P<count>[0-9]+)\s*(?:пак(?:ет(?:а|ов)?)?\.?\s*)?[×xх*]\s*)?"
    r"(?P<amount>[0-9]+(?:[.,][0-9]+)?)\s*(?P<unit>мл|кг|гр|шт|г|л)\b",
    re.IGNORECASE,
)
AVAILABILITY = {
    "instock": "in_stock",
    "outofstock": "out_of_stock",
    "soldout": "out_of_stock",
    "в наличии": "in_stock",
    "нет в наличии": "out_of_stock",
}
FIELDS = {
    "v-product-details-name": "heading",
    "v-product-detail-price-current": "current",
    "v-product-detail-price-old": "old",
    "v-product-detail-unit-weight": "unit_rate",
    "v-product-detail-discount": "discount",
    "v-product-detail-add-to-basket-button": "availability",
    "v-product-details-parameters-list-item-name": "attribute_name",
    "v-product-details-parameters-list-item-value": "attribute_value",
}
VOID_TAGS = set("area base br col embed hr img input link meta param source track wbr".split())


def compact(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


class MagnitHTML(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.fields = defaultdict(list)
        self.parameters = {}
        self.parameter = None
        self.anchors = []
        self.image = ""
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        test_id = attrs.get("data-test-id")
        field = FIELDS.get(test_id)
        if tag == "a" and attrs.get("href"):
            self.anchors.append(attrs["href"])
        if tag == "meta" and attrs.get("property") == "og:image":
            self.image = attrs.get("content") or ""
        if tag == "script" and attrs.get("type") == "application/ld+json":
            field = "schema"
        if tag == "span" and self.tags and self.tags[-1][1] == "v-product-details-name":
            field = "heading_unit"
        if test_id == "v-label-content" and any(
            parent_id == "v-product-details-badges" for _, parent_id, _, _ in self.tags
        ):
            field = "badge"
        if tag not in VOID_TAGS:
            self.tags.append((tag, test_id, field, [] if field else None))

    def handle_endtag(self, tag):
        for index in range(len(self.tags) - 1, -1, -1):
            if self.tags[index][0] != tag:
                continue
            for _, _, field, chunks in reversed(self.tags[index:]):
                if field:
                    value = "".join(chunks)
                    if field == "attribute_name":
                        self.parameter = compact(value).casefold()
                    elif field == "attribute_value":
                        if self.parameter:
                            self.parameters.setdefault(self.parameter, compact(value))
                        self.parameter = None
                    else:
                        self.fields[field].append(value)
            del self.tags[index:]
            break

    def handle_data(self, data):
        for _, _, field, chunks in self.tags:
            if field:
                chunks.append(data)

    def first(self, field):
        return compact(self.fields[field][0]) if self.fields[field] else ""

    def product(self, sku):
        for raw in self.fields["schema"]:
            try:
                item = json.loads(raw, parse_float=Decimal)
            except (ValueError, RecursionError):
                continue
            if isinstance(item, dict) and item.get("@type") == "Product" and str(item.get("sku")) == sku:
                return item
        return {}


def product_url(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    match = PRODUCT_PATH.fullmatch(parts.path)
    host = parts.netloc.lower()
    if parts.scheme == "https" and host in HOSTS and match and not parts.query:
        return match[1], urlunsplit((parts.scheme, host, parts.path.rstrip("/"), "", ""))
    return None


def discover_cards(html: str, url: str) -> list[str]:
    """Вернуть ссылки на товары с переданной страницы без перехода по страницам каталога."""
    source = urlsplit(url)
    if (source.scheme != "https" or source.netloc.lower() not in HOSTS
            or source.query or not CATALOG_PATH.fullmatch(source.path)):
        return []
    cards = {}
    for href in MagnitHTML(html).anchors:
        try:
            card = product_url(urljoin(url, href))
        except ValueError:
            continue
        if card:
            sku, canonical = card
            cards.setdefault(sku, canonical)
    return list(cards.values())


def money(value):
    try:
        return model.kopecks(value)
    except ValueError:
        return None


def displayed_money(text):
    return money("".join(text[:-1].split())) if text.endswith("₽") else None


def package(name):
    sizes = list(SIZE.finditer(name))
    size = next((size for size in sizes if size["count"]), sizes[-1] if sizes else None)
    if size is None:
        return None
    prefix = f"{size['count']}×" if size["count"] else ""
    try:
        return model.package(f"{prefix}{size['amount']} {size['unit']}")
    except ValueError:
        return None


def barcode(item, parameters):
    candidates = [item.get(field) for field in ("gtin", "gtin8", "gtin12", "gtin13", "gtin14")]
    candidates.extend(parameters.get(field) for field in ("штрихкод", "штрих-код", "штриховой код"))
    for value in candidates:
        if re.fullmatch(r"[0-9]{8}|[0-9]{12,14}", str(value)):
            return str(value)
    return None


def parse_card(html: str, url: str) -> dict:
    """Прочитать артикул и опубликованные свойства каталожного предложения."""
    card = product_url(url)
    if card is None:
        raise ValueError("ожидается публичная ссылка на товар «Магнита»")
    sku, canonical_url = card
    page = MagnitHTML(html)
    item = page.product(sku)
    name = compact(item.get("name")) or page.first("heading")
    if not name or (not item and page.parameters.get("артикул") != sku):
        raise ValueError("в HTML не найдена карточка товара с запрошенным артикулом")

    offer = item.get("offers")
    offer = offer if isinstance(offer, dict) else {}
    price = displayed_money(page.first("current"))
    if price is None and offer.get("priceCurrency") == "RUB":
        price = money(offer.get("price"))
    result = {
        "retailer": "Магнит",
        "sku": sku,
        "name": name,
        "url": canonical_url,
        "package": package(name),
        "catalog_price_kopecks": price,
    }
    old = displayed_money(page.first("old"))
    if old is not None and price is not None and old > price:
        result["old_price_kopecks"] = old

    badges = [compact(text) for text in page.fields["badge"]]
    promotion = [text for text in badges if text.casefold() == "финальная цена"
                 or re.match(r"^[+−-]?\d+(?:[,.]\d+)?\s*(?:%|бонус)", text, re.IGNORECASE)]
    if discount := page.first("discount"):
        promotion.append(discount)
    if promotion:
        result["promotion_text"] = " · ".join(dict.fromkeys(promotion))

    quantity = SIZE.fullmatch(page.first("heading_unit"))
    if page.first("unit_rate") and quantity and not quantity["count"]:
        result["catalog_unit"] = f"{quantity['amount'].replace('.', ',')} {quantity['unit']}"
    explicit = {compact(text).casefold() for text in page.fields["availability"]}
    schema_status = compact(offer.get("availability")).rstrip("/").rsplit("/", 1)[-1].casefold()
    status = next((status for status in ("нет в наличии", "в наличии") if status in explicit), schema_status)
    if availability := AVAILABILITY.get(status):
        result["catalog_availability"] = availability

    brand = item.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    if brand := compact(brand) or page.parameters.get("бренд"):
        result["brand"] = brand
    images = item.get("image")
    if isinstance(images, list):
        images = images[0] if images else None
    if isinstance(images, dict):
        images = images.get("url")
    if image := compact(images) or page.image:
        result["image_url"] = image
    if gtin := barcode(item, page.parameters):
        result["barcode"] = gtin
    return result
