"""Bind editorial recipe quantities to compatible, reviewed retail SKUs."""
from fractions import Fraction
from hashlib import sha256

from . import showcase, model

FOODS = {"Оливковое масло": ("olive-oil", "ml"),
         "Вода": ("water", "ml"),
         "Соль": ("salt", "g"),
         "Сухие дрожжи": ("yeast", "g"),
         "Мягкий творог": ("soft-curd", "g"),
         "Спагетти": ("spaghetti", "g"),
         "Бекон": ("bacon", "g"),
         "Говяжий фарш": ("beef-mince", "g"),
         "Рукола": ("arugula", "g"),
         "Майонез": ("mayo", "g"),
         "Баклажаны": ("eggplant", "g"),
         "Свекла": ("beet", "g"),
         "Сливки 20%-ные": ("cream20", "ml"),
         "Тыква": ("pumpkin", "g"),
         "Маслины": ("olives", "g"),
         "Зеленая стручковая фасоль": ("green-beans", "g"),
         "Куриная грудка": ("chicken", "g"),
         "Темный шоколад": ("dark-chocolate", "g"), "Грецкие орехи": ("walnuts", "g"),
         "Коричневый сахар": ("brown-sugar", "g"),
         "Творог": ("curd", "g"), "Сливочное масло": ("butter", "g"),
         "Молоко": ("milk", "ml"), "Сметана": ("sour-cream", "g"),
         "Пшеничная мука": ("flour", "g"), "Сахар": ("sugar", "g"),
         "Куриное яйцо": ("eggs", "pc"), "Картофель": ("potatoes", "g"),
         "Репчатый лук": ("onion", "g"), "Морковь": ("carrot", "g"),
         "Подсолнечное масло": ("oil", "ml"), "Шампиньоны": ("mushrooms", "g"),
         "Рис": ("rice", "g")}
MEASURES = {"столов": "ст. л.", "чайн": "ч. л.", "стакан": "стак.", "пуч": "пуч.",
            "веточ": "вет.", "зуб": "зуб.", "кус": "кус.", "банк": "банк.", "голов": "гол.",
            "стеб": "стеб.", "щепот": "щеп.", "штук": "шт."}


def measure(text):
    if text == "по вкусу":
        return 1, text
    if text == "щепотка":
        return 1, "щеп."
    number, unit = text.split(" ", 1)
    amount = Fraction(number)
    if unit in ("л", "кг"):
        amount *= 1000
    suffix = {"г": "g", "кг": "g", "л": "ml", "мл": "ml"}.get(unit)
    if not suffix:
        suffix = next(value for prefix, value in MEASURES.items() if unit.startswith(prefix))
    return int(amount) if amount.denominator == 1 else float(amount), suffix


def create(library):
    items = {"eggs": dict(id="eggs", name="Яйца куриные", unit="pc", products=[])}
    recipes = []
    sources = {}
    for name, (code, unit) in FOODS.items():
        items.setdefault(code, dict(id=code, name=name, unit=unit, products=[]))
    for r in library.values():
        lines, tags = {}, set()
        for raw in r["ingredients"]:
            name, text = raw.rsplit(", ", 1)
            name = name.strip()
            amount, unit = measure(text)
            code, expected = FOODS.get(name, (None, None))
            if code:
                tags.add(code)
            if "лук" in name.lower().split() or name.startswith("Лук-"):
                tags.add("onion")
            if name == "Коричневый сахар":
                tags.add("sugar")
            if name == "Мягкий творог":
                tags.add("curd")
            if name in ("Курица", "Куриная грудка", "Куриный бульон", "Куриные потроха"):
                tags.add("chicken")
            if expected == "pc" and unit == "шт." and isinstance(amount, int):
                unit = "pc"
            if expected != unit:
                code = "extra-" + sha256((name + "|" + unit).encode()).hexdigest()[:16]
                items.setdefault(code, dict(id=code, name=name, unit=unit, products=[]))
            line = lines.setdefault(code, dict(ingredient=code, unit=unit, amount=0))
            line["amount"] += amount
        sources[r["id"]] = dict(url=r["url"], author=r["author"], image=r["image"], thumbnail=r["thumbnail"])
        recipes.append(dict(id=r["id"], name=r["name"], portions=r["portions"], tags=sorted(tags),
                            ingredients=list(lines.values()), cooking=dict(minutes=r["minutes"],
                            steps=[], source=r["url"])))
    slots = [{"id": f"dinner-{n}"} for n in range(1, 4)]
    return dict(version=1, dinners=slots, pantry=[], sources=sources, stores=showcase.STORES, ingredients=list(items.values()), recipes=recipes)


class Market:
    def __init__(self):
        self.index = {}
        for item in showcase.products():
            if item["ingredient"]:
                self.index.setdefault((model.retailer_key(item["retailer"]), item["ingredient"]), []).append(item)

    def price(self, row, retailer):
        options = (showcase.quote(item, row) for item in self.index.get((retailer, row["id"]), ()))
        best = min(filter(None, options), key=lambda i: i["cost_kopecks"], default=None)
        if not best:
            return dict(row, purchased=None, leftover=None, cost_kopecks=None, status="unknown")
        size = best["size"]["count"] * Fraction(str(best["size"]["amount_each"]))
        need = Fraction(str(row["to_buy"]))
        bought = need if best["catalog_unit"] == "кг" else size * int(best["count"])
        pack = dict(product_id=best["product_id"], sku=best["product_id"].split(":")[-1],
                    product_name=best["name"], source=best["url"], observed_at=best["observed_at"],
                    count=best["count"], amount_per_package=float(size),
                    unit_price_kopecks=best["price_kopecks"], cost_kopecks=best["cost_kopecks"])
        return dict(row, purchased=float(bought), leftover=float(bought - need),
                    cost_kopecks=best["cost_kopecks"], status="priced", packages=[pack])
