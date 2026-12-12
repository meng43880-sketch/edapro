import json
import unittest
from unittest.mock import patch

from edapro import basket, cloud, showcase, web


class PublicMenuTest(unittest.TestCase):
    def setUp(self):
        rows = json.loads((web.DATA.parent / "pages" / "offers.json").read_text(encoding="utf8"))
        self.enterContext(patch.object(showcase, "products", return_value=rows))
        self.server = self.enterContext(web.app_server(0))
        self.profile = dict(stores=list(showcase.STORES), budget=5000, servings=2,
                            exclude_ingredients=[], max_minutes=180)

    def calculate(self, code, **changes):
        return web.calculate(self.server.database_path, self.server.plan,
                             dict(profile=self.profile, recipes={"dinner-1": code}, **changes))

    def test_all_stores_and_editorial_recipe(self):
        self.assertFalse(self.server.plan["pantry"])
        result = self.calculate("eda-20955")
        self.assertEqual(result["kind"], "public_catalog")
        cart = result["basket"]
        quotes = showcase.for_menu(result, self.profile["stores"])["estimates"]
        self.assertEqual(len(cart["retailers"]), len(showcase.STORES))
        for store, quote in zip(cart["retailers"], quotes):
            self.assertEqual(store["retailer"], quote["retailer"])
            self.assertEqual(store["goods_subtotal_kopecks"], quote["total_kopecks"])
        self.assertIn("ВкусВилл", cart["lowest_goods_subtotal_retailers"])
        self.assertEqual(result["personalization"]["status"], "ok")

    def test_spoons_and_stock(self):
        self.profile["stores"] = ["vkusvill"]
        result = self.calculate("eda-18506", pantry={"eggs": 2})
        rows = {i["name"]: i for i in result["basket"]["retailers"][0]["ingredients"]}
        self.assertEqual(rows["Яйца куриные"]["status"], "covered_by_pantry")
        self.assertEqual(rows["Пшеничная мука"]["unit"], "ст. л.")
        self.assertIsNone(rows["Пшеничная мука"]["cost_kopecks"])
        self.assertTrue(rows["Творог"]["packages"][0]["source"].startswith("https://"))
        self.assertEqual(result["personalization"]["status"], "no_prices")
        self.profile["exclude_ingredients"] = ["flour"]
        with self.assertRaises(ValueError):
            self.calculate("eda-18506")

    def test_empty_start_and_only_attributed_recipes(self):
        plan = self.server.plan
        self.assertEqual(set(plan["sources"]), {r["id"] for r in plan["recipes"]})
        for src in plan["sources"].values():
            self.assertTrue(src["image"].startswith("https://s1.eda.ru/"))
            self.assertIn(".rl0.ru/", src["thumbnail"])
        result = web.calculate(self.server.database_path, plan, {})
        self.assertEqual(result["basket"]["dinners"], [])
        self.assertFalse(any(s["ingredients"] for s in result["basket"]["retailers"]))
        self.assertEqual(result["kind"], "public_catalog")

    def test_unpriced_recipe_shows_partial_coverage(self):
        report = web.recommend(self.server.database_path, self.server.plan, self.profile)
        recipe = next(r for r in report["recipes"] if r["id"] == "eda-18506")
        self.assertIsNone(recipe["price_kopecks"])
        self.assertGreater(recipe["coverage"]["known"], 0)
        self.assertLess(recipe["coverage"]["known"], recipe["coverage"]["needed"])

    def test_catalog_only_menu_when_totals_are_missing(self):
        self.profile.update(max_minutes=35, budget=700, stores=["vkusvill"])
        reply = cloud.resolve({"decision": {"action":"menu", "count":1},
                               "context":{"profile":self.profile, "message":"Выбери блюдо"}},
                              self.server.database_path, self.server.plan, self.server.library)
        proposal = reply["proposal"]
        self.assertEqual(proposal["result"]["personalization"]["status"], "no_prices")
        self.assertIn(proposal["choices"]["recipes"]["dinner-1"], self.server.plan["sources"])

    def test_every_recipe_scales(self):
        plan = self.server.plan
        ingredients, recipes, _, _ = basket.normalized_plan(plan)
        for code in plan["sources"]:
            dishes, _ = basket.requirements(recipes, {"d": dict(recipe_id=code, portions=3)},
                                             ingredients=ingredients)
            self.assertTrue(dishes[0]["ingredients"])
