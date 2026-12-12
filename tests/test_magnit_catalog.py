import unittest

from edapro.magnit_catalog import discover_cards, parse_card


BUCKWHEAT = "https://magnit.ru/product/1000175641-krupa_grechnevaya_uvelka_ekstra_5pak_kh80g"
CHICKEN = "https://magnit.ru/product/5555552001-tushka-tsyplenkabroylera"


class MagnitCatalogTests(unittest.TestCase):
    def test_product_schema_and_scoped_public_promotions(self):
        html = """
            <script type="application/ld+json" id="product-scheme">
            {"@type":"Product","sku":"1000175641","name":"Крупа Увелка Гречневая ядрица Экстра 5пак*80г",
             "brand":"Увелка","weight":0.4,"image":["https://images-foodtech.magnit.ru/first.webp"],
             "offers":{"@type":"Offer","price":94.99,"priceCurrency":"RUB",
             "availability":"https://schema.org/InStock"}}
            </script>
            <div data-test-id="v-product-details-badges">
                <div data-test-id="v-label-content"><!----> Финальная цена <!----></div>
                <div data-test-id="v-label-content">Разные производители</div>
            </div>
            <span data-test-id="v-product-detail-price-old"><span>105,99&#8202;₽</span></span>
            <div data-test-id="v-product-detail-discount"><div data-test-id="v-label-content">-10%</div></div>
            <div data-test-id="v-label-content">+15% с Магнит Пэй</div>
        """
        card = parse_card(html, BUCKWHEAT)
        self.assertEqual(card, {
            "retailer": "Магнит",
            "sku": "1000175641",
            "name": "Крупа Увелка Гречневая ядрица Экстра 5пак*80г",
            "url": BUCKWHEAT,
            "package": {"count": 5, "amount_each": 80, "unit": "g"},
            "catalog_price_kopecks": 9499,
            "old_price_kopecks": 10599,
            "promotion_text": "Финальная цена · -10%",
            "catalog_availability": "in_stock",
            "brand": "Увелка",
            "image_url": "https://images-foodtech.magnit.ru/first.webp",
        })

    def test_weighted_current_price_refers_to_displayed_portion(self):
        html = """
            <script type="application/ld+json" id="product-scheme">
            {"@type":"Product","sku":"5555552001","name":"Тушка цыпленка-бройлера",
             "offers":{"price":620.97,"priceCurrency":"RUB"}}
            </script>
            <h1 data-test-id="v-product-details-name">Тушка цыпленка-бройлера <span>2.30кг</span></h1>
            <div data-test-id="v-product-detail-unit-weight"><span>269,99&#8202;₽/1кг</span></div>
            <button data-test-id="v-product-detail-add-to-basket-button">Добавить в корзину</button>
        """
        card = parse_card(html, CHICKEN)
        self.assertEqual(card["name"], "Тушка цыпленка-бройлера")
        self.assertEqual(card["catalog_price_kopecks"], 62097)
        self.assertEqual(card["catalog_unit"], "2,30 кг")
        self.assertIsNone(card["package"])
        self.assertNotIn("catalog_availability", card)

    def test_explicit_out_of_stock_and_barcode_are_kept(self):
        html = """
            <script type="application/ld+json" id="product-scheme">
            {"@type":"Product","sku":"1000175641","name":"Крупа 400г","gtin13":"0460123456789",
             "offers":{"availability":"https://schema.org/OutOfStock"}}
            </script>
            <button data-test-id="v-product-detail-add-to-basket-button">В корзину</button>
        """
        card = parse_card(html, BUCKWHEAT)
        self.assertEqual(card["catalog_availability"], "out_of_stock")
        self.assertEqual(card["barcode"], "0460123456789")
        self.assertIsNone(card["catalog_price_kopecks"])

    def test_product_markers_support_visible_fallback(self):
        html = """
            <h1 data-test-id="v-product-details-name">Крупа 400г</h1>
            <span data-test-id="v-product-details-parameters-list-item-name">Артикул</span>
            <span data-test-id="v-product-details-parameters-list-item-value">1000175641</span>
            <span data-test-id="v-product-detail-price-current">1&nbsp;049,99&#8202;₽</span>
            <button data-test-id="v-product-detail-add-to-basket-button">Нет в наличии</button>
        """
        card = parse_card(html, BUCKWHEAT)
        self.assertEqual(card["catalog_price_kopecks"], 104999)
        self.assertEqual(card["catalog_availability"], "out_of_stock")
        self.assertEqual(card["package"], {"count": 1, "amount_each": 400, "unit": "g"})
        self.assertNotIn("barcode", card)

    def test_mismatched_sku_does_not_import(self):
        html = '<script type="application/ld+json">{"@type":"Product","sku":"42","name":"Товар"}</script>'
        with self.assertRaisesRegex(ValueError, "запрошенным артикулом"):
            parse_card(html, BUCKWHEAT)

    def test_discovery_uses_unique_public_product_links_in_page_order(self):
        path = "/product/1000175641-krupa_grechnevaya_uvelka_ekstra_5pak_kh80g"
        html = f"""
            <a href="{path}">Крупа</a>
            <a href="{BUCKWHEAT}#image">Повтор ссылки</a>
            <a href="{path}/reviews">Отзывы</a>
            <a href="https://other.example/product/42-other">Другой сайт</a>
            <a href="/product/42-other?shopCode=1">Привязка к магазину</a>
            <a href="/catalog?page=2">Следующая страница</a>
            <a href="{CHICKEN}">Курица</a>
            <script>const link = "/product/42-hidden";</script>
        """
        self.assertEqual(discover_cards(html, "https://magnit.ru/catalog/64121-testmmbakaleya"),
                         [BUCKWHEAT, CHICKEN])
        self.assertEqual(discover_cards(html, "https://other.example/catalog"), [])
