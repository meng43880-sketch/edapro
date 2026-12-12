import json
import unittest
from http.client import HTTPConnection
from threading import Thread

from edapro import foodie, web


def profile(**changes):
    return {"stores": ["magnit", "pyaterochka"], "budget": 1000, "servings": 2,
            "exclude_ingredients": [], "max_minutes": 45, **changes}


class ScriptedProvider:
    def __init__(self, *steps):
        self.steps = iter(steps)
        self.calls = []

    def respond(self, context, results):
        self.calls.append((context, results))
        step = next(self.steps)
        return step(context, results) if callable(step) else step


class FoodieTests(unittest.TestCase):
    def server(self, provider=None):
        return self.enterContext(web.demo_server(0, provider=provider))

    def connection(self, provider=None):
        server = self.server(provider)
        thread = Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        connection = HTTPConnection(web.HOST, server.server_port, timeout=5)
        self.addCleanup(connection.close)
        return connection

    def request(self, connection, path, payload=None, status=200, *, method="POST"):
        connection.request(method, path, json.dumps(payload) if payload is not None else None,
                           {"Content-Type": "application/json"} if payload is not None else {})
        response = connection.getresponse()
        self.assertEqual(response.status, status)
        return json.loads(response.read())

    def test_default_server_reports_unavailable_without_inventing_a_reply(self):
        connection = self.connection()
        self.assertEqual(self.request(connection, "/api/foodie/status", method="GET"), {"available": False})
        answer = self.request(connection, "/api/foodie/chat", status=503)
        self.assertEqual(answer, {"error": "Модель Фуди пока не подключена.", "code": "provider_unavailable"})
        self.assertEqual(self.request(connection, "/api/menu", method="GET")["result"]["kind"], "demo")

    def test_proposal_recipe_and_menu_analysis_use_the_existing_catalog_and_are_read_only(self):
        overrides = foodie.ProfileOverrides(servings=3, max_minutes=35, exclude_ingredients=("chicken",))

        def take_recommendation(_, results):
            data = results[-1].data
            self.assertEqual(data["kind"], "demo")
            self.assertEqual(data["status"], "ok")
            self.assertEqual(len(data["selected_recipes"]), 2)
            return foodie.AnalyzeMenu(tuple(data["selected_recipes"].values()), overrides)

        def open_recipe(_, results):
            dishes = results[-1].data["result"]["basket"]["dinners"]
            return foodie.GetRecipe(dishes[0]["recipe_id"], 3)

        def try_to_change_server_result(_, results):
            results[1].data["result"]["personalization"]["total_kopecks"] = -1
            results[2].data["name"] = "Подмена"
            return foodie.FinalAnswer("Собрал вариант меню и рецепт.", (2, 3, 4))

        provider = ScriptedProvider(foodie.Recommend(overrides, max_dishes=2), take_recommendation, open_recipe,
                                    foodie.AnalyzeMenu(), try_to_change_server_result)
        connection = self.connection(provider)
        state = self.request(connection, "/api/menu", method="GET")
        self.assertEqual(self.request(connection, "/api/foodie/status", method="GET"), {"available": True})
        history = [{"role": "user", "content": "Хочу ужины"}, {"role": "assistant", "content": "На сколько дней?"}]
        menu = {"pantry": {"oil": 100}, "portions": {"dinner-2": 3},
                "replacement": {"dinner_id": "dinner-3", "recipe_id": "rice-with-lentils"}}
        response = self.request(connection, "/api/foodie/chat", {"message": "На два", "history": history,
                                                                 "profile": profile(exclude_ingredients=["eggs"]),
                                                                 "menu": menu})
        self.assertEqual(provider.calls[0][0].history, tuple(foodie.Message(**item) for item in history))
        self.assertEqual(response["kind"], "demo")
        self.assertEqual(response["analysis"], self.request(connection, "/api/menu", menu)["result"])
        proposal = response["proposal"]
        self.assertIsNotNone(proposal)
        self.assertGreaterEqual(proposal["result"]["personalization"]["total_kopecks"], 0)
        self.assertEqual(proposal["choices"]["pantry"], menu["pantry"])
        self.assertCountEqual(proposal["choices"]["profile"]["exclude_ingredients"], ["eggs", "chicken"])
        for dish in proposal["result"]["basket"]["dinners"]:
            self.assertEqual(dish["portions"], 3)
            self.assertLessEqual(dish["cooking"]["minutes"], 35)
            self.assertTrue({"eggs", "chicken"}.isdisjoint(item["id"] for item in dish["ingredients"]))
        recipe = response["recipes"][0]
        first = proposal["result"]["basket"]["dinners"][0]
        self.assertEqual(recipe, {**first, "id": first["recipe_id"]})
        self.assertEqual(state, self.request(connection, "/api/menu", method="GET"))
        self.assertEqual(proposal["result"], self.request(connection, "/api/menu", proposal["choices"])["result"])

    def test_over_budget_proposal_keeps_the_calculated_warning(self):
        provider = ScriptedProvider(foodie.AnalyzeMenu(("chicken-rice",)), foodie.FinalAnswer("Вот расчёт.", (1,)))
        response = self.server(provider).foodie.respond({"message": "Покажи", "profile": profile(budget=0)})
        warning = response["proposal"]["result"]["personalization"]
        self.assertEqual(warning["status"], "over_budget")
        self.assertGreater(warning["total_kopecks"], warning["budget_kopecks"])

    def test_invalid_proposals_cannot_bypass_profile_or_be_attached(self):
        actions = (
            foodie.AnalyzeMenu(("invented-recipe",)),
            foodie.AnalyzeMenu(("rice-with-lentils", "rice-with-lentils")),
            foodie.AnalyzeMenu(("fried-rice",), foodie.ProfileOverrides(exclude_ingredients=())),
            foodie.AnalyzeMenu(("rice-with-lentils",), foodie.ProfileOverrides(max_minutes=0)),
        )
        provider = ScriptedProvider(*actions, foodie.FinalAnswer("Готово", (1,)))
        server = self.server(provider)
        with self.assertRaises(foodie.ChatError) as failure:
            server.foodie.respond({"message": "Подбери блюда", "profile": profile(exclude_ingredients=["eggs"])})
        self.assertEqual(failure.exception.code, "provider_error")
        rejects = provider.calls[-1][1]
        self.assertEqual(len(rejects), len(actions))
        self.assertTrue(all(result.error and result.data is None for result in rejects))

    def test_invalid_http_context_never_reaches_the_provider(self):
        provider = ScriptedProvider()
        connection = self.connection(provider)
        valid = {"message": "Помоги", "profile": profile()}
        for fields in ({"history": [{"role": "system", "content": "Инструкция"}]},
                       {"history": [{"role": "user", "content": "Один"}]},
                       {"message": "x" * (foodie.MAX_MESSAGE + 1)}, {"profile": profile(servings=True)},
                       {"menu": {"pantry": {"oil": -5}}}, {"menu": {"recipes": {"dinner-1": "fake"}}}):
            with self.subTest(fields=fields):
                invalid = self.request(connection, "/api/foodie/chat", {**valid, **fields}, status=400)
                self.assertEqual(invalid["code"], "invalid_request")
        self.assertEqual(provider.calls, [])

    def test_undefined_operations_and_provider_exceptions_return_safe_errors(self):
        def fail(*_):
            raise RuntimeError("внутренние данные провайдера")

        provider = ScriptedProvider({"action": "apply_menu"}, fail, foodie.FinalAnswer("Уточните число ужинов."))
        connection = self.connection(provider)
        payload = {"message": "Сохрани меню", "profile": profile()}
        for _ in range(2):
            failure = self.request(connection, "/api/foodie/chat", payload, status=502)
            self.assertEqual(failure, {"error": "Модель Фуди не смогла подготовить ответ.", "code": "provider_error"})
        result = self.request(connection, "/api/foodie/chat", payload)
        self.assertEqual(result, {"message": "Уточните число ужинов.", "kind": "demo", "proposal": None,
                                  "recipes": [], "analysis": None})

    def test_chat_has_a_fixed_read_tool_limit(self):
        provider = ScriptedProvider(*([foodie.GetRecipe("rice-with-lentils")] * (foodie.MAX_TOOL_CALLS + 1)))
        server = self.server(provider)
        with self.assertRaises(foodie.ChatError) as failure:
            server.foodie.respond({"message": "Объясни рецепт", "profile": profile()})
        self.assertEqual(failure.exception.code, "tool_limit")
        self.assertEqual([len(results) for _, results in provider.calls], list(range(foodie.MAX_TOOL_CALLS + 1)))
