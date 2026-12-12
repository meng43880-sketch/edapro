importScripts("./runtime/pyodide.js");
async function boot() {
  const py = await loadPyodide({indexURL:new URL("./runtime/",self.location.href).href});
  await py.loadPackage("sqlite3");
  py.unpackArchive(await (await fetch("./backend.zip")).arrayBuffer(),"zip");
  py.globals.set("offers_json",await (await fetch("./offers.json")).text());
  py.globals.set("recipes_json",await (await fetch("./recipes.json")).text());
  py.runPython(`
import json
from edapro import catalog, web, basket, real_menu, showcase, cloud
path = "demo.sqlite3"
plan = basket.read_plan(web.DATA / "basket-plan.json")
offers = json.loads(offers_json)
library = {r["id"]:r for r in json.loads(recipes_json)}
plan = real_menu.expand(plan, library)
showcase.products = lambda: offers
def respond(endpoint, body):
    choices = json.loads(body)
    if endpoint == "/api/foodie/resolve":
        return json.dumps(cloud.resolve(choices, path, plan, library))
    if endpoint == "/api/recommendations":
        return json.dumps(web.recommend(path, plan, choices))
    stores = choices.pop("stores", ()) if endpoint == "/api/showcase" else ()
    result = web.calculate(path, plan, choices)
    if endpoint == "/api/showcase":
        return json.dumps(showcase.estimate(offers, (result.get("replacement") or result)["basket"], stores or choices.get("profile", {}).get("stores", ())))
    return json.dumps({"result":result})
`);
  return py.globals.get("respond");
}
const ready = boot();
onmessage = async ({data:{id,url,body}}) => {
  try {
    const respond = await ready;
    postMessage({id,status:200,body:JSON.parse(respond(url,body))});
  } catch (e) {
    console.error(e);
    postMessage({id,status:500,body:{error:"Ошибка расчёта. Перезагрузите страницу."}});
  }
};
