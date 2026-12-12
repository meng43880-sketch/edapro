import json
import unittest
from contextlib import closing
from pathlib import Path

from edapro import basket, catalog, model


DATA = Path(__file__).resolve().parents[1] / "data"
AT = model.timestamp("2026-12-01T13:00:00+03:00")
WHERE = model.context("Москва", "zone", "demo-centre", "delivery")
RETAILERS = ("Пятёрочка", "Магнит")
REPLACEMENT = ("dinner-3", "rice-with-lentils")


def ingredient_row(store, ingredient_id):
    return next(row for row in store["ingredients"] if row["id"] == ingredient_id)


class BasketTests(unittest.TestCase):
    def setUp(self):
        self.database = self.enterContext(closing(catalog.connect(":memory:")))
        self.plan = basket.read_plan(DATA / "basket-plan.json")
        self.observations = json.loads((DATA / "basket-demo.json").read_text(encoding="utf-8"))
        catalog.import_batch(self.database, self.observations)

    def calculate(self, *, plan=None, where=WHERE, at=AT, demo=True, retailers=RETAILERS, replacement=None):
        return basket.calculate(self.database, self.plan if plan is None else plan,
                                retailers, where, at, demo=demo, replacement=replacement)

    def update_catalog(self, *, offers=(), products=(), kind="demo"):
        catalog.import_batch(self.database, {"version": 1, "kind": kind,
                                             "products": list(products), "offers": list(offers)})

    def test_three_dinners_choose_cost_then_surplus_by_retailer(self):
        result = self.calculate()
        report = result["basket"]
        self.assertEqual([row["portions"] for row in report["dinners"]], [2, 2, 2])
        self.assertFalse(result["delivery_verified"])
        self.assertFalse(result["goods_subtotal_includes_delivery"])
        self.assertEqual(report["lowest_goods_subtotal_retailers"], ["Магнит"])
        first, second = report["retailers"]
        self.assertEqual([store["goods_subtotal_kopecks"] for store in (first, second)], [65875, 62894])
        chicken = ingredient_row(first, "chicken")
        self.assertEqual((chicken["required"], chicken["to_buy"], chicken["leftover"]), (600, 600, 50))
        self.assertEqual([(p["amount_per_package"], p["count"]) for p in chicken["packages"]], [(250, 1), (400, 1)])
        self.assertEqual(ingredient_row(second, "chicken")["purchased"], 700)
        self.assertEqual(ingredient_row(first, "eggs")["purchased"], 6)
        rice = ingredient_row(first, "rice")
        self.assertEqual((rice["required"], rice["pantry_used"], rice["to_buy"], rice["purchased"]), (320, 40, 280, 450))

    def test_replacement_reuses_original_pantry_and_recalculates_both_stores(self):
        result = self.calculate(replacement=REPLACEMENT)
        replacement = result["replacement"]
        self.assertEqual(replacement["basket"]["dinners"][2]["recipe_id"], "rice-with-lentils")
        first, second = replacement["basket"]["retailers"]
        self.assertEqual([store["goods_subtotal_kopecks"] for store in (first, second)], [60285, 58994])
        self.assertEqual([row["delta_kopecks"] for row in replacement["goods_subtotal_delta_kopecks"]], [-5590, -3900])
        eggs = ingredient_row(first, "eggs")
        self.assertEqual((eggs["required"], eggs["pantry_used"], eggs["packages"], eggs["status"]),
                         (2, 2, [], "covered_by_pantry"))
        self.assertEqual(ingredient_row(first, "rice")["purchased"], 800)

    def rice_plan(self):
        rice = next(item for item in self.plan["ingredients"] if item["id"] == "rice")
        return {
            "version": 1, "ingredients": [rice],
            "recipes": [{"id": "test", "name": "Рис", "portions": 3,
                         "ingredients": [{"ingredient": "rice", "amount": 1, "unit": "g"}]}],
            "dinners": [{"id": name, "recipe": "test", "portions": 1} for name in ("one", "two")],
            "pantry": [{"ingredient": "rice", "amount": "0.1", "unit": "g"}],
        }

    def test_aggregation_keeps_fractional_quantities_and_charges_whole_pack(self):
        result = self.calculate(plan=self.rice_plan())
        rice = ingredient_row(result["basket"]["retailers"][0], "rice")
        self.assertEqual((rice["required"], rice["pantry_used"], rice["to_buy"], rice["purchased"], rice["leftover"]),
                         ("2/3", "1/10", "17/30", 450, "13483/30"))

    def test_partial_replacement_shows_confirmed_subtotal_without_rank_or_invented_delta(self):
        lentils = next(row for row in self.observations["offers"] if row["sku"] == "DEMO-B-M-LENTILS-450")
        self.update_catalog(offers=[dict(lentils, observed_at="2026-12-01T12:10:00+03:00", availability="out_of_stock")])
        result = self.calculate(replacement=REPLACEMENT)
        self.assertEqual(result["basket"]["status"], "compared")
        replacement = result["replacement"]
        report = replacement["basket"]
        self.assertEqual(report["status"], "insufficient_complete_retailers")
        self.assertEqual(report["lowest_goods_subtotal_retailers"], [])
        self.assertEqual(replacement["goods_subtotal_delta_kopecks"], [{"retailer": "Пятёрочка", "delta_kopecks": -5590}])
        store = report["retailers"][1]
        self.assertEqual(store["status"], "incomplete")
        self.assertIsNone(store["goods_subtotal_kopecks"])
        self.assertEqual(store["known_subtotal_kopecks"], 49195)
        self.assertEqual(ingredient_row(store, "lentils")["unknowns"][0]["reason"], "stock_not_confirmed")

    def test_price_age_context_and_scope_follow_catalog_rules(self):
        cases = (
            ({"demo": False}, "product_unknown"),
            ({"at": model.timestamp("2026-12-03T13:00:00+03:00")}, "stale_observation"),
            ({"where": model.context("Москва", "zone", "another-zone", "delivery")}, "observation_missing_in_context"),
            ({"where": model.context("Москва", "zone", "demo-centre", "pickup")}, "observation_missing_in_context"),
        )
        for arguments, reason in cases:
            with self.subTest(arguments=arguments):
                report = self.calculate(**arguments)["basket"]
                self.assertEqual(report["lowest_goods_subtotal_retailers"], [])
                rice = ingredient_row(report["retailers"][0], "rice")
                self.assertEqual({item["reason"] for item in rice["unknowns"]}, {reason})
        chicken = next(row for row in self.observations["offers"] if row["sku"] == "DEMO-B-P-CHICKEN-250")
        self.update_catalog(offers=[dict(chicken, observed_at="2026-12-01T12:10:00+03:00",
                                         price_rub=1, price_status="catalog")])
        store = self.calculate()["basket"]["retailers"][0]
        self.assertEqual(ingredient_row(store, "chicken")["packages"][0]["amount_per_package"], 700)
        self.assertEqual(ingredient_row(store, "chicken")["unknowns"][0]["reason"], "price_not_confirmed")

    def test_incompatible_or_unknown_packages_are_never_converted_or_priced(self):
        plan = self.rice_plan()
        plan["ingredients"][0]["products"] = ["basket-eggs-6", "unpacked-rice", "missing-rice"]
        self.update_catalog(products=[{"id": "unpacked-rice", "name": "Рис россыпью", "package": None}])
        report = self.calculate(plan=plan)["basket"]
        self.assertEqual(report["lowest_goods_subtotal_retailers"], [])
        rice = ingredient_row(report["retailers"][0], "rice")
        self.assertEqual(rice["status"], "unknown")
        self.assertIsNone(rice["leftover"])
        self.assertEqual([item["reason"] for item in rice["unknowns"]],
                         ["incompatible_package_unit", "package_unknown", "product_unknown"])

    def test_rejects_duplicate_resources_wrong_units_bad_portions_and_unlisted_replacement(self):
        self.plan["ingredients"][1]["products"].append("BASKET-CHICKEN-250")
        with self.assertRaisesRegex(ValueError, "уже указан для ингредиента"):
            self.calculate()
        plan = self.rice_plan()
        plan["pantry"].append(dict(plan["pantry"][0], ingredient=" RICE "))
        with self.assertRaisesRegex(ValueError, "повторяется код"):
            self.calculate(plan=plan)
        plan["pantry"].pop()
        plan["pantry"][0]["unit"] = "ml"
        with self.assertRaisesRegex(ValueError, "должна быть g"):
            self.calculate(plan=plan)
        plan["dinners"][0]["portions"] = True
        with self.assertRaisesRegex(ValueError, "порции"):
            self.calculate(plan=plan)
        with self.assertRaisesRegex(ValueError, "две разные"):
            self.calculate(plan=self.rice_plan(), retailers=("Пятёрочка", "Пятерочка"))
        with self.assertRaisesRegex(ValueError, "среди разрешённых"):
            self.calculate(plan=self.rice_plan(), replacement=("one", "test"))

    def test_large_multi_size_search_fails_with_explicit_limit(self):
        plan = self.rice_plan()
        plan["recipes"][0]["portions"] = 1
        plan["recipes"][0]["ingredients"][0]["amount"] = 100_001
        plan["ingredients"][0]["products"].append("basket-rice-451")
        reference = next(row for row in self.observations["offers"] if row["sku"] == "DEMO-B-P-RICE-450")
        self.update_catalog(
            products=[{"id": "basket-rice-451", "name": "Рис", "package": "451 г"}],
            offers=[dict(reference, product_id="basket-rice-451", sku="DEMO-B-P-RICE-451")],
        )
        with self.assertRaisesRegex(ValueError, "подбор упаковок слишком велик"):
            self.calculate(plan=plan)
