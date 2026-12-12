const pagesRequest = (() => {
  const get = async file => (await fetch("./" + file)).json();
  const initial = get("initial.json"), recipes = get("recipes.json"), offers = get("offers.json");
  const worker = new Worker("./engine.js");
  const pending = new Map();
  let seq = 0;
  worker.onmessage = ({data}) => {
    const done = pending.get(data.id);
    if (done) done(Response.json(data.body, {status: data.status}));
    pending.delete(data.id);
  };
  return async (url, options) => {
    if (url === "/api/foodie/status") return Response.json({available:false});
    if (url === "/api/menu" && !options.body) return Response.json(await initial);
    if (url === "/api/recipes") return Response.json(await recipes);
    if (url.startsWith("/api/recipes/")) {
      const row = (await recipes).find(r=>url.endsWith("/"+r.id));
      return Response.json({...row,steps:[]});
    }
    if (url === "/api/products") return Response.json({items:await offers});
    const id = ++seq;
    return new Promise(resolve => {
      pending.set(id, resolve);
      worker.postMessage({id, url, body:options.body});
    });
  };
})();
