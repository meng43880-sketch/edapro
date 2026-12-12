import json
import unittest
from contextlib import closing
from pathlib import Path

from edapro import catalog, model


DEMO = Path(__file__).resolve().parents[1] / "data" / "demo.json"
AT = model.timestamp("2026-12-01T13:00:00+03:00")
WHERE = model.context("Москва", "zone", "demo-centre", "delivery")


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.database = self.enterContext(closing(catalog.connect(":memory:")))

    def compare(self, at=AT, demo=True, where=WHERE):
        return catalog.comparison(self.database, "yogurt-natural-800", where, at, 24, demo)

    def test_demo_import_is_idempotent_and_isolated(self):
        self.assertEqual(catalog.import_file(self.database, DEMO), {"kind": "demo", "products_added": 2, "offers_added": 5})
        self.assertEqual(catalog.import_file(self.database, DEMO), {"kind": "demo", "products_added": 0, "offers_added": 0})
        self.assertEqual(catalog.search(self.database, "йогурт"), [])
        items = catalog.search(self.database, "ЙОГУРТ", "demo")
        self.assertEqual([item["package"] for item in items], [
            {"count": 5, "amount_each": 80, "unit": "g"},
            {"count": 1, "amount_each": 800, "unit": "g"},
        ])
        self.assertEqual(len(catalog.offer_history(self.database, "yogurt-natural-800", "demo")), 4)

    def test_ranking_excludes_unconfirmed_price_other_context_and_conditional_promotion(self):
        catalog.import_file(self.database, DEMO)
        result = self.compare()
        self.assertEqual(result["lowest_price_retailers"], ["Магнит"])
        self.assertEqual([item["price_kopecks"] for item in result["comparable"]], [11999, 12990])
        self.assertEqual(result["comparable"][1]["promotion"]["price_kopecks"], 8990)
        self.assertEqual([item["reason"] for item in result["excluded"]], ["price_not_confirmed"])
        pickup = model.context("Москва", "zone", "demo-centre", "pickup")
        self.assertEqual(self.compare(where=pickup)["comparable"], [])
        with self.assertRaisesRegex(ValueError, "общий адрес или зону"):
            self.compare(where=model.context("Москва", "point", "1234", "store"))

    def test_stale_and_future_observations_are_excluded(self):
        catalog.import_file(self.database, DEMO)
        for when, reason in (("2026-12-03T09:00:00Z", "stale_observation"),
                             ("2026-11-30T09:00:00Z", "future_observation")):
            with self.subTest(when=when):
                result = self.compare(at=model.timestamp(when))
                self.assertEqual(result["lowest_price_retailers"], [])
                self.assertIn(reason, {item["reason"] for item in result["excluded"]})

    def test_new_out_of_stock_observation_supersedes_old_price(self):
        catalog.import_file(self.database, DEMO)
        stale = json.loads(DEMO.read_text(encoding="utf-8"))["offers"][1]
        updated = dict(stale, observed_at="2026-12-01T12:05:00+03:00", availability="out_of_stock")
        catalog.import_batch(self.database, {"version": 1, "kind": "demo", "products": [], "offers": [updated]})
        result = self.compare()
        self.assertEqual(result["lowest_price_retailers"], [])
        self.assertEqual([item["retailer"] for item in result["comparable"]], ["Пятёрочка"])
        self.assertIn("stock_not_confirmed", {item["reason"] for item in result["excluded"]})
        self.assertEqual(self.compare(at=model.timestamp("2026-12-01T12:01:00+03:00"))["lowest_price_retailers"], ["Магнит"])

    def test_equal_timestamps_with_different_prices_are_excluded(self):
        batch = json.loads(DEMO.read_text(encoding="utf-8"))
        batch["offers"].append(dict(batch["offers"][1], price_rub="25"))
        catalog.import_batch(self.database, batch)
        result = self.compare()
        self.assertEqual(result["lowest_price_retailers"], [])
        self.assertEqual([item["reason"] for item in result["excluded"]].count("conflicting_observations"), 2)

    def test_retailer_spelling_with_yo_does_not_create_a_competitor(self):
        batch = json.loads(DEMO.read_text(encoding="utf-8"))
        first = batch["offers"][0]
        batch["offers"] = [first, dict(first, retailer="Пятерочка", sku="OTHER-P800", price_rub=105)]
        catalog.import_batch(self.database, batch)
        result = self.compare()
        self.assertEqual(len(result["comparable"]), 1)
        self.assertEqual(result["lowest_price_retailers"], [])

    def test_archive_does_not_replace_manual_observation(self):
        batch = json.loads(DEMO.read_text(encoding="utf-8"))
        batch["kind"] = "manual"
        catalog.import_batch(self.database, batch)
        recent = dict(batch["offers"][1], observed_at="2026-12-01T12:05:00+03:00", price_rub="12")
        catalog.import_batch(self.database, {"version": 1, "kind": "archive", "products": [], "offers": [recent]})
        result = self.compare(demo=False)
        self.assertEqual(result["comparable"][0]["price_kopecks"], 11999)

    def test_bad_import_rolls_back_all_rows(self):
        batch = json.loads(DEMO.read_text(encoding="utf-8"))
        batch["offers"][1]["product_id"] = "unknown"
        with self.assertRaisesRegex(ValueError, "неизвестный код"):
            catalog.import_batch(self.database, batch)
        self.assertEqual(catalog.search(self.database, "йогурт", "demo"), [])
        self.assertEqual(catalog.offer_history(self.database, "yogurt-natural-800", "demo"), [])

    def test_only_exact_money_and_units(self):
        self.assertEqual(model.kopecks("24,03"), 2403)
        self.assertEqual(model.package("800 г"), model.package("0,8 кг"))
        self.assertNotEqual(model.package("5 × 80 г"), model.package("400г"))
        self.assertIsNone(model.package(None))
        for invalid in ("24,003", "-1", True):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                model.kopecks(invalid)
