"""Граница подключения модели и инструменты Фуди для чтения данных ЕдаПро."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from http import HTTPStatus
from threading import Lock
from typing import Literal, Protocol

from . import basket, model, personal, showcase


MAX_BODY_BYTES = 65_536
MAX_HISTORY = 8
MAX_MESSAGE = 1_000
MAX_ANSWER = 2_000
MAX_TOOL_CALLS = 4


@dataclass(frozen=True, slots=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True, slots=True)
class Profile:
    stores: tuple[str, ...]
    budget: int | float
    servings: int
    exclude_ingredients: tuple[str, ...]
    max_minutes: int

    def menu_settings(self) -> dict:
        return {"stores": list(self.stores), "budget": self.budget, "servings": self.servings,
                "exclude_ingredients": list(self.exclude_ingredients), "max_minutes": self.max_minutes}


@dataclass(frozen=True, slots=True)
class CatalogItem:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class Context:
    message: str
    history: tuple[Message, ...]
    profile: Profile
    ingredients: tuple[CatalogItem, ...]
    recipes: tuple[CatalogItem, ...]
    max_dishes: int
    pantry: tuple[tuple[str, str, str], ...]


@dataclass(frozen=True, slots=True)
class ProfileOverrides:
    stores: tuple[str, ...] | None = None
    budget: int | float | str | None = None
    servings: int | None = None
    exclude_ingredients: tuple[str, ...] | None = None
    max_minutes: int | None = None


@dataclass(frozen=True, slots=True)
class Recommend:
    profile: ProfileOverrides = ProfileOverrides()
    max_dishes: int | None = None


@dataclass(frozen=True, slots=True)
class GetRecipe:
    recipe_id: str
    servings: int | None = None


@dataclass(frozen=True, slots=True)
class SearchRecipes:
    query: str


@dataclass(frozen=True, slots=True)
class StorePrices:
    """Без запроса — расчёт текущего списка, с запросом — поиск по витринам."""
    query: str | None = None
    stores: tuple[str, ...] | None = None
    recipe_ids: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class AnalyzeMenu:
    recipe_ids: tuple[str, ...] | None = None
    profile: ProfileOverrides | None = None


@dataclass(frozen=True, slots=True)
class FinalAnswer:
    content: str
    attachments: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class ToolResult:
    id: int
    name: Literal["recommend", "get_recipe", "analyze_menu", "search_recipes", "store_prices"]
    data: dict | None = None
    error: str | None = None


class Provider(Protocol):
    def respond(self, context: Context, results: tuple[ToolResult, ...], /) -> (
        Recommend | GetRecipe | AnalyzeMenu | SearchRecipes | StorePrices | FinalAnswer
    ):
        """Выбрать один инструмент или ответ. Для операций ввода-вывода адаптер задаёт тайм-аут.

        История приходит из браузера. Используйте результаты инструментов как источник фактов
        о блюдах и ценах. Ссылки attachments допустимы для GetRecipe, StorePrices и AnalyzeMenu
        текущего запроса. Для авторских рецептов сначала SearchRecipes, потом GetRecipe
        по полученному id без изменения порций. Текст FinalAnswer не публикуется напрямую.
        StorePrices читает витрины без подтверждения наличия. Тип цен указан в результате AnalyzeMenu.
        """
        ...


class ChatError(Exception):
    def __init__(self, code: str, message: str, status: HTTPStatus):
        super().__init__(message)
        self.code = code
        self.status = status


def provider_unavailable() -> ChatError:
    return ChatError("provider_unavailable", "Модель Фуди пока не подключена.", HTTPStatus.SERVICE_UNAVAILABLE)


def _provider_error() -> ChatError:
    return ChatError("provider_error", "Модель Фуди не смогла подготовить ответ.", HTTPStatus.BAD_GATEWAY)


def _text(value, limit, label):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label} — ожидается непустая строка до {limit} символов")
    value.encode("utf-8")
    return value.strip()


class Chat:
    def __init__(self, provider: Provider | None, plan: dict, recommend: Callable[[dict, dict], dict],
                 calculate: Callable[[dict], dict], validate_menu: Callable[[dict], None], *, library=None):
        self.provider = provider
        self.library = library or {}
        self.plan = plan
        self.recommend = recommend
        self.calculate = calculate
        self.validate_menu = validate_menu
        self.active_turn = Lock()

    @property
    def available(self) -> bool:
        return self.provider is not None

    def respond(self, payload: object) -> dict:
        if not self.available:
            raise provider_unavailable()
        try:
            context, menu = self._read_request(payload)
        except ValueError as error:
            raise ChatError("invalid_request", str(error), HTTPStatus.BAD_REQUEST) from error
        if not self.active_turn.acquire(blocking=False):
            raise ChatError("busy", "Фуди обрабатывает другой запрос. Попробуйте ещё раз.",
                            HTTPStatus.SERVICE_UNAVAILABLE)
        try:
            return self._run(context, menu)
        finally:
            self.active_turn.release()

    def _read_request(self, payload):
        model.fields(payload, ("message", "profile"), "запрос Фуди", ("history", "menu"))
        message = _text(payload["message"], MAX_MESSAGE, "сообщение")
        history = []
        for index, item in enumerate(basket.array(payload.get("history", []), "история", 0, MAX_HISTORY)):
            model.fields(item, ("role", "content"), "сообщение из истории")
            role = "assistant" if index % 2 else "user"
            if item["role"] != role:
                raise ValueError("история — ожидаются пары из сообщения пользователя и ответа")
            limit = MAX_ANSWER if role == "assistant" else MAX_MESSAGE
            history.append(Message(role, _text(item["content"], limit, "история")))
        if len(history) % 2:
            raise ValueError("история — ожидаются завершённые пары из сообщения пользователя и ответа")
        ingredients = tuple(CatalogItem(item["id"], item["name"]) for item in self.plan["ingredients"])
        recipes = tuple(CatalogItem(item["id"], item["name"]) for item in self.plan["recipes"])
        profile = self._validated_profile(payload["profile"], ingredients)
        menu = payload.get("menu", {})
        self.validate_menu(menu)
        stock = {r["ingredient"]: r["amount"] for r in self.plan.get("pantry", [])}
        stock.update(menu.get("pantry", {}))
        pantry = tuple((r["id"], str(stock[r["id"]]), r["unit"]) for r in self.plan["ingredients"]
                       if r["id"] in stock)
        return Context(message, tuple(history), profile, ingredients, recipes,
                       min(len(self.plan["dinners"]), personal.MAX_DISHES), pantry), menu

    @staticmethod
    def _validated_profile(settings, ingredients):
        parsed = personal.read_profile(settings, tuple(item.id for item in ingredients))
        return Profile(tuple(settings["stores"]), parsed.budget / 100, parsed.servings,
                       tuple(item.id for item in ingredients if item.id in parsed.excluded), parsed.max_minutes)

    def _profile_settings(self, context, overrides):
        if type(overrides) is not ProfileOverrides:
            raise ValueError("ожидаются параметры ProfileOverrides")
        settings = context.profile.menu_settings()
        for field in ("budget", "servings", "max_minutes"):
            if (value := getattr(overrides, field)) is not None:
                settings[field] = value
        if overrides.stores is not None:
            if type(overrides.stores) is not tuple:
                raise ValueError("магазины — ожидается кортеж кодов")
            settings["stores"] = list(overrides.stores)
        if overrides.exclude_ingredients is not None:
            if type(overrides.exclude_ingredients) is not tuple or any(
                type(code) is not str for code in overrides.exclude_ingredients
            ):
                raise ValueError("исключения — ожидается кортеж кодов ингредиентов")
            if len(overrides.exclude_ingredients) > len(context.ingredients):
                raise ValueError("слишком много исключённых ингредиентов")
            settings["exclude_ingredients"] = list(dict.fromkeys(
                (*context.profile.exclude_ingredients, *overrides.exclude_ingredients)
            ))
        return self._validated_profile(settings, context.ingredients).menu_settings()

    def _run(self, context, menu):
        results = []
        tools = {Recommend: ("recommend", self._recommend), GetRecipe: ("get_recipe", self._get_recipe),
                 AnalyzeMenu: ("analyze_menu", self._analyze_menu),
                 SearchRecipes: ("search_recipes", self._search_recipes),
                 StorePrices: ("store_prices", self._store_prices)}
        for index in range(MAX_TOOL_CALLS + 1):
            try:
                decision = self.provider.respond(context, tuple(deepcopy(results)))
                if type(decision) is FinalAnswer:
                    return self._final(decision, results, public="sources" in self.plan)
            except Exception as error:
                raise _provider_error() from error
            if type(decision) not in tools:
                raise _provider_error()
            if index == MAX_TOOL_CALLS:
                raise ChatError("tool_limit", "Фуди исчерпал лимит проверок для одного запроса.", HTTPStatus.BAD_GATEWAY)
            name, run_tool = tools[type(decision)]
            try:
                results.append(ToolResult(index + 1, name, data=run_tool(decision, context, menu)))
            except ValueError as error:
                results.append(ToolResult(index + 1, name, error=str(error)))
            except Exception as error:
                raise ChatError("calculation_error", "ЕдаПро не удалось прочитать каталог или рассчитать меню.",
                                HTTPStatus.INTERNAL_SERVER_ERROR) from error

    def _recommend(self, query, context, menu):
        limit = context.max_dishes if query.max_dishes is None else query.max_dishes
        if type(limit) is not int or not 1 <= limit <= context.max_dishes:
            raise ValueError(f"число блюд — от 1 до {context.max_dishes}")
        plan = {**self.plan, "dinners": self.plan["dinners"][:limit]}
        settings = self._profile_settings(context, query.profile)
        result = self.recommend(plan, {**settings, "pantry": menu.get("pantry", {})})
        # Штатный текст подбора рассчитан на исходное число ужинов.
        return {**{key: value for key, value in result.items() if key != "message"},
                "kind": "public_catalog" if "sources" in plan else "demo", "profile": settings}

    def _store_prices(self, query, context, menu):
        stores = context.profile.stores if query.stores is None else query.stores
        if (type(stores) is not tuple or not 1 <= len(stores) <= len(showcase.STORES)
                or any(type(s) is not str or s not in showcase.STORES for s in stores)
                or len(stores) != len(set(stores))):
            raise ValueError("неизвестная сеть или повтор магазина")
        if query.recipe_ids is not None:
            if query.query is not None:
                raise ValueError("выберите поиск товара или оценку меню")
            proposed = self._analyze_menu(AnalyzeMenu(query.recipe_ids), context, menu)
            data = showcase.for_menu(proposed["result"], stores)
            data["dishes"] = [d["name"] for d in proposed["result"]["basket"]["dinners"]]
            return data
        if query.query is None:
            return showcase.for_menu(self.calculate(menu), stores)
        text = _text(query.query, 100, "товар")
        matches = showcase.search(showcase.products(), text, stores)
        return {"kind": "public_catalog", "items": [r for r in matches if not r["stale"]
                and r["price_kopecks"] and r["catalog_availability"] != "out_of_stock"][:12]}

    def _search_recipes(self, query, context, menu):
        terms = _text(query.query, 100, "поиск").casefold().replace("ё", "е").split()
        if context.profile.exclude_ingredients:
            return {"items": [], "reason": "Состав авторских рецептов не проверен на исключения."}
        items = []
        for row in self.library.values():
            text = " ".join([row["name"], row["category"], *row["ingredients"]]).casefold().replace("ё", "е")
            if row["minutes"] <= context.profile.max_minutes and all(t in text for t in terms):
                items.append({k: row[k] for k in ("id", "name", "minutes", "portions", "rating")})
                if len(items) == 12:
                    break
        return {"items": items}

    def _get_recipe(self, query, context, menu):
        servings = context.profile.servings if query.servings is None else basket.portions(query.servings)
        code = model.key(query.recipe_id, "код рецепта")
        if code in self.library:
            row = self.library[code]
            if context.profile.exclude_ingredients or row["minutes"] > context.profile.max_minutes:
                raise ValueError("рецепт не прошёл проверку ограничений профиля")
            if query.servings is not None and servings != row["portions"]:
                raise ValueError("для авторского рецепта доступны только исходные порции")
            return {**row, "recipe_id": code, "source": "eda"}
        ingredients, recipes, _, _ = basket.normalized_plan(self.plan)
        if code not in recipes or "cooking" not in recipes[code]:
            raise ValueError("рецепта с таким кодом и инструкцией нет в каталоге")
        if recipes[code]["cooking"]["minutes"] > context.profile.max_minutes:
            raise ValueError("время приготовления превышает лимит профиля")
        if context.profile.exclude_ingredients and any(
                item["ingredient"] in context.profile.exclude_ingredients
                for recipe in self.plan["recipes"] if recipe["id"] == code for item in recipe["ingredients"]):
            raise ValueError("рецепт содержит исключённый продукт")
        dishes, _ = basket.requirements(recipes, {code: {"recipe_id": code, "portions": servings}},
                                        ingredients=ingredients)
        return dishes[0]

    def _analyze_menu(self, query, context, menu):
        if query.recipe_ids is None:
            if query.profile is not None:
                raise ValueError("для нового профиля укажите рецепты предлагаемого меню")
            return {"choices": None, "result": self.calculate(menu)}

        codes = query.recipe_ids
        if type(codes) is not tuple or not 1 <= len(codes) <= context.max_dishes:
            raise ValueError(f"укажите от 1 до {context.max_dishes} кодов разных рецептов")
        codes = tuple(model.key(code, "код рецепта") for code in codes)
        settings = self._profile_settings(context, ProfileOverrides() if query.profile is None else query.profile)
        selected = {slot["id"]: code for slot, code in zip(self.plan["dinners"], codes)}
        choices = {"profile": settings, "recipes": selected,
                   "pantry": menu.get("pantry", {}), "portions": {}, "replacement": None}
        return {"choices": choices, "result": self.calculate(choices)}

    @staticmethod
    def _final(answer, results, *, public=False):
        message = _text(answer.content, MAX_ANSWER, "ответ Фуди")
        attachment_ids = answer.attachments
        if (type(attachment_ids) is not tuple or len(attachment_ids) > len(results)
                or any(type(index) is not int or not 1 <= index <= len(results) for index in attachment_ids)
                or len(set(attachment_ids)) != len(attachment_ids)):
            raise ValueError("ответ ссылается на неизвестные или повторяющиеся результаты")
        # Model prose is untrusted, even if the model attached a valid catalog item.
        prompts = {"Уточните число ужинов.", "Сколько порций нужно?", "Какие продукты исключить?"}
        fallback = "В каталоге нет подходящего варианта. Уточните блюдо или ингредиенты."
        response = {"message": message if message in prompts else fallback, "kind": "public_catalog" if public else "demo",
                    "proposal": None, "recipes": [], "analysis": None}
        for index in attachment_ids:
            result = results[index - 1]
            if result.error is not None or result.name not in ("get_recipe", "analyze_menu", "store_prices"):
                raise ValueError("этот результат нельзя приложить к ответу")
            if result.name == "store_prices":
                response.setdefault("prices", []).append(result.data)
                continue
            if result.name == "get_recipe":
                response["recipes"].append(result.data)
                continue
            target = "analysis" if result.data["choices"] is None else "proposal"
            if response[target] is not None:
                raise ValueError("ответ уже содержит расчёт этого вида")
            response[target] = result.data["result"] if target == "analysis" else result.data
        if attachment_ids:
            parts = []
            if response["recipes"]:
                parts.append("Рецепты из каталога")
            if response["proposal"] or response["analysis"]:
                parts.append("Расчёт по снимку витрин" if public else "Расчёт по демо-ценам")
            if response.get("prices"):
                parts.append("Цены витрин без учёта адреса. Наличие не подтверждено")
                if len(parts) == 1:
                    response["kind"] = "public_catalog"
            response["message"] = ". ".join(parts)
        elif results and results[-1].name == "search_recipes" and results[-1].data:
            response["message"] = results[-1].data.get("reason", response["message"])
        return response
