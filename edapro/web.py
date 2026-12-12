"""Локальный экран демонстрации меню и покупки целых упаковок."""

import argparse
import json
import re
from contextlib import closing, contextmanager
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.parse import urlsplit

from . import real_menu, basket, catalog, foodie, model, personal, recipes, showcase


HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DATA = Path(__file__).resolve().parents[1] / "data"
STATIC = Path(__file__).with_name("static")
RETAILERS = ("Пятёрочка", "Магнит")
WHERE = model.context("Москва", "zone", "demo-centre", "delivery")
AT = model.timestamp("2026-12-01T13:00:00+03:00")
CONTENT_TYPES = {
    "html": "text/html; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "js": "application/javascript; charset=utf-8",
    "webp": "image/webp",
}


def pantry_with_overrides(plan, overrides):
    ingredients = {item["id"]: item for item in plan["ingredients"]}
    stock = model.fields(overrides, (), "запасы", ingredients)
    pantry = {item["ingredient"]: item for item in plan.get("pantry", [])}
    pantry.update({
        code: {"ingredient": code, "amount": amount, "unit": ingredients[code]["unit"]}
        for code, amount in stock.items()
    })
    return list(pantry.values())


def recommend(database_path, plan, choices):
    model.fields(choices, personal.PROFILE_FIELDS, "параметры подбора", ("pantry",))
    profile = personal.read_profile({field: choices[field] for field in personal.PROFILE_FIELDS},
                                    tuple(item["id"] for item in plan["ingredients"]))
    menu = {**plan, "pantry": pantry_with_overrides(plan, choices.get("pantry", {}))}
    with closing(catalog.connect(database_path)) as database:
        return personal.recommend(database, menu, profile, WHERE, AT)


def _menu_options(plan, choices):
    model.fields(choices, (), "настройки меню", ("portions", "pantry", "replacement", "profile", "recipes"))
    dinners = {item["id"]: item for item in plan["dinners"]}
    portions = model.fields(choices.get("portions", {}), (), "порции", dinners)
    replacement = choices.get("replacement")
    if replacement is not None:
        model.fields(replacement, ("dinner_id", "recipe_id"), "замена блюда")
        replacement = tuple(model.key(replacement[field], "код для замены")
                            for field in ("dinner_id", "recipe_id"))

    retailers = ("Магнит", "ВкусВилл") if "sources" in plan else RETAILERS
    profile = None
    eligible = {}
    if "profile" in choices:
        profile = personal.read_profile(choices["profile"], tuple(item["id"] for item in plan["ingredients"]))
        eligible = personal.eligible_recipes(plan["recipes"], profile)
        selected = personal.read_selection(choices.get("recipes"), dinners, eligible)
        unused = eligible.keys() - set(selected.values())
        dinners = {
            code: {"id": code, "recipe": selected[code], "portions": profile.servings,
                   "alternatives": [replacement[1]]
                   if replacement and replacement[0] == code and replacement[1] in unused else []}
            for code in dinners if code in selected
        }
        retailers = profile.retailers
    elif "recipes" in choices:
        raise ValueError("для выбранных блюд укажите параметры подбора")

    elif "sources" in plan:
        dinners = {}

    menu = {
        **plan,
        "dinners": [
            {**dinner, "portions": portions.get(code, dinner["portions"])}
            for code, dinner in dinners.items()
        ],
        "pantry": pantry_with_overrides(plan, choices.get("pantry", {})),
    }
    return menu, retailers, replacement, profile, eligible


def _validate_foodie_menu(plan, choices):
    menu, _, replacement, _, _ = _menu_options(plan, choices)
    _, _, dinners, _ = basket.normalized_plan(menu)
    if replacement:
        dinner_id, recipe_id = replacement
        if dinner_id not in dinners or recipe_id not in dinners[dinner_id]["alternatives"]:
            raise ValueError("замена отсутствует среди разрешённых")


def calculate(database_path, plan, choices):
    menu, retailers, replacement, profile, eligible = _menu_options(plan, choices)
    with closing(catalog.connect(database_path)) as database:
        result = basket.calculate(database, menu, retailers, WHERE, AT, demo="sources" not in plan, replacement=replacement,
                                  market=real_menu.Market() if "sources" in plan else None,
                                  include_recipe_details=True, allow_single_retailer=profile is not None)
    if "sources" in plan:
        result.update(kind="public_catalog", context={"scope": "public_catalog"}, as_of=None)
    if profile is not None:
        active = result["replacement"]["basket"] if result["replacement"] else result["basket"]
        result["personalization"] = {
            **personal.budget_summary(*personal.lowest_complete(active), profile.budget),
            "eligible_recipe_ids": list(eligible),
        }
    return result


class MenuServer(ThreadingHTTPServer):
    # Several browser tabs can request the styles and icon sets simultaneously.
    request_queue_size = 128

    def __init__(self, port, database_path, plan, *, provider: foodie.Provider | None = None):
        self.database_path = database_path
        self.plan = plan
        self.library_lock = Lock()
        self.library = {}
        self.library_version = None
        self.library = recipes.load() or recipes.load(DATA.parent / "pages" / "recipes.json")
        self.foodie = foodie.Chat(provider, plan, partial(recommend, database_path),
                                  partial(calculate, database_path, plan), partial(_validate_foodie_menu, plan),
                                  library=self.library)
        super().__init__((HOST, port), MenuHandler)

    def refresh_library(self):
        with self.library_lock:
            version = recipes.DEST.stat().st_mtime_ns if recipes.DEST.exists() else None
            if version != self.library_version:
                self.library = recipes.load() or recipes.load(DATA.parent / "pages" / "recipes.json")
                self.foodie.library = self.library
                self.library_version = version


