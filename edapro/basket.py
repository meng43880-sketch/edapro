"""Расчёт потребности по меню и подбор целых упаковок в каждой сети."""

import json
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from math import ceil, gcd

from . import catalog
from .model import checked, fields, key, label, retailer_key, scaled_integer


MEASURES = ("ст. л.", "ч. л.", "шт.", "стак.", "пуч.", "вет.", "зуб.", "кус.", "банк.", "гол.", "стеб.", "щеп.", "по вкусу")
UNITS = ("g", "ml", "pc")
MAX_QUANTITY = 1_000_000
MAX_STATES = 100_000
MAX_STEPS = 2_000_000


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"план — повторяется поле {name!r}")
        result[name] = value
    return result


def read_plan(path):
    with path.open(encoding="utf-8-sig") as stream:
        contents = stream.read(262_145)
    if len(contents) > 262_144:
        raise ValueError("план — разрешено до 262 144 символов")
    try:
        return json.loads(contents, object_pairs_hook=unique_object)
    except RecursionError as error:
        raise ValueError("план — слишком глубокая вложенность JSON") from error


def array(value, name, minimum, maximum):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ValueError(f"{name} — ожидается массив длиной от {minimum} до {maximum}")
    return value


def unique_put(index, identifier, value, name):
    if identifier in index:
        raise ValueError(f"{name} — повторяется код {identifier!r}")
    index[identifier] = value


def portions(value):
    if type(value) is not int or not 1 <= value <= 100:
        raise ValueError("порции — ожидается целое число от 1 до 100")
    return value


def cooking(value):
    fields(value, ("minutes", "steps"), "приготовление", ("source",))
    minutes = value["minutes"]
    if type(minutes) is not int or minutes < 1:
        raise ValueError("время приготовления — ожидается положительное число минут")
    if "source" in value and value["steps"] == []:
        if not str(value["source"]).startswith("https://eda.rambler.ru/recepty/"):
            raise ValueError("неизвестный источник рецепта")
        return dict(value)
    steps = [label(step, "шаг приготовления") for step in array(value["steps"], "шаги приготовления", 1, 32)]
    return {"minutes": minutes, "steps": steps}


def amounts(values, ingredients, name, allow_zero=False):
    result = {}
    for row in array(values, name, 0 if allow_zero else 1, 64 if allow_zero else 32):
        fields(row, ("ingredient", "amount", "unit"), name)
        ingredient_id = key(row["ingredient"], "код ингредиента")
        if ingredient_id not in ingredients:
            raise ValueError(f"{name} — неизвестный ингредиент {ingredient_id!r}")
        unit = ingredients[ingredient_id]["unit"]
        if row["unit"] != unit:
            raise ValueError(f"{name} — единица для {ingredient_id!r} должна быть {unit}")
        scale = 1 if unit == "pc" else 1_000
        value = row["amount"]
        quantity = Fraction(scaled_integer(str(value) if isinstance(value, float) else value, scale, name), scale)
        if quantity > MAX_QUANTITY or (not allow_zero and quantity == 0):
            raise ValueError(f"{name} — недопустимое количество {ingredient_id!r}, максимум {MAX_QUANTITY}")
        unique_put(result, ingredient_id, quantity, name)
    return result


