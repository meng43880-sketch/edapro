"""Нормализация формата наблюдений."""

import re
import unicodedata
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation


CHANNELS = ("delivery", "pickup", "store")
LOCATIONS = ("address", "zone", "point")


def label(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} — ожидается непустая строка")
    return " ".join(unicodedata.normalize("NFC", value).split())


def key(value, name):
    return label(value, name).casefold()


def retailer_key(value):
    return key(value, "сеть").replace("ё", "е")


def optional_label(value, name):
    return None if value is None else label(value, name)


def checked(value, values, name):
    if value not in values:
        raise ValueError(f"{name} — ожидается одно из: {', '.join(values)}")
    return value


def fields(value, required, name, optional=()):
    if not isinstance(value, dict):
        raise ValueError(f"{name} — ожидается объект")
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise ValueError(f"{name} — отсутствуют {sorted(missing)}, лишние {sorted(extra)}")
    return value


def timestamp(value):
    value = label(value, "время")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", value):
        raise ValueError("укажите время ISO 8601 с часовым поясом")
    return datetime.fromisoformat(value).astimezone(UTC).isoformat(timespec="microseconds")


def decimal(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, Decimal, str)):
        raise ValueError(f"{name} — ожидается число")
    if not re.fullmatch(r"\d{1,12}(?:[.,]\d{1,9})?", str(value)):
        raise ValueError(f"{name} — ожидается неотрицательное десятичное число")
    try:
        return Decimal(str(value).replace(",", "."))
    except InvalidOperation as error:
        raise ValueError(f"{name} — неверное число") from error


def scaled_integer(value, factor, name):
    scaled = decimal(value, name) * factor
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{name} — точность превышает минимальную единицу")
    return int(scaled)


def kopecks(value):
    return scaled_integer(value, 100, "цена в рублях")


UNITS = {
    "г": ("g", 1), "g": ("g", 1), "гр": ("g", 1),
    "кг": ("g", 1000), "kg": ("g", 1000),
    "мл": ("ml", 1), "ml": ("ml", 1), "л": ("ml", 1000), "l": ("ml", 1000),
    "шт": ("pc", 1), "pc": ("pc", 1),
}


def package(value):
    if value is None:
        return None
    size = key(value, "фасовка")
    match = re.fullmatch(r"(?:(\d{1,6})\s*[×xх*]\s*)?(\d+(?:[,.]\d+)?)\s*([а-яa-z]+)\.?", size)
    if match is None or match[3] not in UNITS:
        raise ValueError(f"неизвестный формат фасовки {value!r}")
    count = int(match[1] or "1")
    unit, factor = UNITS[match[3]]
    amount = scaled_integer(match[2], factor, "фасовка")
    if count == 0 or amount == 0:
        raise ValueError("фасовка должна быть больше нуля")
    return {"count": count, "amount_each": amount, "unit": unit}


def product(value):
    fields(value, ("id", "name", "package"), "товар", ("brand",))
    return {
        "id": key(value["id"], "код товара"),
        "name": label(value["name"], "название товара"),
        "brand": optional_label(value.get("brand"), "бренд"),
        "package": package(value["package"]),
    }


def context(city, location_kind, location, channel):
    if (location_kind is None) != (location is None):
        raise ValueError("тип и идентификатор места должны быть указаны вместе")
    return {
        "city": None if city is None else key(city, "город"),
        "location_kind": None if location_kind is None else checked(location_kind, LOCATIONS, "тип места"),
        "location": None if location is None else key(location, "идентификатор места"),
        "channel": None if channel is None else checked(channel, CHANNELS, "канал"),
    }


def offer_context(value):
    fields(value, (), "контекст", ("city", "location_kind", "location", "channel"))
    return context(value.get("city"), value.get("location_kind"), value.get("location"), value.get("channel"))


def promotion(value):
    if value is None:
        return None
    fields(value, ("conditions", "price_rub"), "акция", ("valid_from", "valid_until"))
    start = None if value.get("valid_from") is None else timestamp(value["valid_from"])
    end = None if value.get("valid_until") is None else timestamp(value["valid_until"])
    if start and end and end <= start:
        raise ValueError("окончание акции должно быть позже начала")
    return {
        "conditions": label(value["conditions"], "условия акции"),
        "price_kopecks": None if value["price_rub"] is None else kopecks(value["price_rub"]),
        "valid_from": start,
        "valid_until": end,
    }


def offer(value, source_kind):
    fields(value, ("product_id", "retailer", "sku", "context", "observed_at", "source",
                   "price_status", "price_rub", "availability"), "предложение", ("promotion",))
    price_status = checked(value["price_status"], ("confirmed", "catalog", "unknown"), "статус цены")
    price = None if value["price_rub"] is None else kopecks(value["price_rub"])
    if (price_status == "unknown") != (price is None):
        raise ValueError("статус цены не соответствует сумме")
    where = offer_context(value["context"])
    if price_status == "confirmed" and None in where.values():
        raise ValueError("подтверждённая цена требует города, места и канала")
    retailer = label(value["retailer"], "сеть")
    return {
        "product_id": key(value["product_id"], "код товара"),
        "retailer": retailer,
        "retailer_key": retailer_key(retailer),
        "sku": label(value["sku"], "артикул сети"),
        "context": where,
        "observed_at": timestamp(value["observed_at"]),
        "source": label(value["source"], "источник"),
        "source_kind": source_kind,
        "price_status": price_status,
        "price_kopecks": price,
        "availability": checked(value["availability"], ("in_stock", "out_of_stock", "unknown"), "наличие"),
        "promotion": promotion(value.get("promotion")),
    }