class MenuHandler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        if isinstance(code, int) and code >= 400:
            super().log_request(code, size)

    def send_body(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' https://s1.eda.ru https://*.rl0.ru; connect-src 'self' https://text.pollinations.ai; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, value, status=HTTPStatus.OK):
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_body(status, body, "application/json; charset=utf-8")

    def send_menu(self, choices, include_plan=False):
        try:
            result = calculate(self.server.database_path, self.server.plan, choices)
        except ValueError as error:
            self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
            return
        payload = {"result": result}
        if include_plan:
            payload["plan"] = self.server.plan
        self.send_json(payload)

    def send_foodie_error(self, error):
        self.send_json({"error": str(error), "code": error.code}, error.status)

    def send_foodie_chat(self, cloud=False):
        self.server.refresh_library()
        if not cloud and not self.server.foodie.available:
            self.send_foodie_error(foodie.provider_unavailable())
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json({"error": "Ожидается JSON-запрос Фуди.", "code": "unsupported_media_type"},
                           HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= foodie.MAX_BODY_BYTES:
                raise ValueError
            body = self.rfile.read(length).decode("utf-8")
            payload = json.loads(body, object_pairs_hook=basket.unique_object)
        except (ValueError, RecursionError):
            self.send_json({"error": "Не удалось прочитать запрос Фуди.", "code": "invalid_request"},
                           HTTPStatus.BAD_REQUEST)
            return
        try:
            if cloud:
                from .cloud import resolve
                result = resolve(payload, self.server.database_path, self.server.plan, self.server.library)
            else:
                result = self.server.foodie.respond(payload)
        except ValueError:
            self.send_json({"error": "Некорректный запрос"}, HTTPStatus.BAD_REQUEST)
            return
        except foodie.ChatError as error:
            self.send_foodie_error(error)
            return
        self.send_json(result)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/products":
            self.send_json({"kind": "public_catalog", "items": showcase.products()})
            return
        if path.startswith("/api/recipes"):
            self.server.refresh_library()
        if path == "/api/recipes":
            self.send_json([{k: v for k, v in r.items() if k != "steps"} for r in self.server.library.values()])
            return
        if path.startswith("/api/recipes/"):
            recipe = self.server.library.get(path.removeprefix("/api/recipes/"))
            if recipe:
                self.send_json(recipe)
            else:
                self.send_json({"error": "Рецепт не найден."}, HTTPStatus.NOT_FOUND)
            return
        if path == "/api/foodie/status":
            self.send_json({"available": self.server.foodie.available})
            return
        if path == "/api/menu":
            self.send_menu({}, include_plan=True)
            return
        file_name = "index.html" if path == "/" else path.removeprefix("/static/")
        match = re.fullmatch(r"[a-z][a-z0-9-]*\.(html|css|js|webp)", file_name)
        if match and (file := STATIC / file_name).is_file():
            self.send_body(HTTPStatus.OK, file.read_bytes(), CONTENT_TYPES[match[1]])
            return
        self.send_json({"error": "Страница не найдена."}, HTTPStatus.NOT_FOUND)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path in ("/api/foodie/chat", "/api/foodie/resolve"):
            self.send_foodie_chat(path.endswith("/resolve"))
            return
        if path not in ("/api/menu", "/api/recommendations", "/api/showcase"):
            self.send_json({"error": "Страница не найдена."}, HTTPStatus.NOT_FOUND)
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json({"error": "Ожидаются настройки меню."}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 16_384:
                raise ValueError
            choices = json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):
            self.send_json({"error": "Не удалось прочитать настройки меню."}, HTTPStatus.BAD_REQUEST)
            return
        if path == "/api/menu":
            self.send_menu(choices)
            return
        try:
            if path == "/api/showcase":
                stores = choices.pop("stores", choices.get("profile", {}).get("stores", ()))
                if stores:
                    stores = [model.checked(code, tuple(showcase.STORES), "магазин")
                              for code in basket.array(stores, "магазины", 1, len(showcase.STORES))]
                menu = calculate(self.server.database_path, self.server.plan, choices)
                self.send_json(showcase.for_menu(menu, stores))
                return
            result = recommend(self.server.database_path, self.server.plan, choices)
        except ValueError as error:
            self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
            return
        self.send_json(result)


@contextmanager
def app_server(port=DEFAULT_PORT, *, provider: foodie.Provider | None = None):
    library = recipes.load(DATA.parent / "pages" / "recipes.json")
    with TemporaryDirectory(prefix="edapro-web-") as directory:
        with MenuServer(port, Path(directory) / "menu.sqlite3", real_menu.create(library), provider=provider) as server:
            yield server


@contextmanager
def demo_server(port=DEFAULT_PORT, *, provider: foodie.Provider | None = None):
    """Isolated legacy fixture for CLI regression tests."""
    with TemporaryDirectory(prefix="edapro-web-") as directory:
        database_path = Path(directory) / "menu.sqlite3"
        with closing(catalog.connect(database_path)) as database:
            catalog.import_file(database, DATA / "basket-demo.json")
        plan = basket.read_plan(DATA / "basket-plan.json")
        with MenuServer(port, database_path, plan, provider=provider) as server:
            yield server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Локальный экран «Меню и покупки»")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="порт локального сервера, 0 — свободный порт")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("укажите порт от 0 до 65535")
    try:
        with app_server(args.port) as server:
            print(f"ЕдаПро открыт по адресу http://{HOST}:{server.server_port}", flush=True)
            print("Цены из открытых витрин без привязки к адресу. Для остановки нажмите Ctrl+C.", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except OSError as error:
        parser.exit(1, f"Не удалось запустить ЕдаПро. {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
