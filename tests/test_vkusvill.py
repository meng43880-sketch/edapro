import io
import json
import unittest
from contextlib import closing
from email.message import Message
from unittest.mock import patch

from edapro import catalog, vkusvill


MODERN = """{
    "ok":true,
    "data":{
      "meta":{"personalized":false},
      "items":[{
        "id":29566,"name":"Йогурт высокобелковый 2,1%, 125&nbsp;г",
        "price":{"current":78,"currency":"RUB","old":null,"discount_percent":null},
        "unit":"шт","weight":{"value":0.125,"unit":"кг"},
        "url":"https://vkusvill.ru/goods/yogurt-vysokobelkovyy-2-29566/"
      }]
    }
}"""


def response(body, content_type="application/json", session=None):
    stream = io.BytesIO(body.encode("utf-8"))
    stream.headers = Message()
    stream.headers["Content-Type"] = content_type
    if session:
        stream.headers["Mcp-Session-Id"] = session
    return stream


class VkusvillTests(unittest.TestCase):
    def test_modern_structured_and_text_forms_match(self):
        structured = vkusvill.product_payload({"structuredContent": vkusvill.decode_json(MODERN)})
        content = vkusvill.product_payload({"content": [{"type": "text", "text": MODERN}]})
        self.assertEqual(structured, content)
        item = vkusvill.catalog_item(content[0], "2026-12-01T09:00:00+00:00")
        self.assertEqual(item["catalog_price_kopecks"], 7800)
        self.assertEqual(item["catalog_weight"]["amount_each"], 125)
        self.assertEqual(item["availability"], "unknown")
        self.assertTrue(item["name"].endswith("125 г"))
        self.assertIsNone(item["package"])
        self.assertTrue(all(value is None for value in item["context"].values()))

    def test_public_observation_stays_out_of_manual_catalog_even_with_same_sku(self):
        data = vkusvill.product_payload({"structuredContent": vkusvill.decode_json(MODERN)})[0]
        item = vkusvill.catalog_item(data, "2026-12-01T09:00:00+00:00")
        with closing(catalog.connect(":memory:")) as database:
            catalog.import_batch(database, {
                "version": 1, "kind": "manual",
                "products": [{"id": "vkusvill:29566", "name": "Мой йогурт", "package": "125 г"}],
                "offers": [{"product_id": "vkusvill:29566", "retailer": "ВкусВилл", "sku": "29566",
                            "context": {"city": "Москва", "location_kind": "zone", "location": "центр", "channel": "delivery"},
                            "observed_at": "2026-12-01T09:00:00+00:00", "source": "ручное наблюдение",
                            "price_status": "confirmed", "price_rub": 105, "availability": "in_stock"}],
            })
            catalog.save_public(database, [item])
            manual, = catalog.offer_history(database, "vkusvill:29566")
            public, = catalog.offer_history(database, "vkusvill:29566", "public_catalog")
            self.assertEqual(manual["price_kopecks"], 10500)
            self.assertEqual(public["price_status"], "catalog")
            self.assertEqual(public["price_kopecks"], 7800)

    def test_json_handshake_and_sse_reply(self):
        initialized = '{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-06-18"}}'
        sse = 'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/message"}\n\n'
        sse += 'event: message\ndata: {"jsonrpc":"2.0","id":2,"result":{"structuredContent":' + MODERN.replace("\n", "") + '}}\n\n'
        replies = [response(initialized, session="test-session"), response(""), response(sse, "text/event-stream")]
        with patch("edapro.vkusvill.urlopen", side_effect=replies) as request:
            items = vkusvill.public_search("йогурт")
        self.assertEqual(len(items), 1)
        payloads = [json.loads(call.args[0].data) for call in request.call_args_list]
        self.assertEqual([payload["method"] for payload in payloads], ["initialize", "notifications/initialized", "tools/call"])
        self.assertNotIn("id", payloads[1])
        self.assertEqual(payloads[2]["params"]["name"], "vkusvill_products_search")
        self.assertEqual(payloads[2]["params"]["arguments"]["vvonly"], 0)
        self.assertEqual(request.call_args.args[0].get_header("Mcp-session-id"), "test-session")
        self.assertEqual(request.call_args.args[0].get_header("Mcp-protocol-version"), "2025-06-18")
