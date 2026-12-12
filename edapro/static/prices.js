"use strict";

function marketCard(row) {
  const card = element("a", "market-card");
  card.href = row.url;
  card.target = "_blank";
  card.rel = "noopener noreferrer";
  const copy = element("div", "market-copy");
  const date = new Date(row.observed_at).toLocaleString("ru-RU", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Moscow",
  });
  const infoDate = row.valid_until ? "до " + row.valid_until : row.price_date || date + " МСК";
  copy.append(element("small", "", row.retailer + " · " + infoDate), element("strong", "", row.name));
  if (row.publisher) copy.append(element("small", "", row.publisher + " · " + row.region));
  const pack = row.size;
  const size = row.catalog_unit === "кг" ? "кг" : pack ? quantity(pack.amount_each * pack.count, pack.unit) : "товар";
  const cost = row.price_kopecks == null ? "Цена неизвестна" : price(row.price_kopecks);
  const info = row.count == null ? (size === "товар" ? cost : cost + " / " + size) : row.catalog_unit === "кг"
    ? numbers.format(row.count) + " кг × " + cost : row.count + " × " + size + " по " + cost;
  copy.append(element("span", "market-rate", info));
  if (row.promotion_text) copy.append(element("small", "market-promo", row.promotion_text));
  if (row.stale) copy.append(element("small", "market-warning", "Архив · цена не учитывается"));
  if (row.catalog_availability === "out_of_stock") copy.append(element("small", "market-warning", "Нет в наличии"));
  const end = element("span", "market-end", row.cost_kopecks == null ? "↗" : price(row.cost_kopecks));
  card.append(productPic(row.ingredient || row.name), copy, end);
  return card;
}

function marketResults(data) {
  const wrap = element("div", "market-wrap");
  if (data.items) {
    wrap.append(element("p", "market-caption", data.items.length ? "Найдено товаров: " + data.items.length : "В сохранённых витринах нет подходящих товаров."));
    wrap.append(...data.items.map(marketCard));
    return wrap;
  }
  const tabs = element("div", "market-stores");
  if (data.dishes) wrap.append(element("p", "market-caption", data.dishes.join(" · ")));
  const list = element("div", "market-wrap");
  wrap.append(tabs, list);
  function show(store) {
    for (const btn of tabs.children) btn.setAttribute("aria-pressed", String(btn.dataset.store === store.retailer));
    list.replaceChildren();
    if (store.missing.length) list.append(element("p", "market-warning", "Нет расчёта для продуктов: " + store.missing.join(", ")));
    if (!store.items.length && !store.missing.length) list.append(element("p", "", "Всё есть дома."));
    list.append(...store.items.map(marketCard));
  }
  for (const store of data.estimates) {
    const btn = button("market-store", "", () => show(store));
    btn.dataset.store = store.retailer;
    btn.append(element("span", "", store.retailer), element("strong", "", store.total_kopecks == null
      ? "Нет итога" : "≈ " + price(store.total_kopecks)), element("small", "", "Учтено " + store.items.length + " из " + (store.items.length + store.missing.length)));
    tabs.append(btn);
  }
  const complete = data.estimates.filter(s => s.total_kopecks != null);
  const mostItems = data.estimates.reduce((a,b) => a.missing.length <= b.missing.length ? a : b);
  show(complete.sort((a,b) => a.total_kopecks - b.total_kopecks)[0] ?? mostItems);
  if (data.estimates.length > 2) tabs.classList.add("scroll-stores");
  return wrap;
}

(() => {
  const output = $("prices-results");
  const input = $("prices-search");
  const retailer = $("prices-retailer");
  const archive = $("prices-archive");
  let requestId = 0, all = false, rows = [];
  function filter() {
    const normalize = text => text.toLowerCase().replaceAll("ё", "е").replace(/[’']/g,"");
    const terms = normalize(input.value.trim()).split(/\s+/).map(t => ({гречка:"греч", яйца:"яйц", курица:"филе грудки", картошка:"картоф"})[t] ?? t);
    const matched = rows.filter(row => (!retailer.value || retailer.value === row.retailer)
      && terms.every(t => normalize(row.name + " " + row.retailer).includes(t)));
    const items = matched.filter(row => archive.checked || !row.stale).sort((a,b) => Number(a.stale)-Number(b.stale));
    if (!items.length && matched.length) {
      output.replaceChildren(element("p", "market-warning", "Есть только архивные цены. Включите «Показать архив», чтобы увидеть их."));
    } else output.replaceChildren(marketResults({items}));
  }
  async function refresh() {
    if ($("prices").hidden) return;
    const id = ++requestId;
    $("prices-all").setAttribute("aria-pressed", String(all));
    $("prices-basket").setAttribute("aria-pressed", String(!all));
    $("prices-filters").hidden = !all;
    output.textContent = "Загружаем цены…";
    if (!all && !result) return;
    if (!all && !currentBasket().dinners.length) {
      const link = element("a", "library-link", "Выбрать блюда для сравнения цен →");
      link.href = "#recommendations";
      output.replaceChildren(link);
      return;
    }
    try {
      const data = all ? await request(undefined, "/api/products") : await request({...choices, stores: profile.stores}, "/api/showcase");
      if (requestId !== id) return;
      if (all) {
        rows = data.items;
        const chosen = retailer.value;
        const stores = [...new Set(rows.map(row => row.retailer))].sort((a,b) => a.localeCompare(b,"ru"));
        retailer.replaceChildren(new Option("Все магазины", ""), ...stores.map(name => new Option(name, name)));
        if (stores.includes(chosen)) retailer.value = chosen;
        filter();
      } else {
        output.replaceChildren(marketResults(data), element("p", "market-caption",
          "Расчёт по списку с учётом запасов. Фасовки и марки различаются. Цены проверены на дату снимка. Условия скидок уточняйте в магазине."));
      }
    } catch {
      if (requestId === id) output.replaceChildren(button("text-link", "Повторить загрузку цен", refresh));
    }
  }
  $("prices-all").onclick = () => { all = true; refresh(); };
  $("prices-basket").onclick = () => { all = false; refresh(); };
  input.oninput = filter;
  retailer.onchange = archive.onchange = filter;
  document.addEventListener("edapro:view", () => {
    all = !result || !currentBasket().dinners.length;
    input.value = "";
    retailer.value = "";
    archive.checked = false;
    refresh();
  });
  document.addEventListener("edapro:menu", refresh);
})();
