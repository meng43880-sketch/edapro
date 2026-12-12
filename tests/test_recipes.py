import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from edapro import foodie, recipes, web


PATH = "/recepty/supy/test-123"


def page(**fields):
    data = {"@type": "Recipe", "name": "Тест", "totalTime": "PT1H5M", "recipeYield": "2",
            "recipeIngredient": ["Лук, 1 шт."], "recipeInstructions": [{"text": "Шаг 1"}], **fields}
    return '<script type="application/ld+json">' + json.dumps({"@graph": [data]}) + "</script>"


class RecipeTests(unittest.TestCase):
    def test_graph_and_integrity(self):
        row = recipes.parse(page(), PATH)
        self.assertEqual((row["minutes"], row["portions"], row["steps"]), (65, 2, ["Шаг 1"]))
        self.assertEqual(row["url"], recipes.BASE + PATH)
        for changes in ({"recipeInstructions": []}, {"recipeIngredient": []}, {"url": "https://example.org"},
                        {"recipeYield": "0"}, {"totalTime": "PT"}):
            with self.assertRaises(ValueError):
                recipes.parse(page(**changes), PATH)

    def test_incremental_and_failed_refresh(self):
        with TemporaryDirectory() as folder, patch.object(recipes.time, "sleep"):
            dest = Path(folder) / "library.json"
            pages = {"/robots.txt": "User-agent: *\nAllow: /", "/recepty": f'<a href="{PATH}"></a>' * 2,
                     PATH: page()}
            with patch.object(recipes, "fetch", side_effect=pages.__getitem__) as fetch:
                self.assertTrue(recipes.sync(dest=dest))
                self.assertTrue(recipes.sync(dest=dest))
                self.assertEqual(fetch.call_count, 5)
                pages[PATH] = ""
                self.assertFalse(recipes.sync(refresh=True, dest=dest))
                self.assertEqual(list(recipes.load(dest)), ["eda-123"])

    def chat(self, *actions, excluded=()):
        class Provider:
            def respond(self, context, results):
                return actions[len(results)]
        with web.demo_server(0, provider=Provider()) as server:
            server.foodie.library = {"eda-123": recipes.parse(page(), PATH)}
            return server.foodie.respond({"message": "Тест", "profile": {
                "stores": ["magnit"], "budget": 1000, "servings": 2,
                "exclude_ingredients": list(excluded), "max_minutes": 90}})

    def test_catalog_only(self):
        response = self.chat(foodie.SearchRecipes("лук"), foodie.GetRecipe("eda-123"),
                             foodie.FinalAnswer("Придуманные шаги", (2,)))
        self.assertEqual(response["recipes"][0]["steps"], ["Шаг 1"])
        self.assertNotIn("Придуманные", str(response))
        self.assertNotIn("Придуманные", str(self.chat(foodie.FinalAnswer("Придуманные шаги"))))

    def test_reject_invented_id_or_unverified_restrictions(self):
        for code, excluded in (("eda-987", []), ("eda-123", ["onion"])):
            with self.assertRaises(foodie.ChatError) as error:
                self.chat(foodie.GetRecipe(code), foodie.FinalAnswer("Рецепт", (1,)), excluded=excluded)
            self.assertEqual(error.exception.code, "provider_error")
