import json
import unittest
from collections import Counter
from contextlib import closing
from fractions import Fraction
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from edapro import basket, catalog, web


def profile(**overrides):
    return {"stores": ["pyaterochka", "magnit"], "budget": 1500, "servings": 2,
            "exclude_ingredients": [], "max_minutes": 45, **overrides}


class WebMenuTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.database = Path(directory) / "menu.sqlite3"
        with closing(catalog.connect(self.database)) as database:
            catalog.import_file(database, web.DATA / "basket-demo.json")
        self.plan = basket.read_plan(web.DATA / "basket-plan.json")

    def calculate(self, **choices):
        return web.calculate(self.database, self.plan, choices)

    def test_all_demo_recipes_have_steps_time_and_photo(self):
        result = self.calculate(replacement={"dinner_id": "dinner-3", "recipe_id": "rice-with-lentils"})
        dinners = result["basket"]["dinners"] + result["replacement"]["basket"]["dinners"]
        self.assertEqual({dinner["recipe_id"] for dinner in dinners},
                         {"chicken-rice", "fried-rice", "chicken-omelette", "rice-with-lentils"})
        for dinner in dinners:
            with self.subTest(recipe=dinner["recipe_id"]):
                self.assertGreater(dinner["cooking"]["minutes"], 0)
                self.assertGreaterEqual(len(dinner["cooking"]["steps"]), 3)
                self.assertTrue((web.STATIC / f'{dinner["recipe_id"]}.webp').is_file())

    def test_scaled_recipe_quantities_match_basket_before_pantry(self):
        result = self.calculate(
            portions={"dinner-3": 3},
            pantry={"oil": "12.125"},
            replacement={"dinner_id": "dinner-3", "recipe_id": "rice-with-lentils"},
        )
        original, changed = result["basket"], result["replacement"]["basket"]
        for report, expected_oil in ((original, "45/2"), (changed, 30)):
            dinner = report["dinners"][2]
            with self.subTest(recipe=dinner["recipe_id"]):
                self.assertEqual(dinner["portions"], 3)
                self.assertEqual(next(row["amount"] for row in dinner["ingredients"] if row["id"] == "oil"),
                                 expected_oil)
                demand = Counter()
                for item in report["dinners"]:
                    for row in item["ingredients"]:
                        demand[row["id"]] += Fraction(row["amount"])
                retailer = report["retailers"][0]
                self.assertEqual({row["id"]: Fraction(row["required"]) for row in retailer["ingredients"]}, demand)
                oil = next(row for row in retailer["ingredients"] if row["id"] == "oil")
                self.assertEqual(oil["pantry"], "97/8")
        self.assertNotIn("lentils", {row["id"] for row in original["dinners"][2]["ingredients"]})
        self.assertNotIn("eggs", {row["id"] for row in changed["dinners"][2]["ingredients"]})

    def test_recalculation_rejects_saved_values_incompatible_with_plan(self):
        invalid = (
            {"portions": {"other": 2}},
            {"portions": {"dinner-1": True}},
            {"pantry": {"eggs": "1.5"}},
            {"replacement": {"dinner_id": "dinner-1", "recipe_id": "rice-with-lentils"}},
        )
        for choices in invalid:
            with self.subTest(choices=choices), self.assertRaises(ValueError):
                self.calculate(**choices)

    def test_recommendations_fit_whole_menu_budget_with_shared_stock_and_packs(self):
        recipe_ids = {"chicken-rice", "fried-rice", "chicken-omelette", "rice-with-lentils"}
        plan = {
            **self.plan,
            "recipes": [item for item in self.plan["recipes"] if item["id"] in recipe_ids],
            "dinners": [
                {**dinner, "alternatives": [recipe for recipe in dinner["alternatives"] if recipe in recipe_ids]}
                for dinner in self.plan["dinners"]
            ],
        }
        settings = profile(servings=3)
        stock = {"rice": 0, "eggs": 0, "oil": 100}

        def recommend(settings):
            return web.recommend(self.database, plan, {**settings, "pantry": stock})

        result = recommend(settings)
        choices = result["selected_recipes"]
        self.assertEqual(len(set(choices.values())), 3)
        self.assertNotEqual(result["total_kopecks"], sum(card["price_kopecks"] for card in result["recipes"]
                                                         if card["selected"]))
        menu = self.calculate(profile=settings, recipes=choices, pantry=stock)
        self.assertEqual(menu["personalization"]["total_kopecks"], result["total_kopecks"])
        self.assertEqual({dinner["portions"] for dinner in menu["basket"]["dinners"]}, {3})
        for retailer in menu["basket"]["retailers"]:
            oil = next(item for item in retailer["ingredients"] if item["id"] == "oil")
            self.assertEqual(oil["pantry"], 100)

        exact = recommend({**settings, "budget": f'{result["total_kopecks"] / 100:.2f}'})
        self.assertEqual(exact["selected_recipes"], choices)
        lower = recommend({**settings, "budget": f'{(result["total_kopecks"] - 1) / 100:.2f}'})
        self.assertLess(len(lower["selected_recipes"]), 3)
        self.assertLessEqual(lower["total_kopecks"], lower["budget_kopecks"])

    def test_empty_and_over_budget_recommendations_are_distinct(self):
        empty = web.recommend(self.database, self.plan, profile(max_minutes=1, exclude_ingredients=["eggs"]))
        self.assertEqual((empty["status"], empty["recipes"], empty["selected_recipes"], empty["total_kopecks"]),
                         ("no_matches", [], {}, None))
        too_expensive = web.recommend(self.database, self.plan,
                                     profile(budget=0, servings=100, stores=["magnit"]))
        self.assertEqual(too_expensive["status"], "over_budget")
        self.assertEqual(len(too_expensive["selected_recipes"]), 1)
        self.assertGreater(too_expensive["total_kopecks"], 0)
        self.assertEqual(too_expensive["retailer"], "Магнит")

        plan = {**self.plan, "ingredients": [{**item, "products": []} for item in self.plan["ingredients"]],
                "pantry": []}
        no_prices = web.recommend(self.database, plan, profile())
        self.assertEqual(no_prices["status"], "no_prices")
        self.assertTrue(no_prices["recipes"])
        self.assertEqual(no_prices["selected_recipes"], {})
        self.assertIsNone(no_prices["total_kopecks"])

    def test_replacement_and_restoration_use_same_profile(self):
        settings = profile(stores=["magnit"], servings=3, exclude_ingredients=["eggs"], max_minutes=35)
        selected = {"dinner-2": "chicken-rice"}
        replacement = {"dinner_id": "dinner-2", "recipe_id": "rice-with-lentils"}
        request = {"profile": settings, "recipes": selected, "portions": {"dinner-2": 4},
                   "replacement": replacement}
        saved = self.calculate(**request)
        self.assertEqual(self.calculate(**json.loads(json.dumps(request))), saved)
        changed = saved["replacement"]["basket"]
        self.assertEqual([row["retailer"] for row in changed["retailers"]], ["Магнит"])
        self.assertEqual([(dish["recipe_id"], dish["portions"]) for dish in changed["dinners"]],
                         [("rice-with-lentils", 4)])
        self.assertEqual(saved["personalization"]["total_kopecks"], changed["retailers"][0]["goods_subtotal_kopecks"])
        invalid = (
            {"profile": {**settings, "max_minutes": 30}},
            {"replacement": {**replacement, "recipe_id": "fried-rice"}},
            {"recipes": {**selected, "dinner-3": "rice-with-lentils"}},
            {"recipes": {**selected, "dinner-3": "chicken-rice"}},
            {"recipes": {"dinner-2": "fried-rice"}, "replacement": None},
            {"recipes": {}},
        )
        for overrides in invalid:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.calculate(**{**request, **overrides})

    def test_recommendations_reject_invalid_profiles(self):
        invalid = ({"stores": []}, {"stores": ["magnit", "magnit"]}, {"stores": [[]]}, {"budget": -1},
                   {"budget": 10.005}, {"servings": 0}, {"servings": True}, {"max_minutes": 2.5},
                   {"exclude_ingredients": ["unknown"]}, {"max_minutes": 1, "pantry": {"rice": -1}})
        for overrides in invalid:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                web.recommend(self.database, self.plan, profile(**overrides))

    def test_http_recommendation_applies_to_actual_menu(self):
        server = self.enterContext(web.MenuServer(0, self.database, self.plan))
        thread = Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        connection = HTTPConnection(web.HOST, server.server_port, timeout=5)
        self.addCleanup(connection.close)

        def post(path, body, status=200):
            connection.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
            response = connection.getresponse()
            self.assertEqual(response.status, status)
            return json.loads(response.read())

        settings = profile(stores=["pyaterochka"], servings=3, exclude_ingredients=["eggs", "chicken"], max_minutes=35)
        recommendation = post("/api/recommendations", settings)
        self.assertEqual(recommendation["status"], "ok")
        body = {"profile": settings, "recipes": recommendation["selected_recipes"]}
        applied = post("/api/menu", body)["result"]
        self.assertEqual(applied["personalization"]["total_kopecks"], recommendation["total_kopecks"])
        self.assertEqual([item["retailer"] for item in applied["basket"]["retailers"]], ["Пятёрочка"])
        for item in applied["basket"]["dinners"]:
            self.assertEqual(item["portions"], 3)
            self.assertLessEqual(item["cooking"]["minutes"], 35)
            self.assertTrue({"eggs", "chicken"}.isdisjoint(row["id"] for row in item["ingredients"]))
        post("/api/menu", {**body, "recipes": {"dinner-1": "fried-rice"}}, status=400)
