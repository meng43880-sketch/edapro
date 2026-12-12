import gzip
import io
import unittest
from contextlib import closing
from email.message import Message
from unittest.mock import patch

from edapro import catalog, retail, vkusvill


ARTICLE = "1000175641"
CARD = "https://magnit.ru/product/1000175641-krupa_grechnevaya_uvelka_ekstra_5pak_kh80g"
CATEGORY = "https://magnit.ru/catalog/64121-testmmbakaleya"
ROBOTS = "https://magnit.ru/robots.txt"
X5_CARD = "https://5ka.ru/product/grechka-uvelka-ekstra-5kh80g--3603166/"


def response(body="", status=200, content_type="text/html; charset=UTF-8", location=None):
    headers = Message()
    headers["Content-Type"] = content_type
    if location:
        headers["Location"] = location
    return status, headers, body.encode("utf-8")


def item(url=CARD, **changes):
    address = retail.route(url)
    return {
        "retailer": address.source.retailer, "sku": address.sku, "url": url,
        "name": "Крупа гречневая Увелка", "package": {"amount_each": 80, "count": 5, "unit": "g"},
        "catalog_price_kopecks": 11999, "old_price_kopecks": 15499, "catalog_availability": "in_stock",
        "promotion_text": "Цена по карте", "brand": "Увелка", **changes,
    }


