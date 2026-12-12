"""Командная строка ЕдаПро."""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from . import basket, catalog, retail, vkusvill
from .model import CHANNELS, context, timestamp


def comparison_arguments(command):
    command.add_argument("--city", required=True)
    locations = command.add_mutually_exclusive_group(required=True)
    locations.add_argument("--address")
    locations.add_argument("--zone")
    command.add_argument("--channel", choices=CHANNELS, required=True)
    command.add_argument("--as-of", help="время ISO 8601 с поясом, по умолчанию текущее")
    command.add_argument("--max-age-hours", type=int, default=24)
    command.add_argument("--demo", action="store_true", help="использовать синтетические наблюдения")


def replacement_argument(value):
    dinner, separator, recipe = value.partition("=")
    if not separator or not dinner.strip() or not recipe.strip() or "=" in recipe:
        raise argparse.ArgumentTypeError("укажите замену в формате УЖИН=РЕЦЕПТ")
    return dinner, recipe


def parser():
    cli = argparse.ArgumentParser(description="ЕдаПро — локальный каталог и сравнение наблюдений")
    cli.add_argument("--db", type=Path, default=Path("edapro.sqlite3"), help="путь к файлу каталога")
    commands = cli.add_subparsers(dest="command", required=True)
    importing = commands.add_parser("import", help="импортировать пакет наблюдений JSON")
    importing.add_argument("file", type=Path)
    searching = commands.add_parser("search", help="найти товары в локальном каталоге")
    searching.add_argument("query")
    history = commands.add_parser("offers", help="показать историю предложений товара")
    history.add_argument("product")
    comparing = commands.add_parser("compare", help="сравнить подтверждённые предложения для одного места")
    comparing.add_argument("product")
    comparison_arguments(comparing)
    calculating = commands.add_parser("basket", help="посчитать продуктовую корзину меню в двух сетях")
    calculating.add_argument("plan", type=Path, help="файл JSON с ужинами, рецептами и запасами")
    calculating.add_argument("--retailer", action="append", required=True, help="торговая сеть, укажите дважды")
    calculating.add_argument("--replace", type=replacement_argument, metavar="УЖИН=РЕЦЕПТ", help="пересчитать меню с одной заменой")
    comparison_arguments(calculating)
    for command in (searching, history):
        scopes = command.add_mutually_exclusive_group()
        scopes.add_argument("--demo", dest="scope", action="store_const", const="demo", help="использовать демоданные")
        scopes.add_argument("--public", dest="scope", action="store_const", const="public_catalog", help="использовать публичный каталог")
        command.set_defaults(scope="real")
    live = commands.add_parser("vkusvill-search", help="найти товары в публичном каталоге ВкусВилла")
    live.add_argument("query")
    live.add_argument("--save", action="store_true", help="сохранить в локальный публичный каталог")
    fetching = commands.add_parser("catalog-fetch", help="обновить локальный публичный каталог")
    collection = fetching.add_mutually_exclusive_group(required=True)
    collection.add_argument("url", nargs="?", help="HTTPS-адрес товара или рубрики")
    collection.add_argument("--manifest", type=Path, help="список источников JSON")
    fetching.add_argument("--limit", type=int, default=3, metavar="1–5",
                          help="максимум карточек на рубрику или запрос ВкусВилла, по умолчанию 3")
    return cli


def run(args):
    if args.command == "vkusvill-search":
        result = {"kind": "public_catalog", "items": vkusvill.public_search(args.query)}
        if args.save:
            with closing(catalog.connect(args.db)) as database:
                result["saved"] = catalog.save_public(database, result["items"])
        return result
    with closing(catalog.connect(args.db)) as database:
        if args.command == "import":
            return catalog.import_file(database, args.file)
        if args.command == "catalog-fetch":
            entries = retail.manifest(args.manifest) if args.manifest else [{"url": args.url}]
            return retail.fetch(database, entries, args.limit)
        if args.command == "search":
            return {"kind": args.scope, "products": catalog.search(database, args.query, args.scope)}
        if args.command == "offers":
            return {"kind": args.scope, "offers": catalog.offer_history(database, args.product, args.scope)}
        location_kind, location = next((kind, value) for kind, value in (
            ("address", args.address), ("zone", args.zone),
        ) if value is not None)
        where = context(args.city, location_kind, location, args.channel)
        at = timestamp(args.as_of if args.as_of is not None else datetime.now(UTC).isoformat())
        if args.command == "basket":
            return basket.calculate(database, basket.read_plan(args.plan), args.retailer, where, at,
                                    args.max_age_hours, args.demo, args.replace)
        return catalog.comparison(database, args.product, where, at, args.max_age_hours, args.demo)


def main():
    args = parser().parse_args()
    try:
        result = run(args)
    except (ValueError, OverflowError, OSError, sqlite3.Error) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.command == "catalog-fetch" and not any(
        source["status"] in {"ok", "partial"} for source in result["sources"]
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