def normalized_plan(plan):
    fields(plan, ("version", "ingredients", "recipes", "dinners"), "план", ("pantry", "sources", "stores"))
    if type(plan["version"]) is not int or plan["version"] != 1:
        raise ValueError("поддерживается только версия плана 1")

    ingredients = {}
    owners = {}
    for item in array(plan["ingredients"], "ingredients", 1, 512 if "sources" in plan else 64):
        fields(item, ("id", "name", "unit", "products"), "ингредиент")
        ingredient_id = key(item["id"], "код ингредиента")
        products = []
        for item_code in array(item["products"], "products", 0, 16):
            code = key(item_code, "код товара")
            if code in owners:
                raise ValueError(f"товар {code!r} уже указан для ингредиента {owners[code]!r}")
            owners[code] = ingredient_id
            products.append(code)
        unique_put(ingredients, ingredient_id, {
            "name": label(item["name"], "название ингредиента"),
            "unit": checked(item["unit"], UNITS + MEASURES if "sources" in plan else UNITS, "единица ингредиента"),
            "products": products,
        }, "ingredients")
    if len(owners) > 256:
        raise ValueError("план — разрешено до 256 кодов товаров")

    recipes = {}
    for item in array(plan["recipes"], "recipes", 1, 64):
        fields(item, ("id", "name", "portions", "ingredients"), "рецепт", ("cooking", "tags"))
        recipe_id = key(item["id"], "код рецепта")
        recipe = {
            "name": label(item["name"], "название рецепта"),
            "portions": portions(item["portions"]),
            "amounts": amounts(item["ingredients"], ingredients, f"рецепт {recipe_id!r}"),
        }
        if "cooking" in item:
            recipe["cooking"] = cooking(item["cooking"])
        unique_put(recipes, recipe_id, recipe, "recipes")

    dinners = {}
    for item in array(plan["dinners"], "dinners", 0 if "sources" in plan else 1, 30):
        if "sources" in plan and set(item) == {"id"}:
            continue
        fields(item, ("id", "recipe", "portions"), "ужин", ("alternatives",))
        dinner_id = key(item["id"], "код ужина")
        recipe_id = key(item["recipe"], "код рецепта")
        alternatives = [key(value, "код рецепта") for value in array(item.get("alternatives", []), "alternatives", 0, 16)]
        for code in (recipe_id, *alternatives):
            if code not in recipes:
                raise ValueError(f"ужин {dinner_id!r} — неизвестный рецепт {code!r}")
        if len(set(alternatives)) != len(alternatives) or recipe_id in alternatives:
            raise ValueError(f"ужин {dinner_id!r} — рецепт повторяется среди вариантов")
        unique_put(dinners, dinner_id, {
            "recipe_id": recipe_id, "portions": portions(item["portions"]), "alternatives": alternatives,
        }, "dinners")

    pantry = amounts(plan.get("pantry", []), ingredients, "домашний запас", allow_zero=True)
    return ingredients, recipes, dinners, pantry


def requirements(recipes, dinners, replacement=None, *, ingredients=None):
    menu = []
    demand = Counter()
    for dinner_id, dinner in dinners.items():
        recipe_id = replacement[1] if replacement and replacement[0] == dinner_id else dinner["recipe_id"]
        recipe = recipes[recipe_id]
        row = {"id": dinner_id, "recipe_id": recipe_id, "name": recipe["name"], "portions": dinner["portions"]}
        multiplier = Fraction(dinner["portions"], recipe["portions"])
        scaled_amounts = {code: amount * multiplier for code, amount in recipe["amounts"].items()}
        for ingredient_id, amount in scaled_amounts.items():
            demand[ingredient_id] += amount
            if demand[ingredient_id] > MAX_QUANTITY:
                raise ValueError(f"потребность {ingredient_id!r} превышает {MAX_QUANTITY}")
        if ingredients is not None:
            row["ingredients"] = [
                {"id": code, "name": ingredients[code]["name"], "unit": ingredients[code]["unit"],
                 "amount": json_amount(amount)}
                for code, amount in scaled_amounts.items()
            ]
            if "cooking" in recipe:
                row["cooking"] = recipe["cooking"]
        menu.append(row)
    return menu, demand


@dataclass(frozen=True, slots=True)
class PackageOption:
    amount: int
    price: int
    product_id: str
    product_name: str
    sku: str
    observed_at: str
    source: str


def retailer_options(ingredient, retailer, offers):
    options = []
    unknowns = []
    for code in ingredient["products"]:
        if code not in offers:
            unknowns.append({"product_id": code, "reason": "product_unknown"})
            continue
        product, candidates, excluded = offers[code]
        package = product["package"]
        if package is None or package["unit"] != ingredient["unit"]:
            reason = "package_unknown" if package is None else "incompatible_package_unit"
            unknowns.append({"product_id": code, "reason": reason})
            continue
        matched = [item for item in candidates if item["retailer_key"] == retailer]
        rejected = [entry for entry in excluded if entry["offer"]["retailer_key"] == retailer]
        options.extend(PackageOption(
            amount=package["amount_each"] * package["count"], price=item["price_kopecks"],
            product_id=code, product_name=product["name"], sku=item["sku"],
            observed_at=item["observed_at"], source=item["source"],
        ) for item in matched)
        unknowns.extend({"product_id": code, "sku": entry["offer"]["sku"],
                         "observed_at": entry["offer"]["observed_at"], "reason": entry["reason"]}
                        for entry in rejected)
        if not matched and not rejected:
            unknowns.append({"product_id": code, "reason": "observation_missing_in_context"})
    return options, unknowns


