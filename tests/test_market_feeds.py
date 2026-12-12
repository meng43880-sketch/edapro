import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from edapro import catalog, market_feeds, retail, showcase


PAIR = "https://shopoclick.ru/sravnenie/perekrestok-lenta"
ROW = """в Москве. Цены на 12.12.2026.
<div class="bk-r"><span class="bk-n"><a href="/items/produkty/test/sc-eggs">Яйца 10 шт.</a></span>
<span class="bk-p w" data-l="Лента">78,95&nbsp;₽</span>
<span class="bk-p" data-l="Перекрёсток">99,01&nbsp;₽</span>
<span class="bk-p" data-l="Ашан">1&nbsp;₽</span></div>"""


class FeedTests(unittest.TestCase):
    def test_comparison_column_and_identity(self):
        route = retail.route(PAIR)
        rows = market_feeds.parse(route, ROW)
        self.assertEqual(set(rows), {"lenta", "perekrestok"})
        self.assertEqual(rows["lenta"][0]["catalog_price_kopecks"], 7895)
        self.assertEqual(rows["perekrestok"][0]["catalog_price_kopecks"], 9901)
        for token in ("в Москве", "12.12.2026"):
            with self.assertRaises(ValueError):
                market_feeds.parse(route, ROW.replace(token, ""))

    def test_duplicate_and_source_date(self):
        with TemporaryDirectory() as tmp, patch.object(retail.Fetcher, "document", return_value=(retail.route(PAIR), ROW)):
            db = Path(tmp) / "feeds.db"
            with closing(catalog.connect(db)) as conn:
                report = retail.fetch(conn, [{"url": PAIR}] * 2, 1)
                self.assertEqual(report["offers_added"], 2)
                self.assertFalse(catalog.search(conn, "яйца", "real"))
            self.assertTrue(all(r["stale"] for r in showcase.products(db, datetime.fromisoformat("2026-12-13T00:01:00+03:00"))))

    def test_svetofor_store_weight_unit(self):
        route = retail.route("https://msk-dom.svetoforonline.ru/bakaleya-i-drugie-produkti/")
        html = 'Москва Домодедовская<div itid="45"><span>72.90 руб./кг.</span><a href="/a.htm">Лук</a></div>'
        row = market_feeds.parse(route, html)["svetofor"][0]
        self.assertEqual((row["sku"], row["catalog_unit"], row["catalog_price_kopecks"]), ("45", "кг", 7290))
        with self.assertRaises(ValueError):
            market_feeds.parse(route, html.replace("Москва", "Казань"))

    def test_okey_expired_offer_stays_out_of_basket(self):
        route = retail.route("https://mos.proshoper.ru/actions/okej/")
        html = """Москва Окей Гипермаркет с 25 июня по 1 июля 2026
        <article id="id_product_88"><span class="product__price-new">110<span class="coins">09</span></span>
        <div class="product__name">Молоко 1 л</div></article>"""
        row = market_feeds.parse(route, html)["okey"][0]
        self.assertEqual((row["valid_from"], row["valid_until"]), ("2026-06-25", "2026-07-01"))
        row["observed_at"] = "2026-07-02T08:10:00+00:00"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            with closing(catalog.connect(path)) as db:
                catalog.save_public(db, [row], "okey")
            offer, = showcase.products(path, datetime.fromisoformat("2026-07-02T08:12:00+00:00"))
            self.assertTrue(offer["stale"])
            self.assertEqual(offer["price_kopecks"], 11009)
            self.assertEqual(showcase.search([offer], "окей"), [offer])
