"""Validate a cloud model's intent and resolve it against trusted application tools."""
from functools import partial
from . import foodie as f, web


class Intent:
    def __init__(self, decision):
        self.data = decision

    def respond(self, ctx, results):
        data = self.data
        action = data.get("action")
        empty = f.FinalAnswer("Нет результата")
        if results:
            last = results[-1]
            if last.error:
                return empty
            if last.name == "recommend":
                ids = tuple(last.data.get("selected_recipes", {}).values())
                if not ids and last.data.get("status") == "no_prices":
                    # Offer a grocery list only. Never treat missing prices as zero.
                    budget = (self.settings.budget or ctx.profile.budget) * 100
                    candidates = [r for r in last.data["recipes"] if r.get("coverage", {}).get("known")]
                    candidates.sort(key=lambda r: -r["coverage"]["known"] / r["coverage"]["needed"])
                    picks = []
                    for recipe in candidates:
                        if len(picks) >= (data.get("count") or ctx.max_dishes):
                            break
                        if recipe["coverage"]["subtotal"] <= budget:
                            picks.append(recipe["id"])
                            budget -= recipe["coverage"]["subtotal"]
                    ids = tuple(picks)
                return f.AnalyzeMenu(ids, self.settings) if ids else empty
            if last.name == "search_recipes":
                items = last.data["items"]
                return f.GetRecipe(items[0]["id"]) if items else empty
            return f.FinalAnswer("Результат", (last.id,))

        def number(key, limit):
            n = data.get(key)
            if n is not None and (type(n) is not int or not 1 <= n <= limit):
                raise ValueError(key)
            return n

        if action == "menu":
            excluded = data.get("exclude") or []
            if not isinstance(excluded, list) or not all(isinstance(i, str) for i in excluded):
                return empty
            self.settings = f.ProfileOverrides(servings=number("servings", 100),
                max_minutes=number("minutes", 1440), budget=number("budget", 1000000),
                exclude_ingredients=tuple(excluded))
            return f.Recommend(self.settings, number("count", ctx.max_dishes))
        if action == "recipe":
            if data.get("id") in {r.id for r in ctx.recipes}:
                return f.GetRecipe(data["id"], number("servings", 100))
            return f.SearchRecipes(data.get("query"))
        if action in ("price", "basket"):
            query = data.get("query") if action == "price" else None
            if action == "price" and not query:
                return empty
            return f.StorePrices(query, tuple(data.get("stores") or ctx.profile.stores))
        if action == "analysis":
            return f.AnalyzeMenu()
        return empty


def resolve(payload, path, plan, library):
    if not isinstance(payload, dict) or not isinstance(payload.get("decision"), dict):
        raise ValueError("invalid intent")
    chat = f.Chat(Intent(payload["decision"]), plan, partial(web.recommend, path),
                  partial(web.calculate, path, plan), partial(web._validate_foodie_menu, plan), library=library)
    return chat.respond(payload.get("context"))