def cheapest_packages(options, required, steps_remaining):
    same_size = {}
    for option in sorted(options, key=lambda value: (value.price, value.product_id, value.sku)):
        same_size.setdefault(option.amount, option)
    choices = list(same_size.values())
    if len(choices) == 1:
        option = choices[0]
        return {option: ceil(required / option.amount)}, 0

    divisor = gcd(*same_size)
    sizes = [option.amount // divisor for option in choices]
    target = ceil(required / divisor)
    steps = target * len(choices)
    if target > MAX_STATES or steps > steps_remaining:
        raise ValueError("подбор упаковок слишком велик — уменьшите порции или число фасовок")

    # Продлеваем только наборы ниже цели. Цена неотрицательна, а лишний объём ухудшает равенство цен.
    paths = [None] * target
    paths[0] = (0, 0, 0, 0)
    best = None
    for quantity, path in enumerate(paths):
        if path is None:
            continue
        prior_cost, prior_count, _, _ = path
        for index, (option, size) in enumerate(zip(choices, sizes)):
            amount = quantity + size
            cost = prior_cost + option.price
            count = prior_count + 1
            if amount >= target:
                candidate = (cost, amount, count)
                if best is None or candidate < best:
                    best = candidate
                    final_quantity, final_index = quantity, index
                continue
            if paths[amount] is None or (cost, count) < paths[amount][:2]:
                paths[amount] = (cost, count, quantity, index)

    selected = Counter({choices[final_index]: 1})
    while final_quantity:
        _, _, final_quantity, index = paths[final_quantity]
        selected[choices[index]] += 1
    return selected, steps


def json_amount(amount):
    return int(amount) if amount.denominator == 1 else str(amount)


def price_ingredient(ingredient_id, ingredient, required, pantry, retailer, offers, steps_remaining):
    pantry_used = min(pantry, required)
    to_buy = required - pantry_used
    row = {
        "id": ingredient_id, "name": ingredient["name"], "unit": ingredient["unit"],
        "required": json_amount(required), "pantry": json_amount(pantry),
        "pantry_used": json_amount(pantry_used), "to_buy": json_amount(to_buy),
        "purchased": 0, "leftover": json_amount(pantry - pantry_used), "cost_kopecks": 0,
        "status": "covered_by_pantry", "packages": [], "unknowns": [],
    }
    if not to_buy:
        return row, 0
    if hasattr(offers, "price"):
        return offers.price(row, retailer), 0
    options, unknowns = retailer_options(ingredient, retailer, offers)
    row["unknowns"] = unknowns
    if not options:
        if not unknowns:
            row["unknowns"] = [{"product_id": None, "reason": "no_allowed_products"}]
        return dict(row, purchased=None, leftover=None, cost_kopecks=None, status="unknown"), 0

    selected, steps = cheapest_packages(options, to_buy, steps_remaining)
    packages = [{
        "product_id": option.product_id, "product_name": option.product_name, "sku": option.sku,
        "count": count, "amount_per_package": option.amount, "unit_price_kopecks": option.price,
        "cost_kopecks": option.price * count, "observed_at": option.observed_at, "source": option.source,
    } for option, count in sorted(selected.items(), key=lambda entry: (entry[0].product_id, entry[0].sku))]
    purchased = sum(option.amount * count for option, count in selected.items())
    return dict(row, purchased=purchased, leftover=json_amount(pantry + purchased - required),
                cost_kopecks=sum(item["cost_kopecks"] for item in packages), status="priced", packages=packages), steps


def price_menu(menu, demand, ingredients, pantry, retailers, offers):
    results = []
    steps_remaining = MAX_STEPS
    for retailer in retailers:
        retailer_code = retailer_key(retailer)
        rows = []
        for ingredient_id, required in demand.items():
            row, steps = price_ingredient(ingredient_id, ingredients[ingredient_id], required,
                                          pantry.get(ingredient_id, 0), retailer_code, offers, steps_remaining)
            steps_remaining -= steps
            rows.append(row)
        known = sum(row["cost_kopecks"] for row in rows if row["cost_kopecks"] is not None)
        complete = all(row["status"] != "unknown" for row in rows)
        results.append({"retailer": retailer, "ingredients": rows,
                        "status": "complete" if complete else "incomplete",
                        "goods_subtotal_kopecks": known if complete else None, "known_subtotal_kopecks": known})
    winners = []
    complete = all(item["status"] == "complete" for item in results)
    comparable = [item for item in results if item["status"] == "complete"]
    if hasattr(offers, "price") and comparable:
        lowest = min(item["goods_subtotal_kopecks"] for item in comparable)
        winners = [item["retailer"] for item in comparable if item["goods_subtotal_kopecks"] == lowest]
        status = "compared" if len(comparable) > 1 else "complete"
    elif complete and len(results) == 1:
        status = "complete"
    elif complete:
        lowest = min(item["goods_subtotal_kopecks"] for item in results)
        winners = [item["retailer"] for item in results if item["goods_subtotal_kopecks"] == lowest]
        status = "compared"
    else:
        status = "insufficient_complete_retailers"
    return {"dinners": menu, "retailers": results, "lowest_goods_subtotal_retailers": winners,
            "status": status}


def calculate(database, plan, retailers, where, at, max_age_hours=24, demo=False, replacement=None,
              *, market=None, include_recipe_details=False, allow_single_retailer=False):
    """Рассчитать исходное меню и, при наличии replacement=(dinner_id, recipe_id), замену."""
    minimum = 1 if allow_single_retailer else 2
    error = ("укажите одну или две разные торговые сети" if allow_single_retailer
             else "укажите две разные торговые сети через --retailer")
    if not isinstance(retailers, (tuple, list)) or not minimum <= len(retailers) <= (len(plan["stores"]) if market is not None else 2):
        raise ValueError(error)
    retailers = [label(name, "сеть") for name in retailers]
    if len({retailer_key(name) for name in retailers}) != len(retailers):
        raise ValueError(error)
    ingredients, recipes, dinners, pantry = normalized_plan(plan)
    if replacement is not None:
        if not isinstance(replacement, (tuple, list)) or len(replacement) != 2:
            raise ValueError("замена — ожидаются код ужина и код рецепта")
        dinner_id, recipe_id = (key(code, "код для замены") for code in replacement)
        if dinner_id not in dinners or recipe_id not in dinners[dinner_id]["alternatives"]:
            raise ValueError(f"замена {dinner_id!r} на {recipe_id!r} отсутствует среди разрешённых")
        replacement = (dinner_id, recipe_id)

    details = ingredients if include_recipe_details else None
    menus = [requirements(recipes, dinners, ingredients=details)]
    if replacement:
        menus.append(requirements(recipes, dinners, replacement, ingredients=details))
    codes = {code for _, demand in menus for ingredient_id, needed in demand.items()
             if needed > pantry.get(ingredient_id, 0) for code in ingredients[ingredient_id]["products"]}
    offers = market if market is not None else catalog.offer_candidates(database, codes, where, at, max_age_hours, demo)
    base = price_menu(*menus[0], ingredients, pantry, retailers, offers)
    alternative = None
    if replacement:
        changed = price_menu(*menus[1], ingredients, pantry, retailers, offers)
        deltas = []
        for before, after in zip(base["retailers"], changed["retailers"]):
            if before["status"] == after["status"] == "complete":
                deltas.append({"retailer": after["retailer"], "delta_kopecks": (
                    after["goods_subtotal_kopecks"] - before["goods_subtotal_kopecks"]
                )})
        alternative = {"dinner_id": dinner_id, "recipe_id": recipe_id, "basket": changed,
                       "goods_subtotal_delta_kopecks": deltas}

    return {"kind": "demo" if demo else "real", "context": where, "as_of": at, "max_age_hours": max_age_hours,
            "delivery_verified": False if where["channel"] == "delivery" else None,
            "goods_subtotal_includes_delivery": False, "basket": base, "replacement": alternative}
