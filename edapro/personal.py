"""Подбор ужинов по составу, времени и стоимости продуктовой корзины."""

from dataclasses import dataclass
from itertools import combinations

from . import basket, catalog, model


from .showcase import STORES
from .real_menu import Market
PROFILE_FIELDS = ("stores", "budget", "servings", "exclude_ingredients", "max_minutes")
MAX_DISHES = 3


@dataclass(frozen=True, slots=True)
class Profile:
    retailers: tuple[str, ...]
    budget: int
    servings: int
    excluded: frozenset[str]
    max_minutes: int


def read_profile(value, ingredient_ids):
    model.fields(value, PROFILE_FIELDS, "параметры подбора")
    stores = [model.checked(code, tuple(STORES), "магазин")
              for code in basket.array(value["stores"], "магазины", 1, len(STORES))]
    if len(set(stores)) != len(stores):
        raise ValueError("магазины — выберите разные сети")
    budget = value["budget"]
    budget = model.scaled_integer(str(budget) if type(budget) is float else budget, 100, "бюджет в рублях")
    excluded = frozenset(model.checked(code, ingredient_ids, "исключённый ингредиент")
                         for code in basket.array(value["exclude_ingredients"], "исключения", 0, len(ingredient_ids)))
    max_minutes = value["max_minutes"]
    if type(max_minutes) is not int or max_minutes < 1:
        raise ValueError("максимальное время — укажите целое число минут от 1")
    return Profile(tuple(STORES[code] for code in stores), budget, basket.portions(value["servings"]),
                   excluded, max_minutes)


def eligible_recipes(recipes, profile):
    return {
        recipe["id"]: recipe
        for recipe in recipes
        if recipe.get("cooking") and recipe["cooking"]["minutes"] <= profile.max_minutes
        and profile.excluded.isdisjoint(recipe.get("tags", ()))
        and all(item["ingredient"] not in profile.excluded for item in recipe["ingredients"])
    }


def read_selection(value, dinner_ids, eligible):
    model.fields(value, (), "выбранные блюда", dinner_ids)
    if not 1 <= len(value) <= MAX_DISHES:
        raise ValueError(f"выберите от 1 до {MAX_DISHES} разных блюд")
    selection = {slot: model.key(recipe, "код рецепта") for slot, recipe in value.items()}
    chosen = set(selection.values())
    if chosen - eligible.keys():
        raise ValueError("выбранное блюдо недоступно с текущими ограничениями состава и времени")
    if len(chosen) != len(selection):
        raise ValueError("выбранные блюда должны быть разными")
    return selection


def lowest_complete(report):
    return min(((item["goods_subtotal_kopecks"], item["retailer"])
                for item in report["retailers"] if item["goods_subtotal_kopecks"] is not None),
               key=lambda item: item[0], default=(None, None))


def budget_summary(price, retailer, budget):
    if price is None:
        status = "no_prices"
        message = "Для этих блюд нет полной цены корзины в выбранных магазинах."
    elif price > budget:
        status = "over_budget"
        whole, fractional = divmod(price - budget, 100)
        difference = f"{whole:,}".replace(",", " ")
        if fractional:
            difference += f",{fractional:02}"
        message = f"Стоимость продуктов превышает бюджет на {difference} ₽."
    else:
        status = "ok"
        message = "Стоимость продуктов укладывается в бюджет."
    return {"status": status, "message": message, "total_kopecks": price,
            "budget_kopecks": budget, "retailer": retailer}


def recommend(database, plan, profile, where, at):
    ingredients, recipes, dinners, pantry = basket.normalized_plan(plan)
    eligible = eligible_recipes(plan["recipes"], profile)
    if not eligible:
        return {**budget_summary(None, None, profile.budget), "status": "no_matches",
                "message": "В каталоге нет блюд с заданными ограничениями состава и времени.",
                "recipes": [], "selected_recipes": {}}

    slots = tuple(d["id"] for d in plan["dinners"])[:MAX_DISHES]
    codes = {product for code in eligible for ingredient in recipes[code]["amounts"]
             for product in ingredients[ingredient]["products"]}
    offers = Market() if "sources" in plan else catalog.offer_candidates(database, codes, where, at, max_age_hours=24, demo=True)

    coverage = {}

    def price_selection(selected):
        portions = {slot: {"recipe_id": code, "portions": profile.servings}
                    for slot, code in zip(slots, selected)}
        menu, demand = basket.requirements(recipes, portions)
        report = basket.price_menu(menu, demand, ingredients, pantry, profile.retailers, offers)
        if len(selected) == 1 and "sources" in plan:
            def unknown(store):
                return sum(row["status"] == "unknown" for row in store["ingredients"])
            best = min(report["retailers"], key=lambda s: (unknown(s), s["known_subtotal_kopecks"]))
            needed = sum(row["status"] != "covered_by_pantry" for row in best["ingredients"])
            coverage[selected[0]] = dict(known=needed - unknown(best), needed=needed,
                                         subtotal=best["known_subtotal_kopecks"], store=best["retailer"])
        return lowest_complete(report)

    singles = {code: price_selection((code,)) for code in eligible}
    selected, total = min((((code,), price) for code, price in singles.items() if price[0] is not None),
                          key=lambda item: item[1][0], default=((), (None, None)))
    # При добавлении блюда стоимость целых упаковок либо сохраняется, либо растёт.
    affordable = [code for code, (price, _) in singles.items() if price is not None and price <= profile.budget]
    for size in range(min(len(slots), len(affordable)), 1, -1):
        priced = ((group, price_selection(group)) for group in combinations(affordable, size))
        group, price = min(((group, price) for group, price in priced if price[0] is not None),
                           key=lambda item: item[1][0], default=((), (None, None)))
        if price[0] is not None and price[0] <= profile.budget:
            selected, total = group, price
            break

    summary = budget_summary(*total, profile.budget)
    if summary["status"] == "ok" and len(selected) < len(slots):
        if len(selected) == len(eligible):
            summary["message"] += " В каталоге меньше трёх блюд с заданным составом и временем."
        else:
            summary["message"] += " Добавление блюда потребует большего бюджета или полной цены корзины."

    reason = "Время приготовления подходит."
    if profile.excluded:
        reason += " В составе рецепта нет исключённых ингредиентов."
    cards = [{"id": code, "name": recipe["name"], "minutes": recipe["cooking"]["minutes"],
              "price_kopecks": singles[code][0], "reason": reason, "selected": code in selected}
             for code, recipe in eligible.items()]
    if coverage:
        for card in cards:
            card["coverage"] = coverage[card["id"]]
    return {**summary, "recipes": cards, "selected_recipes": dict(zip(slots, selected))}