class RetailImportTests(unittest.TestCase):
    def setUp(self):
        self.database = self.enterContext(closing(catalog.connect(":memory:")))
        self.enterContext(patch("edapro.retail.HOST_INTERVAL", 0))

    def test_repeated_fetch_updates_history_and_deduplicates_input(self):
        with (patch("edapro.retail.bounded_request", side_effect=[
            response("User-agent: *", content_type="text/plain"), response(),
            response("User-agent: *", content_type="text/plain"), response(),
        ]) as request,
              patch("edapro.magnit_catalog.parse_card",
                    side_effect=[item(), item(catalog_price_kopecks=None, catalog_availability="out_of_stock")]),
              patch("edapro.retail.timestamp", side_effect=["2026-12-10T12:00:00+00:00", "2026-12-11T12:00:00+00:00"])):
            first = retail.fetch(self.database, [{"url": CARD}, {"url": CARD}], 1)
            second = retail.fetch(self.database, [{"url": CARD}], 1)
        self.assertEqual((first["products_added"], first["offers_added"]), (1, 1))
        self.assertTrue(first["sources"][1]["duplicate_request"])
        self.assertEqual((second["products_added"], second["offers_added"]), (0, 1))
        self.assertEqual(request.call_count, 4)
        product, = catalog.search(self.database, "Увелка", "public_catalog")
        self.assertEqual(product["package"], {"amount_each": 80, "count": 5, "unit": "g"})
        self.assertEqual(product["id"], f"magnit:{ARTICLE}")
        latest, original = catalog.offer_history(self.database, product["id"], "public_catalog")
        self.assertEqual((original["price_status"], original["price_kopecks"], original["old_price_kopecks"]),
                         ("catalog", 11999, 15499))
        self.assertEqual(original["promotion_text"], "Цена по карте")
        self.assertEqual(original["availability"], "unknown")
        self.assertTrue(all(part is None for part in original["context"].values()))
        self.assertEqual((latest["price_status"], latest["price_kopecks"], latest["catalog_availability"]),
                         ("unknown", None, "out_of_stock"))
        self.assertEqual(catalog.offer_history(self.database, product["id"]), [])
        self.assertEqual(catalog.offer_history(self.database, product["id"], "demo"), [])

    def test_blocked_source_keeps_another_source_and_does_not_try_alias(self):
        mcp_item = vkusvill.catalog_item({"id": ARTICLE, "name": "Крупа Увелка", "price": {"current": 115}},
                                         "2026-12-11T12:00:00+00:00")
        entries = [
            {"url": X5_CARD},
            {"url": X5_CARD.replace("5ka.ru", "www.5ka.ru")},
            {"url": CARD},
            {"provider": "vkusvill", "query": "Увелка"},
            {"provider": "vkusvill", "query": "Увелка"},
        ]
        with (patch("edapro.retail.bounded_request", side_effect=[
                  response(status=403), response(content_type="text/plain"), response(),
              ]) as request, patch("edapro.magnit_catalog.parse_card", return_value=item()),
              patch("edapro.vkusvill.public_search", return_value=[mcp_item, mcp_item]) as mcp):
            result = retail.fetch(self.database, entries, 3)
        self.assertEqual(request.call_count, 3)
        mcp.assert_called_once_with("Увелка", limit=3)
        self.assertEqual([src["status"] for src in result["sources"]], ["blocked", "blocked", "ok", "ok", "ok"])
        self.assertEqual(result["offers_added"], 2)
        self.assertEqual(result["products_added"], 2)
        self.assertEqual([product["id"] for product in catalog.search(self.database, ARTICLE, "public_catalog")],
                         [f"magnit:{ARTICLE}", f"vkusvill:{ARTICLE}"])

    def test_category_follows_only_one_page_and_limits_cards(self):
        entry = {"url": CATEGORY}
        anchors = f'<a href="{CARD}">Товар</a><a href="{CARD}">Копия</a>'
        anchors += '<a href="/product/11-tovar">Следующий товар</a><a href="/catalog/1-food">Категория</a>'
        with (patch("edapro.retail.bounded_request", side_effect=[
                  response(content_type="text/plain"), response(anchors), response(),
              ]) as request, patch("edapro.magnit_catalog.parse_card", return_value=item())):
            result = retail.fetch(self.database, [entry], 1)
        self.assertEqual(result["sources"][0]["status"], "ok")
        self.assertEqual(result["sources"][0]["cards"][0]["product_ids"], [f"magnit:{ARTICLE}"])
        self.assertEqual([call.args[0] for call in request.call_args_list], [ROBOTS, CATEGORY, CARD])

    def test_disallowed_robots_does_not_fetch_card(self):
        rules = "User-agent: *\nAllow: /product/\nDisallow: /product/*--blocked$\nDisallow: /product/100017*"
        with patch("edapro.retail.bounded_request", return_value=response(rules, content_type="text/plain")) as request:
            result = retail.fetch(self.database, [{"url": CARD}], 1)
        request.assert_called_once_with(ROBOTS, retail.MAX_RULES)
        self.assertEqual(result["sources"][0]["status"], "robots_denied")

    def test_missing_adapter_has_its_own_status(self):
        for url in (X5_CARD, "https://5ka.ru/catalog"):
            with (self.subTest(url=url),
                  patch("edapro.retail.bounded_request", side_effect=[response(content_type="text/plain"), response()]),
                  patch("edapro.retail.import_module", side_effect=ModuleNotFoundError(name="edapro.x5_catalog"))):
                result = retail.fetch(self.database, [{"url": url}], 1)
            self.assertEqual(result["sources"][0]["status"], "adapter_unavailable")
            self.assertEqual(result["offers_added"], 0)
        source = retail.route(X5_CARD).source
        with (patch("edapro.retail.import_module", side_effect=ModuleNotFoundError(name="dependency")),
              self.assertRaises(ModuleNotFoundError) as raised):
            retail.load_adapter(source)
        self.assertEqual(raised.exception.name, "dependency")

    def test_redirects_cannot_leave_the_approved_card(self):
        redirects = ("https://example.org/product/1-here", "http://magnit.ru/product/1-here",
                     "https://magnit.ru/product/002-different", f"{CARD}?city=example")
        for location in redirects:
            with (self.subTest(location=location),
                  patch("edapro.retail.bounded_request", side_effect=[
                      response(content_type="text/plain"), response(status=302, location=location),
                  ]) as request):
                result = retail.fetch(self.database, [{"url": CARD}], 1)
                self.assertEqual(request.call_count, 2)
                self.assertEqual(result["sources"][0]["status"], "redirect_denied")

    def test_manifest_url_is_checked_before_network(self):
        urls = ["https://magnit.ru@other.example/product/1-example", "https://magnit.ru:443/catalog",
                "https://magnit.ru/api/product", f"{CATEGORY}?pageNumber=2", f"{CARD}#city",
                "https://magnit.ru/catalog/../product/1-example", "http://magnit.ru/catalog"]
        with patch("edapro.retail.bounded_request") as request:
            result = retail.fetch(self.database, [{"url": url} for url in urls], 1)
        request.assert_not_called()
        self.assertEqual({source["status"] for source in result["sources"]}, {"invalid_url"})

    def test_gzip_response_respects_expanded_limit(self):
        encoded = gzip.compress(b"x" * 1000)
        headers = Message()
        headers["Content-Encoding"] = "gzip"
        with patch("edapro.retail.build_opener") as opener:
            wire = io.BytesIO(encoded)
            wire.headers = headers
            wire.status = 200
            opener.return_value.open.return_value = wire
            with self.assertRaisesRegex(retail.FetchError, "распакованный"):
                retail.request_once(CARD, 100)

    def test_mcp_keeps_discount_and_exact_catalog_weight(self):
        value = vkusvill.decode_json(
            '{"id":54124,"name":"Увелка Экстра 5х80 г","price":'
            '{"current":115,"old":135,"discount_info":"По карте лояльности"},'
            '"weight":{"unit":"кг","value":0.40000000000000002}}'
        )
        normalized = vkusvill.catalog_item(value, "2026-12-11T12:00:00+00:00")
        self.assertEqual((normalized["catalog_price_kopecks"], normalized["old_price_kopecks"]), (11500, 13500))
        self.assertEqual(normalized["promotion_text"], "По карте лояльности")
        self.assertEqual(normalized["catalog_weight"], {"count": 1, "amount_each": 400, "unit": "g"})
        self.assertIsNone(normalized["package"])
