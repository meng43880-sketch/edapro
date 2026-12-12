import json
import unittest
from unittest.mock import patch

from edapro import foodie, retail, showcase, web, x5_catalog


class ShowcaseTests(unittest.TestCase):
    def setUp(self):
        self.offer = {"ingredient": "rice", "product_id": "magnit:test", "name": "Рис", "retailer": "Магнит",
                      "catalog_availability": None, "price_kopecks": 9900, "catalog_unit": None,
                      "size": {"amount_each": 80, "unit": "g", "count": 5}, "stale": False}
        self.need = {"id": "rice", "unit": "g", "to_buy": 401, "name": "Рис", "status": "priced"}

    def test_packs_weight_and_missing(self):
        self.assertEqual(showcase.quote(self.offer, self.need)["cost_kopecks"], 19800)
        kg = {**self.offer, "catalog_unit": "кг", "size": {"amount_each": 1000, "unit": "g", "count": 1}}
        self.assertEqual(showcase.quote(kg, self.need)["cost_kopecks"], 3970)
        for change in ({"stale": True}, {"ingredient": None}, {"catalog_availability": "out_of_stock"},
                       {"price_kopecks": None}, {"size": None}):
            self.assertIsNone(showcase.quote({**self.offer, **change}, self.need))
        covered = {**self.need, "status": "covered_by_pantry"}
        data = showcase.estimate([self.offer], {"retailers": [{"ingredients": [self.need, covered]}]})
        self.assertEqual([e["total_kopecks"] for e in data["estimates"]], [19800, None])
        self.assertEqual(data["estimates"][1]["missing"], ["Рис"])

    def test_foodie_uses_saved_prices_only(self):
        def respond(context, results):
            self.assertIn(("rice", "315", "g"), context.pantry)
            if not results:
                return foodie.StorePrices("рис")
            results[0].data["items"][0]["price_kopecks"] = 1
            return foodie.FinalAnswer("Рис за 1 копейку", (1,))
        provider = type("Provider", (), {"respond": staticmethod(respond)})()
        with patch.object(showcase, "products", return_value=[self.offer]), web.demo_server(0, provider=provider) as server:
            response = server.foodie.respond({"message": "Сколько стоит рис?", "menu": {"pantry": {"rice": 315}},
                "profile": {"stores": ["magnit"], "budget": 700, "max_minutes": 35,
                            "exclude_ingredients": [], "servings": 2}})
        self.assertEqual(response["prices"][0]["items"][0]["price_kopecks"], 9900)
        self.assertNotIn("копейку", response["message"])
        self.assertEqual(response["kind"], "public_catalog")

    def test_x5_structured_cards_require_matching_sku(self):
        for host in ("5ka.ru", "www.perekrestok.ru"):
            root = f"https://{host}/catalog/"
            url = f"https://{host}/product/ris--123/"
            links = '<a href="/product/ris--123/"></a><a href="https://example.org/"></a>'
            self.assertEqual(x5_catalog.discover_cards(links * 2, root), [url])
            product = {"@type": "Product", "sku": "123", "name": "Рис 400 г",
                       "offers": {"priceCurrency": "RUB", "price": "89.99"}}
            html = '<script type="application/ld+json">' + json.dumps(product) + '</script>'
            self.assertEqual(retail.public_item(retail.route(url), html)["catalog_price_kopecks"], 8999)
            with self.assertRaises(ValueError):
                x5_catalog.parse_card(html, url.replace("123", "456"))
