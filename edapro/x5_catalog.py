"""Публичные карточки X5 с разметкой Schema.org, без авторизации и обхода ограничений."""

import json
import re
from html import unescape
from urllib.parse import urljoin

from . import model
from .magnit_catalog import package
from .retail import FetchError, route


def discover_cards(html, url):
    source = route(url).source
    cards = {}
    for href in re.findall(r"""<a\b[^>]*?\bhref=["']([^"']+)["']""", html, re.I):
        try:
            card = route(urljoin(url, unescape(href)))
        except (FetchError, ValueError):
            continue
        if card.source == source and card.kind == "card":
            cards.setdefault(card.sku, card.url)
    return list(cards.values())


def parse_card(html, url):
    card = route(url)
    if card.kind != "card":
        raise ValueError("ожидается ссылка на товар")
    for raw in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html, re.I | re.S):
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        for product in nodes if isinstance(nodes, list) else []:
            if not isinstance(product, dict) or product.get("@type") != "Product":
                continue
            if str(product.get("sku")) != card.sku:
                continue
            name = model.label(product.get("name"), "название")
            offer = product.get("offers")
            if isinstance(offer, list) and len(offer) == 1:
                offer = offer[0]
            price = None
            if isinstance(offer, dict) and offer.get("priceCurrency") == "RUB" and offer.get("price") is not None:
                price = model.kopecks(offer["price"])
            return {"url": card.url, "sku": card.sku, "retailer": card.source.retailer,
                    "name": name, "package": package(name), "catalog_price_kopecks": price}
    raise ValueError("карточка с нужным артикулом не найдена в JSON-LD")
