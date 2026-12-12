import unittest
from edapro import cloud, web


class CloudTests(unittest.TestCase):
    def setUp(self):
        server = self.enterContext(web.demo_server(0))
        self.args = server.database_path, server.plan, {}
        self.context = {"profile": {"budget":700, "servings":2, "max_minutes":35,
                         "stores":["magnit"], "exclude_ingredients":["chicken"]}, "message":"Ужин"}

    def resolve(self, **decision):
        return cloud.resolve({"context":self.context, "decision":decision}, *self.args)

    def test_menu(self):
        menu = self.resolve(action="menu", count=2, exclude=["chicken"])["proposal"]
        self.assertEqual(len(menu["choices"]["recipes"]), 2)
        self.assertNotIn("chicken", str(menu["choices"]["recipes"]))

    def test_untrusted_fields(self):
        for code in ("chicken-rice", "fake"):
            response = self.resolve(action="recipe", id=code, query="fake", steps=["fake"])
            self.assertEqual(response["recipes"], [])
        self.assertIsNone(self.resolve(action="menu", exclude=["fake"])["proposal"])

    def test_recipe(self):
        self.assertEqual(self.resolve(action="recipe", id="fried-rice")["recipes"][0]["recipe_id"], "fried-rice")
