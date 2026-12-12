"""Публичный поиск ВкусВилла через MCP Streamable HTTP."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from html import unescape
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .model import kopecks, label, package, timestamp


ENDPOINT = "https://mcp.vkusvill.ru/mcp"
TOOL = "vkusvill_products_search"
PROTOCOLS = ("2025-06-18", "2025-03-26", "2025-11-25")
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def urlopen(request, *, timeout):
    return build_opener(NoRedirect()).open(request, timeout=timeout)


def decode_json(data):
    return json.loads(data, parse_float=Decimal)


def response_message(response, request_id):
    content_type = response.headers.get_content_type()
    if content_type == "application/json":
        data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            raise ValueError("ответ ВкусВилла превышает допустимый размер")
        message = decode_json(data)
        if isinstance(message, dict) and message.get("id") == request_id:
            return message
    elif content_type == "text/event-stream":
        remaining = MAX_RESPONSE_BYTES
        parts = []
        while remaining > 0:
            line = response.readline(remaining + 1)
            if not line:
                break
            remaining -= len(line)
            if remaining < 0:
                break
            field = line.rstrip(b"\r\n")
            if field.startswith(b"data:"):
                parts.append(field[5:].removeprefix(b" "))
            if not field and parts:
                message = decode_json(b"\n".join(parts))
                if isinstance(message, dict) and message.get("id") == request_id:
                    return message
                parts.clear()
    raise ValueError("сервер ВкусВилла не вернул ожидаемый ответ MCP")


class Client:
    def __init__(self):
        self.headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        self.request_id = 0

    def post(self, method, params=None, notification=False):
        payload = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if not notification:
            self.request_id += 1
            payload["id"] = self.request_id
        request = Request(ENDPOINT, data=json.dumps(payload).encode("utf-8"), headers=self.headers, method="POST")
        with urlopen(request, timeout=10) as response:
            if notification:
                return None
            message = response_message(response, self.request_id)
            if method == "initialize" and (session := response.headers.get("Mcp-Session-Id")):
                self.headers["Mcp-Session-Id"] = session
        if message.get("jsonrpc") != "2.0" or ("result" in message) == ("error" in message):
            raise ValueError("некорректный ответ JSON-RPC от ВкусВилла")
        if "error" in message:
            error = message["error"]
            details = error.get("message", "неизвестная ошибка") if isinstance(error, dict) else error
            raise ValueError(f"ошибка MCP ВкусВилла: {details}")
        if not isinstance(message["result"], dict):
            raise ValueError("ВкусВилл вернул неизвестный формат результата MCP")
        return message["result"]

    def search(self, query, limit=None):
        initialized = self.post("initialize", {
            "protocolVersion": PROTOCOLS[0],
            "capabilities": {},
            "clientInfo": {"name": "edapro", "version": "0.1.0"},
        })
        version = initialized.get("protocolVersion")
        if version not in PROTOCOLS:
            raise ValueError(f"неподдерживаемая версия MCP ВкусВилла: {version}")
        self.headers["MCP-Protocol-Version"] = version
        self.post("notifications/initialized", notification=True)
        arguments = {
            "q": query,
            "vvonly": 0,
            "mode": "custom",
            "fields": ["id", "name", "price", "unit", "weight", "url"],
        }
        if limit is not None:
            arguments["limit"] = limit
        return self.post("tools/call", {"name": TOOL, "arguments": arguments})


def payload_items(payload):
    if not isinstance(payload, dict):
        return None
    if payload.get("ok") is False:
        raise ValueError("ВкусВилл вернул ошибку публичного поиска")
    data = payload.get("data")
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    if isinstance(payload.get("products"), list):
        return payload["products"]
    return None


def product_payload(result):
    if result.get("isError"):
        raise ValueError("ВкусВилл вернул ошибку публичного поиска")
    items = payload_items(result.get("structuredContent"))
    if items is not None:
        return items
    content = result.get("content", [])
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict) or block.get("type") != "text" or not isinstance(block.get("text"), str):
            continue
        try:
            payload = decode_json(block["text"])
        except ValueError:
            continue
        items = payload_items(payload)
        if items is not None:
            return items
    raise ValueError("ВкусВилл вернул неизвестный формат списка товаров")


def catalog_weight(value):
    if isinstance(value, dict):
        amount = value.get("value")
        unit = value.get("unit")
        if isinstance(amount, Decimal) and amount.is_finite() and amount.adjusted() < 12:
            if amount.as_tuple().exponent < -9:
                rounded = amount.quantize(Decimal("0.000000001"))
                # MCP может вернуть десятичное представление числа с плавающей точкой.
                if abs(rounded - amount) <= Decimal("0.000000000001"):
                    amount = rounded.normalize()
        value = f"{amount:f} {unit}" if isinstance(amount, Decimal) else f"{amount} {unit}"
    if not isinstance(value, str):
        return None
    try:
        return package(value)
    except ValueError:
        return None


def catalog_item(value, observed_at):
    if not isinstance(value, dict):
        raise ValueError("ВкусВилл вернул неизвестный формат товара")
    raw_id = value.get("id") if value.get("id") is not None else value.get("xml_id")
    if type(raw_id) is int:
        raw_id = str(raw_id)
    raw_price = value.get("price")
    raw_price = raw_price if isinstance(raw_price, dict) else {}
    current, old = raw_price.get("current"), raw_price.get("old")
    if (current is not None or old is not None) and raw_price.get("currency", "RUB") != "RUB":
        raise ValueError("ВкусВилл вернул цену в неизвестной валюте")
    name = value.get("name")
    if isinstance(name, str):
        name = unescape(name)
    item = {
        "sku": label(raw_id, "артикул ВкусВилла"),
        "name": label(name, "название товара ВкусВилла"),
        "url": value.get("url"),
        "package": None,
        "catalog_weight": catalog_weight(value.get("weight")),
        "catalog_unit": value.get("unit"),
        "catalog_price_kopecks": None if current is None else kopecks(current),
        "price_status": "unknown" if current is None else "catalog",
        "availability": "unknown",
        "context": {"city": None, "location_kind": None, "location": None, "channel": None},
        "source": ENDPOINT,
        "source_kind": "public_catalog",
        "retailer": "ВкусВилл",
        "observed_at": observed_at,
    }
    if old is not None:
        item["old_price_kopecks"] = kopecks(old)
    if isinstance(details := raw_price.get("discount_info"), str) and (details := unescape(details).strip()):
        item["promotion_text"] = label(details, "условия акции")
    return item


def public_search(query, *, limit=None):
    query = label(query, "запрос")
    if len(query) > 255:
        raise ValueError("запрос ВкусВилла должен содержать до 255 символов")
    result = Client().search(query, limit)
    now = timestamp(datetime.now(UTC).isoformat())
    return [catalog_item(value, now) for value in product_payload(result)]
