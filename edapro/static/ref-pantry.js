"use strict";

(() => {
  const pantry = document.getElementById("pantry");
  if (!pantry) return;

  const zones = {
    fridge: {label: "Холодильник", title: "В холодильнике", empty: "В холодильнике пока нет продуктов."},
    cupboard: {label: "Кладовая", title: "В кладовой", empty: "В кладовой пока нет продуктов.", icon: "pantry"},
    freezer: {label: "Морозилка", title: "В морозилке", empty: "В морозилке пока нет продуктов.", icon: "freezer"},
  };
  const fridgeIngredients = new Set(["chicken", "eggs", "carrot", "mushrooms"]);
  const productLabels = {
    chicken: "Курица", rice: "Рис", eggs: "Яйца", onion: "Лук", oil: "Масло", lentils: "Чечевица",
    pasta: "Пенне", tomatoes: "Томаты", "white-beans": "Фасоль", mushrooms: "Шампиньоны", buckwheat: "Гречка", peas: "Горошек",
  };
  const stores = {"Пятёрочка": "pyaterochka", "Магнит": "magnit"};
  const productForms = {one: "товар", few: "товара", many: "товаров"};
  const stockForms = {one: "продукт", few: "продукта", many: "продуктов"};
  let activeZone = "fridge";
  let dialogAction;
  let editTrigger;
  let lastView = document.body.dataset.view;

  function make(tag, className, label) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (label !== undefined) node.textContent = label;
    return node;
  }

  function art(asset, className, width, height) {
    const image = make("img", className);
    image.src = `/static/ref-pantry-${asset}.webp`;
    image.alt = "";
    image.width = width;
    image.height = height;
    image.loading = "lazy";
    image.decoding = "async";
    return image;
  }

  function link(className, href, label) {
    const item = make("a", className);
    item.href = href;
    if (label) item.setAttribute("aria-label", label);
    return item;
  }

  function section(className, id, title) {
    const container = make("section", className);
    const heading = make("h2", "pantry-ref-section-title", title);
    heading.id = id;
    container.setAttribute("aria-labelledby", id);
    container.append(heading);
    return {container, heading};
  }

  function ingredientZone(id) {
    if (id === "peas") return "freezer";
    return fridgeIngredients.has(id) ? "fridge" : "cupboard";
  }

  function amountNumber(amount) {
    const [numerator, denominator = "1"] = String(amount).replace(",", ".").split("/");
    return Number(numerator) / Number(denominator);
  }

  const head = pantry.querySelector(".page-head");
  const title = document.getElementById("pantry-title");
  const subtitle = head.querySelector("p");
  const opener = document.getElementById("open-pantry");
  const dialog = document.getElementById("pantry-dialog");
  const list = document.getElementById("pantry-list");
  pantry.classList.add("pantry-reference");
  head.className = "page-head pantry-ref-head";
  title.textContent = "Холодильник и запасы";
  subtitle.hidden = true;
  const back = link("pantry-ref-back", "#home", "На главную");
  back.append(icon("back"));
  head.replaceChildren(back, title, subtitle);

  const tabList = make("div", "pantry-ref-tabs");
  tabList.setAttribute("role", "tablist");
  tabList.setAttribute("aria-label", "Места хранения продуктов");
  const tabKeys = Object.keys(zones);
  const tabs = tabKeys.map((zone) => {
    const tab = make("button", "pantry-ref-tab", zones[zone].label);
    tab.type = "button";
    tab.id = `pantry-tab-${zone}`;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", "pantry-zone-panel");
    tab.addEventListener("click", () => selectZone(zone));
    return tab;
  });
  tabList.append(...tabs);
  tabList.addEventListener("keydown", (event) => {
    const index = tabKeys.indexOf(activeZone);
    const steps = {ArrowLeft: -1, ArrowRight: 1};
    let next;
    if (event.key in steps) next = (index + steps[event.key] + tabs.length) % tabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    else return;
    event.preventDefault();
    selectZone(tabKeys[next]);
    tabs[next].focus();
  });

  const panel = make("div", "pantry-ref-panel");
  panel.id = "pantry-zone-panel";
  panel.setAttribute("role", "tabpanel");
  const hero = make("div", "pantry-ref-hero");
  const artwork = make("div", "pantry-ref-artwork");
  const fridgeArt = art("fridge", "pantry-ref-fridge", 259, 212);
  const zoneArt = make("div", "pantry-ref-zone-art");
  zoneArt.setAttribute("aria-hidden", "true");
  artwork.append(fridgeArt, zoneArt);
  const metrics = make("div", "pantry-ref-metrics");
  const stockMetric = make("div", "pantry-ref-stock-metric");
  const stockCount = make("strong", "pantry-ref-stock-count");
  stockMetric.append(make("span", "", "Всего продуктов"), stockCount);
  const buyMetric = link("pantry-ref-buy-metric", "#shopping");
  const need = make("span", "pantry-ref-need");
  buyMetric.append(need, icon("cart"));
  metrics.append(stockMetric, buyMetric);
  hero.append(artwork, metrics);

  const actions = make("div", "pantry-ref-actions");
  opener.className = "pantry-ref-add";
  opener.setAttribute("aria-haspopup", "dialog");
  opener.replaceChildren(icon("plus"), make("span", "", "Добавить продукт"));
  const inventoryLink = make("button", "pantry-ref-list-jump");
  inventoryLink.type = "button";
  inventoryLink.setAttribute("aria-label", "Запасы в выбранном месте хранения");
  inventoryLink.setAttribute("aria-controls", "pantry-ref-inventory");
  inventoryLink.append(icon("checklist"));
  actions.append(opener, inventoryLink);

  const low = section("pantry-ref-low", "pantry-ref-low-title", "Заканчиваются");
  const flame = icon("flame");
  flame.classList.add("pantry-ref-flame");
  low.heading.prepend(flame);
  const lowCount = make("span", "pantry-ref-low-count");
  const lowHead = make("div", "pantry-ref-section-head");
  lowHead.append(low.heading, lowCount);
  const lowList = make("ul", "pantry-ref-low-list");
  const lowEmpty = make("p", "pantry-ref-empty");
  low.container.replaceChildren(lowHead, lowList, lowEmpty);

  const shopping = link("pantry-ref-shopping", "#shopping");
  const cart = make("span", "pantry-ref-cart");
  cart.append(icon("cart"));
  const shoppingBody = make("div", "pantry-ref-shopping-body");
  const shoppingTitle = make("h2", "pantry-ref-card-title", "Список покупок");
  const shoppingPlan = make("p", "pantry-ref-shopping-plan");
  const shoppingDetails = make("p", "pantry-ref-shopping-details");
  const shoppingCount = make("span", "pantry-ref-shopping-count");
  const shoppingPrice = make("span", "pantry-ref-shopping-price");
  shoppingDetails.append(shoppingCount, shoppingPrice);
  const shoppingArrow = make("span", "pantry-ref-shopping-arrow");
  shoppingArrow.append(icon("arrow"));
  shoppingBody.append(shoppingTitle, shoppingPlan, shoppingDetails);
  shopping.append(cart, shoppingBody, shoppingArrow);

  const markets = section("pantry-ref-markets", "pantry-ref-markets-title", "Магазины для покупок");
  const marketList = make("ul", "pantry-ref-markets-list");
  markets.container.append(marketList);

  const inventory = section("pantry-ref-inventory", "pantry-ref-inventory-title", zones.fridge.title);
  inventory.container.id = "pantry-ref-inventory";
  inventory.heading.tabIndex = -1;
  const inventoryEmpty = make("p", "pantry-ref-empty");
  inventory.container.append(list, inventoryEmpty);
  inventoryLink.addEventListener("click", () => inventory.heading.focus());

  panel.append(hero, actions, low.container, shopping, markets.container, inventory.container);
  pantry.replaceChildren(head, tabList, panel);

  function selectZone(zone) {
    activeZone = zone;
    for (const [index, tab] of tabs.entries()) {
      const selected = tabKeys[index] === zone;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
    }
    panel.setAttribute("aria-labelledby", `pantry-tab-${zone}`);
    artwork.dataset.zone = zone;
    fridgeArt.hidden = zone !== "fridge";
    zoneArt.hidden = zone === "fridge";
    if (zones[zone].icon) zoneArt.replaceChildren(icon(zones[zone].icon));
    renderReferencePantry();
  }

  opener.addEventListener("click", () => {
    if (!dialog.open || !plan) return;
    const fields = document.getElementById("pantry-fields");
    const controls = Array.from(fields.querySelectorAll("input"));
    const currentZone = controls.filter((input) => ingredientZone(input.name) === activeZone);
    const remaining = controls.filter((input) => ingredientZone(input.name) !== activeZone);
    for (const input of [...currentZone, ...remaining]) fields.append(input.closest(".pantry-field"));
    const target = dialogAction && controls.find((input) => input.name === dialogAction);
    document.getElementById("pantry-dialog-title").textContent = target ? "Изменить запасы" : "Добавить продукт";
    target?.focus();
  });

  function editIngredient(id, trigger) {
    dialogAction = id;
    opener.click();
    dialogAction = undefined;
    if (dialog.open) editTrigger = {id, trigger};
  }

  dialog.addEventListener("close", () => {
    if (!editTrigger) return;
    const {id, trigger} = editTrigger;
    const group = trigger.classList.contains("pantry-ref-low-item") ? lowList : list;
    const edit = group.querySelector(`[data-ingredient="${CSS.escape(id)}"]`);
    (trigger.isConnected ? trigger : edit ?? opener).focus();
    editTrigger = undefined;
  });

  function productIcon(ingredient) {
    const badge = make("span", "pantry-ref-food-icon");
    badge.setAttribute("aria-hidden", "true");
    badge.append(productPic(ingredient.id));
    return badge;
  }

  function renderLowStock(entries, byIngredient) {
    const lowStock = entries.filter(({ingredient, amount}) => {
      const item = byIngredient.get(ingredient.id);
      return item && amountNumber(item.pantry_used) >= amountNumber(amount);
    });
    low.container.hidden = entries.length === 0;
    lowCount.textContent = countLabel(lowStock.length, productForms);
    lowList.hidden = lowStock.length === 0;
    lowEmpty.hidden = lowStock.length > 0;
    lowEmpty.textContent = "Нет продуктов с низким остатком.";
    lowList.replaceChildren(...lowStock.map(({ingredient, amount}) => {
      const item = make("li", "");
      const action = make("button", "pantry-ref-low-item");
      action.type = "button";
      action.dataset.ingredient = ingredient.id;
      action.setAttribute("aria-haspopup", "dialog");
      action.addEventListener("click", () => editIngredient(ingredient.id, action));
      const copy = make("span", "pantry-ref-low-copy");
      copy.append(make("strong", "", productLabels[ingredient.id] ?? ingredient.name),
        make("span", "pantry-ref-low-amount", quantity(amount, ingredient.unit)));
      item.append(action);
      action.append(productIcon(ingredient), copy);
      return item;
    }));
  }

  function renderInventory(entries) {
    inventory.heading.textContent = zones[activeZone].title;
    inventoryEmpty.hidden = entries.length > 0;
    inventoryEmpty.textContent = zones[activeZone].empty;
    list.hidden = entries.length === 0;
    list.replaceChildren(...entries.map(({ingredient, amount}) => {
      const item = make("div", "pantry-item pantry-ref-inventory-item");
      const name = make("dt", "");
      name.append(productIcon(ingredient), make("span", "", ingredient.name));
      const edit = make("button", "pantry-ref-edit", quantity(amount, ingredient.unit));
      edit.type = "button";
      edit.dataset.ingredient = ingredient.id;
      edit.setAttribute("aria-haspopup", "dialog");
      edit.setAttribute("aria-label", `Изменить запасы. ${ingredient.name}, ${edit.textContent}`);
      edit.addEventListener("click", () => editIngredient(ingredient.id, edit));
      const value = make("dd", "");
      value.append(edit);
      item.append(name, value);
      return item;
    }));
  }

  function renderMarkets(basket) {
    marketList.parentElement.hidden = !basket.dinners.length;
    marketList.replaceChildren(...basket.retailers.map((retailer, index) => {
      const item = make("li", "");
      const store = link("pantry-ref-market", "#shopping");
      const asset = stores[retailer.retailer];
      if (asset) {
        store.dataset.retailer = asset;
        store.append(art(asset, "pantry-ref-market-logo", 40, 40));
      } else {
        store.append(icon("cart"));
      }
      const covered = retailer.goods_subtotal_kopecks === 0 && retailer.status === "complete";
      const subtotal = retailer.status === "complete" ? `${price(retailer.goods_subtotal_kopecks)} · по витринам` : "Часть цен неизвестна";
      store.append(make("strong", "", retailer.retailer), make("span", "", covered ? "Всё есть дома" : subtotal));
      store.addEventListener("click", (event) => {
        if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        document.getElementById("retailer-options").children[index]?.click();
      });
      item.append(store);
      return item;
    }));
  }

  function renderReferencePantry() {
    if (!plan || !result) return;
    const basket = currentBasket();
    const retailer = basket.retailers.find((entry) => entry.retailer === activeRetailer) ?? basket.retailers[0];
    const stock = plan.ingredients.map((ingredient) => ({ingredient, amount: pantryAmount(ingredient)}))
      .filter(({amount}) => amountNumber(amount) > 0);
    const currentStock = stock.filter(({ingredient}) => ingredientZone(ingredient.id) === activeZone);
    const byIngredient = new Map(retailer.ingredients.map((item) => [item.id, item]));
    const needed = retailer.ingredients.filter((item) => amountNumber(item.to_buy) > 0).length;

    stockCount.textContent = numbers.format(stock.length);
    need.replaceChildren("Нужно", document.createElement("br"), `докупить ${numbers.format(needed)}`);
    buyMetric.setAttribute("aria-label", `Нужно докупить ${countLabel(needed, stockForms)}. Открыть список покупок`);
    shoppingPlan.textContent = `Для выбранных блюд · ${countLabel(basket.dinners.length, dinnerForms)}`;
    shoppingCount.textContent = countLabel(needed, productForms);
    shoppingPrice.hidden = !needed || retailer.goods_subtotal_kopecks == null;
    if (!shoppingPrice.hidden) shoppingPrice.textContent = `${price(retailer.goods_subtotal_kopecks)} · по витринам`;

    renderLowStock(currentStock, byIngredient);
    renderInventory(currentStock);
    renderMarkets(basket);
  }

  document.addEventListener("edapro:menu", renderReferencePantry);
  document.addEventListener("edapro:view", (event) => {
    const next = event.detail?.view;
    if (next === "pantry") {
      if (lastView && lastView !== "pantry") {
        back.href = `#${lastView}`;
        back.setAttribute("aria-label", lastView === "home" ? "На главную" : "Назад");
      }
      renderReferencePantry();
    }
    lastView = next;
  });
  selectZone(activeZone);
})();
