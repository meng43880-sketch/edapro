"use strict";

async function cloudDecision(message) {
  const instructions = [
    "Разбери русский запрос для приложения питания. Верни один JSON, без пояснений. Указывай только явно заданные параметры. Не выдумывай рецепты, цены и коды.",
    "Подбор ужинов или меню: action=menu, count число блюд или дней (1-3), servings число порций, budget целые рубли, minutes лимит минут, exclude массив кодов исключённых продуктов.",
    "Коды продуктов: chicken rice eggs onion carrot oil lentils pasta tomatoes white-beans potatoes mushrooms buckwheat peas. Если ограничение нельзя выразить этими кодами, action=unknown.",
    "Запрос рецепта: action=recipe, query одно ключевое слово на русском, id только при точном совпадении блюда: chicken-rice рис с курицей, fried-rice жареный рис, chicken-omelette омлет с курицей, rice-with-lentils рис с чечевицей, pasta-with-beans паста с фасолью, potatoes-with-mushrooms картофель с грибами, buckwheat-with-vegetables гречка с овощами.",
    "Стоимость товара: action=price и query название продукта по-русски в именительном падеже без магазинов. Расчёт общей корзины: action=basket. Для price и basket необязательный массив stores кодов явно названных сетей: magnit vkusvill pyaterochka perekrestok lenta metro globus ashan chizhik svetofor okey.",
    "Анализ текущего меню: action=analysis. Прочее: action=unknown."
  ].join("\n");
  const response = await fetch("https://text.pollinations.ai/openai", {
    method: "POST", headers: {"Content-Type": "application/json"}, credentials: "omit",
    referrerPolicy: "no-referrer", signal: AbortSignal.timeout(30000),
    body: JSON.stringify({model: "openai-fast", temperature: 0, max_tokens: 200,
      response_format: {type:"json_object"}, messages:[{role:"system",content:instructions},{role:"user",content:message}]})
  });
  if (!response.ok) throw Object.assign(new Error("cloud"), {code: [402,429].includes(response.status) ? "quota" : "cloud"});
  return JSON.parse((await response.json()).choices[0].message.content);
}
