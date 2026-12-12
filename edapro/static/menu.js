"use strict";

const $ = (id) => document.getElementById(id);
const units = {g: "г", ml: "мл", pc: "шт."};
const numbers = new Intl.NumberFormat("ru-RU", {maximumFractionDigits: 3});
const money = new Intl.NumberFormat("ru-RU", {
  style: "currency", currency: "RUB", minimumFractionDigits: 0, maximumFractionDigits: 2,
});
const plurals = new Intl.PluralRules("ru-RU");
const portionForms = {one: "порция", few: "порции", many: "порций"};
const dinnerForms = {one: "ужин", few: "ужина", many: "ужинов"};
const interfaceIcons = new Set([
  "back", "barcode", "bell", "calendar", "cart", "check", "checklist", "chef-hat", "close", "coins",
  "compare", "edit", "favorite", "filter", "flame", "foodie", "freezer", "fridge", "home", "map-pin",
  "microphone", "minus", "pantry", "plus", "profile", "recipe-book", "scan", "search", "settings",
  "share", "swap", "timer",
]);
const iconAliases = {
  archive: "pantry", clock: "timer", "home-icon": "home", "nav-home": "home", "nav-stock": "fridge",
  "notification-bell": "bell", people: "profile", "profile-icon": "profile", sprout: "chef-hat", utensils: "recipe-book",
};
const arrowIcons = {arrow: "forward", chevron: "forward", down: "down", up: "up"};
const productNames = {
  apple: ["яблоко", "яблоки"], avocado: ["авокадо"], banana: ["банан", "бананы"], beef: ["говядина"],
  "bell-pepper": ["сладкий перец", "болгарский перец"], blueberry: ["голубика"], bread: ["хлеб"],
  broccoli: ["брокколи"], buckwheat: ["гречка", "гречневая крупа"], butter: ["сливочное масло", "масло сливочное"],
  carrot: ["морковь"], cheese: ["сыр"], chicken: ["куриное филе", "курица", "филе куриное"], chickpeas: ["нут"],
  corn: ["кукуруза"], "cottage-cheese": ["творог"], cucumber: ["огурец", "огурцы"],
  eggplant: ["баклажан", "баклажаны"], eggs: ["яйца", "яйцо", "куриные яйца", "куриное яйцо"], flour: ["мука", "пшеничная мука"], garlic: ["чеснок"],
  lemon: ["лимон", "лимоны"], lentils: ["чечевица", "красная чечевица"], lettuce: ["листовой салат", "листья салата"],
  milk: ["молоко"], mushrooms: ["шампиньоны", "грибы"], "oats-jar": ["овсянка в банке"],
  oil: ["подсолнечное масло", "растительное масло", "масло подсолнечное", "масло растительное", "оливковое масло"],
  onion: ["лук", "репчатый лук", "красный лук", "белый лук"], orange: ["апельсин", "апельсины"], parsley: ["петрушка"],
  pasta: ["пенне", "макароны", "паста"], peas: ["зеленый горошек", "горошек", "горох"],
  potatoes: ["картофель", "картошка"], radish: ["редис"], "red-beans": ["красная фасоль", "фасоль красная"],
  rice: ["рис"], "rolled-oats": ["овсяные хлопья", "овсянка", "геркулес"], salmon: ["лосось", "семга"],
  salt: ["соль"], spaghetti: ["спагетти"], spices: ["специи", "приправа", "молотый черный перец", "мускатный орех"], strawberry: ["клубника"],
  sugar: ["сахар"], tea: ["чай"], tomatoes: ["томаты", "помидоры", "помидор", "томат"],
  "white-beans": ["белая фасоль", "фасоль белая", "фасоль"], yogurt: ["йогурт"],
};
const productAliases = new Map(Object.entries(productNames).flatMap(([id, names]) => names.map((name) => [name, id])));

let plan;
let initialResult;
let result;
let activeRetailer;
let busy = false;
let recipeTrigger;
const initialChoices = {portions: {}, pantry: {}, replacement: null};
let choices = initialChoices;

function element(tag, className, text) {
  const item = document.createElement(tag);
  item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

function icon(name) {
  const direction = Object.hasOwn(arrowIcons, name) ? arrowIcons[name] : null;
  const alias = Object.hasOwn(iconAliases, name) ? iconAliases[name] : name;
  const id = direction ? "back" : alias;
  return iconImage(`ui-${interfaceIcons.has(id) ? id : "checklist"}`, direction ? `icon icon--${direction}` : "icon");
}

function productPic(id, className = "") {
  const alias = {curd:"cottage-cheese", "soft-curd":"cottage-cheese", "brown-sugar":"sugar", "olive-oil":"oil"};
  const label = String(alias[id] ?? id ?? "").trim().toLowerCase().replaceAll("ё", "е").replaceAll(/\s+/g, " ");
  let product = Object.hasOwn(productNames, label) ? label : productAliases.get(label);
  if (!product) {
    const words = label.split(" ");
    product = productAliases.get(words.slice(0, 2).join(" ")) ?? productAliases.get(words[0]);
  }
  return iconImage(product ? `product-${product}` : "ui-pantry", className ? `product-pic ${className}` : "product-pic");
}

function iconImage(file, className) {
  const image = element("img", className);
  image.alt = "";
  image.src = `/static/icon-${file}.webp`;
  image.decoding = "async";
  image.setAttribute("aria-hidden", "true");
  return image;
}

function button(className, label, action) {
  const item = element("button", className, label);
  item.type = "button";
  item.addEventListener("click", action);
  return item;
}

function photo(recipeId, full = false) {
  const source = plan.sources[recipeId];
  const image = element("img", "dish-photo");
  image.alt = plan.recipes.find(r => r.id === recipeId)?.name ?? "";
  image.decoding = "async";
  image.loading = full ? "eager" : "lazy";
  image.referrerPolicy = "no-referrer";
  image.src = source.thumbnail;
  image.onerror = () => {
    image.onerror = null;
    image.src = source.image;
  };
  if (full) {
    const original = new Image();
    original.referrerPolicy = "no-referrer";
    original.onload = () => { image.src = original.src; };
    original.src = source.image;
  }
  return image;
}

function quantity(amount, unit) {
  if (unit === "по вкусу") return unit;
  const [numerator, denominator] = String(amount).replace(",", ".").split("/");
  const value = Number(numerator) / Number(denominator ?? 1);
  const rounded = numbers.format(value);
  const number = value > 0 && value < 0.0005 ? "< 0,001"
    : Math.abs(value - Math.round(value * 1000) / 1000) > 1e-9 ? "≈ " + rounded : rounded;
  return `${number}\u00a0${units[unit] ?? unit}`;
}

function price(kopecks) {
  return money.format(kopecks / 100);
}

function countLabel(count, forms) {
  return `${count}\u00a0${forms[plurals.select(count)]}`;
}

function currentBasket() {
  return result.replacement?.basket ?? result.basket;
}

async function request(settings, endpoint = "/api/menu", signal) {
  const options = settings === undefined ? {signal} : {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(settings),
    signal,
  };
  const response = await fetch(endpoint, options);
  const payload = await response.json();
  if (!response.ok) {
    const error = new Error(payload.error);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function showError(target, message = "") {
  target.textContent = message;
  target.hidden = message === "";
}

function showStorageStatus(available, reset = false) {
  const note = available ? "Меню, порции и запасы сохраняются в этом браузере."
    : "Хранилище недоступно. Изменения действуют до перезагрузки.";
  $("storage-note").textContent = reset ? `План и запасы очищены. ${note}` : note;
}

function selectDefaultRetailer() {
  const basket = currentBasket();
  const missing = retailer => retailer.ingredients.filter(item => item.status === "unknown").length;
  const bestCoverage = basket.retailers.reduce((a,b) => missing(a) <= missing(b) ? a : b);
  activeRetailer = basket.lowest_goods_subtotal_retailers[0] ?? bestCoverage.retailer;
}

async function update(next, errorTarget = $("feedback"), afterUpdate) {
  if (busy) return false;
  busy = true;
  $("workspace").setAttribute("aria-busy", "true");
  showError(errorTarget);
  showError($("feedback"));
  try {
    const payload = await request(next);
    choices = next;
    result = payload.result;
    selectDefaultRetailer();
    render();
    showStorageStatus(menuStorage.save(plan.version, choices));
    afterUpdate?.();
    return true;
  } catch (error) {
    showError(errorTarget, error instanceof TypeError ? "Не удалось связаться с ЕдаПро. Повторите попытку." : error.message);
    return false;
  } finally {
    busy = false;
    $("workspace").removeAttribute("aria-busy");
  }
}

function planSummary() {
  const dinners = currentBasket().dinners;
  const total = dinners.reduce((sum, dinner) => sum + dinner.portions, 0);
  return `${countLabel(dinners.length, dinnerForms)} · ${countLabel(total, portionForms)}`;
}

function replacementRecipes(base, dinner) {
  if (!choices.profile) return [base.recipe, ...base.alternatives];
  const otherRecipes = currentBasket().dinners.filter((item) => item.id !== dinner.id).map((item) => item.recipe_id);
  return result.personalization.eligible_recipe_ids.filter((id) => !otherRecipes.includes(id));
}

function changePortions(dinner, step, id) {
  const portions = {...choices.portions, [dinner.id]: dinner.portions + step};
  update({...choices, portions}, $("feedback"), () => {
    const control = $(id);
    (control.disabled ? control.parentElement.querySelector("button:not(:disabled)") : control)?.focus();
  });
}

function portionControl(dinner, step, symbol, label, boundary) {
  const id = `${dinner.id}-${symbol}`;
  const item = button("icon-button", "", () => changePortions(dinner, step, id));
  item.id = id;
  item.setAttribute("aria-label", `${label}. ${dinner.name}`);
  item.disabled = dinner.portions === boundary;
  item.append(icon(symbol));
  return item;
}

function renderMenu() {
  const dinners = currentBasket().dinners;
  $("portion-total").textContent = planSummary();
  const personalized = result.personalization;
  const planMessage = $("plan-message");
  planMessage.textContent = personalized?.status !== "ok" ? personalized?.message ?? "" : "";
  planMessage.hidden = !planMessage.textContent;

  const calendar = $("week-calendar");
  const activeDay = Math.min(Number(calendar.querySelector('[aria-pressed="true"]')?.dataset.day ?? 0), dinners.length - 1);
  const start = new Date();
  const dateAt = (offset) => new Date(start.getFullYear(), start.getMonth(), start.getDate() + offset);
  const weekdays = new Intl.DateTimeFormat("ru-RU", {weekday: "long"});
  const shortWeekdays = new Intl.DateTimeFormat("ru-RU", {weekday: "short"});
  const fullDates = new Intl.DateTimeFormat("ru-RU", {month: "long", day: "numeric", weekday: "long"});
  const dayForms = {one: "день", few: "дня", many: "дней"};
  const dayCount = countLabel(dinners.length, dayForms);
  const capitalize = (name) => name.charAt(0).toUpperCase() + name.slice(1);
  $("week-hero").hidden = !dinners.length;
  $("week-shopping").hidden = !dinners.length;
  $("week-dinner-count").textContent = `Ужины на ${dayCount}`;
  $("week-shopping-days").textContent = `Продукты для ужинов на ${dayCount}`;

  const dates = Array.from({length: 7}, (_, index) => {
    const date = dateAt(index);
    const dinner = dinners[index];
    const item = dinner ? button("week-date", "", () => {
      calendar.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
      item.setAttribute("aria-pressed", "true");
      const card = $(`plan-${dinner.id}`);
      card.focus({preventScroll: true});
      card.scrollIntoView({block: "nearest"});
    }) : element("span", "week-date");
    if (dinner) {
      item.dataset.day = index;
      item.setAttribute("aria-pressed", String(index === activeDay));
      item.setAttribute("aria-controls", `plan-${dinner.id}`);
    }
    item.setAttribute("aria-label", dinner ? `${fullDates.format(date)}. ${dinner.name}` : fullDates.format(date));
    item.append(element("span", "", capitalize(shortWeekdays.format(date))), element("strong", "", date.getDate()));
    return item;
  });
  calendar.replaceChildren(...dates);
  const cards = dinners.map((dinner, index) => {
    const base = plan.dinners.find((item) => item.id === dinner.id);
    const card = element("article", "dinner-card");
    card.id = `plan-${dinner.id}`;
    card.tabIndex = -1;
    const body = element("div", "dinner-body");
    const day = element("div", "dinner-meta", capitalize(weekdays.format(dateAt(index))));
    const name = element("h3", "dinner-name", dinner.name);
    const meta = element("div", "plan-dinner-meta");
    if (dinner.cooking) {
      const minutes = element("span", "plan-dinner-time", `${dinner.cooking.minutes} мин`);
      minutes.prepend(icon("clock"));
      meta.append(minutes);
    }
    const portions = element("details", "plan-portions");
    portions.id = `plan-portions-${dinner.id}`;
    portions.open = Boolean($(portions.id)?.open);
    const portionLabel = element("summary", "plan-portions-label", countLabel(dinner.portions, portionForms));
    portionLabel.prepend(icon("utensils"));
    portionLabel.setAttribute("aria-label", `Изменить число порций. ${dinner.name}. ${countLabel(dinner.portions, portionForms)}`);
    const stepper = element("div", "stepper");
    stepper.setAttribute("role", "group");
    stepper.setAttribute("aria-label", `Порции. ${dinner.name}`);
    const amount = element("span", "portion-value", dinner.portions);
    amount.setAttribute("aria-label", countLabel(dinner.portions, portionForms));
    stepper.append(
      portionControl(dinner, -1, "minus", "Уменьшить порции", 1),
      amount,
      portionControl(dinner, 1, "plus", "Увеличить порции", 100),
    );
    portions.append(portionLabel, stepper);
    meta.append(portions);
    body.append(day, name, meta);
    if (replacementRecipes(base, dinner).some((id) => id !== dinner.recipe_id)) {
      const replace = button("replace-button", "Заменить", () => openReplacement(base, dinner));
      replace.id = `${dinner.id}-change`;
      replace.setAttribute("aria-label", `Заменить ужин ${index + 1}`);
      replace.setAttribute("aria-haspopup", "dialog");
      body.append(replace);
    }
    card.append(photo(dinner.recipe_id), body);
    if (dinner.cooking) {
      const recipe = button("dinner-recipe", "",
        (event) => openRecipe(dinner, event.currentTarget));
      recipe.setAttribute("aria-label", `Рецепт. ${dinner.name}`);
      recipe.setAttribute("aria-haspopup", "dialog");
      recipe.append(icon("chevron"));
      card.append(recipe);
    }
    return card;
  });
  calendar.hidden = !dinners.length;
  $("empty-plan").hidden = Boolean(dinners.length);
  $("dinners").replaceChildren(...cards);
}

function renderHomePlan() {
  const planned = currentBasket().dinners;
  const picks = planned.length ? planned : plan.recipes.slice(0, 4).map(r => ({...r, recipe_id:r.id}));
  document.querySelector("#home-plan .dashboard-dishes-heading p").textContent =
    planned.length ? "Из твоего плана питания" : "Авторские рецепты Рамблер/еды";
  const cards = picks.map((dinner) => {
    const card = button("home-dinner", "", (event) => {
      if (!planned.length) openLibraryRecipe(dinner.recipe_id);
      else if (dinner.cooking) openRecipe(dinner, event.currentTarget);
      else location.hash = "menu";
    });
    if (dinner.cooking) card.setAttribute("aria-haspopup", "dialog");
    const body = element("span", "home-dinner-body");
    const minutes = dinner.cooking ? `${dinner.cooking.minutes} мин · ` : "";
    body.append(
      element("strong", "home-dinner-name", dinner.name),
      element("span", "home-dinner-meta", `${minutes}${countLabel(dinner.portions, portionForms)}`),
      icon("chevron"),
    );
    card.append(photo(dinner.recipe_id), body);
    return card;
  });
  $("home-plan-meta").textContent = planSummary();
  $("home-dinners").replaceChildren(...cards);
  $("home-plan").hidden = !cards.length;
}

function pantryAmount(ingredient) {
  const original = plan.pantry.find((item) => item.ingredient === ingredient.id);
  return choices.pantry[ingredient.id] ?? original?.amount ?? 0;
}

function renderPantry() {
  const stock = plan.ingredients.filter((ingredient) => Number(String(pantryAmount(ingredient)).replace(",", ".")) > 0);
  const entries = stock.map((ingredient) => {
    const item = element("div", "pantry-item");
    item.append(element("dt", "", ingredient.name), element("dd", "", quantity(pantryAmount(ingredient), ingredient.unit)));
    return item;
  });
  $("pantry-list").replaceChildren(...entries);
  $("pantry-list").hidden = !entries.length;
  $("pantry").classList.toggle("is-empty", !entries.length);
  $("pantry").querySelector(".page-head p").textContent = entries.length
    ? "Эти продукты учитываются в списке покупок." : "Запасы пока не указаны.";
}

function openPantry() {
  if (!plan || busy) return;
  const fields = plan.ingredients.filter(i => !i.id.startsWith("extra-")).map((ingredient) => {
    const name = ingredientDisplayName(ingredient);
    const row = element("div", "pantry-field");
    row.dataset.search = `${name} ${ingredient.name}`.toLocaleLowerCase("ru").replaceAll("ё", "е");
    const label = element("label", "field-name", name);
    const input = element("input", "quantity-input");
    input.id = `pantry-amount-${ingredient.id}`;
    input.type = "number";
    input.name = ingredient.id;
    input.min = "0";
    input.max = "1000000";
    input.step = ingredient.unit === "pc" ? "1" : "0.001";
    input.inputMode = ingredient.unit === "pc" ? "numeric" : "decimal";
    input.value = String(pantryAmount(ingredient)).replace(",", ".");
    label.htmlFor = input.id;
    input.setAttribute("aria-label", `${ingredient.name}, ${units[ingredient.unit]}`);
    const adjust = (step, symbol, label) => {
      const change = button("pantry-step", "", () => {
        const next = Math.min(Number(input.max), Math.max(0, (input.valueAsNumber || 0) + step));
        input.value = Number(next.toFixed(3));
      });
      change.setAttribute("aria-label", `${label} — ${ingredient.name}`);
      change.append(icon(symbol));
      return change;
    };
    const step = ingredient.unit === "pc" ? 1 : 10;
    const amount = element("div", "pantry-amount");
    const value = element("span", "pantry-amount-value");
    value.append(input, element("span", "field-unit", units[ingredient.unit]));
    amount.append(adjust(-step, "minus", "Уменьшить количество"), value, adjust(step, "plus", "Увеличить количество"));
    row.append(productPic(ingredient.id), label, amount);
    return row;
  });
  $("pantry-fields").replaceChildren(...fields);
  $("pantry-fields").scrollTop = 0;
  $("pantry-search").value = "";
  filterPantryFields();
  showError($("pantry-error"));
  $("pantry-dialog").showModal();
}

const ingredientDisplayNames = {
  rice: "Рис", eggs: "Яйца", onion: "Лук", oil: "Масло", lentils: "Чечевица",
  pasta: "Пенне", tomatoes: "Томаты в собственном соку", "white-beans": "Белая фасоль",
  mushrooms: "Шампиньоны", buckwheat: "Гречка", peas: "Зелёный горошек",
};

function ingredientDisplayName({id, ingredient, name}) {
  return ingredientDisplayNames[id ?? ingredient] ?? name;
}

function filterPantryFields() {
  const filter = $("pantry-search").value.trim().toLocaleLowerCase("ru").replaceAll("ё", "е");
  const fields = $("pantry-fields");
  for (const row of fields.children) row.hidden = !row.dataset.search.includes(filter);
  $("pantry-search-empty").hidden = [...fields.children].some((row) => !row.hidden);
  fields.scrollTop = 0;
}

const favoritesKey = "edapro.favorites.v1";
const favorites = new Set();
try {
  const ids = JSON.parse(localStorage.getItem(favoritesKey));
  if (Array.isArray(ids)) for (const id of ids) if (typeof id === "string") favorites.add(id);
} catch { /* Private browsing can disable local storage. */ }

function renderFavorites() {
  const saved = plan.recipes.filter(recipe => favorites.has(recipe.id));
  $("saved-recipes").hidden = !saved.length;
  $("saved-list").replaceChildren(...saved.map(recipe => {
    const row = button("saved-recipe", "", () => {
      const dinner = currentBasket().dinners.find(item => item.recipe_id === recipe.id);
      if (dinner) openRecipe(dinner, row);
      else openSuggestedRecipe(recipe.id, row);
    });
    row.setAttribute("aria-haspopup", "dialog");
    row.append(photo(recipe.id), element("span", "", recipe.name), icon("favorite"));
    return row;
  }));
}

function openRecipe(dinner, trigger) {
  if (busy || !dinner.cooking) return;
  const dialog = $("recipe-dialog");
  const from = document.body.dataset.view;
  const planned = ["home", "menu", "foodie"].includes(from) && currentBasket().dinners.some((item) => (
    item.id === dinner.id && item.recipe_id === dinner.recipe_id
  ));
  const source = plan.recipes.find((recipe) => recipe.id === dinner.recipe_id);
  let servings = dinner.portions;
  const decrease = $("recipe-minus");
  const increase = $("recipe-plus");
  const action = $("recipe-plan-action");
  const errorTarget = $("recipe-error");
  $("recipe-dialog-title").textContent = dinner.name;
  const minutes = dinner.cooking.minutes;
  $("recipe-time").dateTime = `PT${minutes}M`;
  $("recipe-time").textContent = `${minutes} мин`;
  $("recipe-photo").replaceChildren(photo(dinner.recipe_id, true));
  const favorite = $("recipe-favorite");
  favorite.setAttribute("aria-pressed", String(favorites.has(dinner.recipe_id)));
  favorite.onclick = () => {
    const id = dinner.recipe_id;
    if (favorites.has(id)) favorites.delete(id);
    else favorites.add(id);
    favorite.setAttribute("aria-pressed", String(favorites.has(id)));
    renderFavorites();
    try {
      localStorage.setItem(favoritesKey, JSON.stringify([...favorites]));
    } catch {
      showError(errorTarget, "Избранное доступно только до перезагрузки страницы.");
    }
  };
  $("recipe-serving-label").replaceChildren(icon("people"), document.createTextNode("Порции"));
  const origin = plan.sources?.[dinner.recipe_id];
  if (origin) {
    const link = element("a", "text-link", (origin.author ? origin.author + " · " : "") + "Рецепт на Рамблер/еде ↗");
    Object.assign(link, {href:origin.url, target:"_blank", rel:"noopener noreferrer"});
    const step = element("li", "");
    step.append(link);
    $("recipe-steps").replaceChildren(step);
  } else $("recipe-steps").replaceChildren(...dinner.cooking.steps.map((step) => element("li", "", step)));
  showError(errorTarget);

  function renderServings() {
    decrease.disabled = servings <= 1 || !source;
    increase.disabled = servings >= 100 || !source;
    $("recipe-portions").textContent = servings;
    $("recipe-ingredients").replaceChildren(...dinner.ingredients.map((ingredient) => {
      const id = ingredient.id ?? ingredient.ingredient;
      const original = source?.ingredients.find((item) => item.ingredient === id);
      const amount = servings === dinner.portions || !original ? ingredient.amount
        : Number(String(original.amount).replace(",", ".")) * servings / source.portions;
      const row = element("li", "recipe-ingredient");
      const image = element("span", "recipe-ingredient-art");
      image.append(productPic(id.startsWith("extra-") ? ingredient.name : id));
      row.append(image, element("span", "", ingredientDisplayName(ingredient)),
        element("strong", "", quantity(amount, ingredient.unit)));
      return row;
    }));
    const selected = from === "recommendations" && selection.includes(dinner.recipe_id);
    const canChoose = from === "recommendations" && !selected;
    action.hidden = !planned && !selected && !canChoose;
    const label = planned
      ? servings === dinner.portions ? "Открыть план" : "Сохранить порции в плане"
      : selected ? (servings !== dinner.portions ? "Сохранить порции" : "К выбранным блюдам")
      : selection.length >= selectionLimit() ? "Заменить одно из блюд" : "Выбрать блюдо";
    action.replaceChildren(icon("calendar"), document.createTextNode(label));
  }

  decrease.onclick = () => { servings -= 1; renderServings(); };
  increase.onclick = () => { servings += 1; renderServings(); };
  action.onclick = async () => {
    if (busy) return;
    if (planned && servings !== dinner.portions) {
      action.disabled = true;
      const portions = {...choices.portions, [dinner.id]: servings};
      const saved = await update({...choices, portions}, errorTarget);
      action.disabled = false;
      if (!saved || !dialog.open) return;
    }
    dialog.close();
    if (planned) {
      if (from === "menu") $("menu-title").focus();
      else location.hash = "menu";
    } else if (selection.includes(dinner.recipe_id) && servings === dinner.portions) {
      $("jump-selection").click();
    } else if (from === "recommendations") {
      toggleRecipe(dinner.recipe_id, servings);
    }
  };

  renderServings();
  recipeTrigger = trigger;
  dialog.showModal();
  dialog.scrollTop = 0;
}

function openReplacement(base, dinner) {
  if (busy) return;
  const dialog = $("replacement-dialog");
  const form = $("replacement-form");
  const confirm = $("replacement-confirm");
  const recipes = replacementRecipes(base, dinner)
    .filter((id) => id !== dinner.recipe_id)
    .map((id) => plan.recipes.find((recipe) => recipe.id === id)).filter(Boolean);
  const options = recipes.map((recipe, index) => {
    const option = element("label", "recipe-option");
    const input = element("input", "recipe-option-radio");
    input.type = "radio";
    input.name = "recipe";
    input.value = recipe.id;
    input.checked = index === 0;
    option.append(photo(recipe.id), element("span", "recipe-option-name", recipe.name), input);
    return option;
  });
  $("recipe-options").replaceChildren(...options);
  showError($("replacement-error"));
  confirm.disabled = !options.length;
  form.onsubmit = async (event) => {
    event.preventDefault();
    const recipeId = new FormData(form).get("recipe");
    if (busy || !recipes.some((recipe) => recipe.id === recipeId)) return;
    const next = choices.profile
      ? {...choices, recipes: {...choices.recipes, [base.id]: recipeId}, replacement: null}
      : {...choices, replacement: recipeId === base.recipe ? null : {dinner_id: base.id, recipe_id: recipeId}};
    confirm.disabled = true;
    const saved = await update(next, $("replacement-error"));
    confirm.disabled = false;
    if (saved && dialog.open) {
      dialog.close();
      ($(`${dinner.id}-change`) ?? $("menu-title")).focus();
    }
  };
  dialog.showModal();
}

function renderRetailers() {
  const basket = currentBasket();
  const leaders = basket.lowest_goods_subtotal_retailers;
  const retailerLogo = {"Пятёрочка": "pyaterochka", "Магнит": "magnit"};
  const retailers = basket.retailers.map((retailer) => {
    const isActive = retailer.retailer === activeRetailer;
    const complete = retailer.status === "complete";
    const item = button("retailer-option", "", () => {
      activeRetailer = retailer.retailer;
      renderRetailers();
      renderGrocery();
      $("retailer-options").querySelector('[aria-pressed="true"]').focus({preventScroll: true});
      document.dispatchEvent(new Event("edapro:shopping"));
    });
    item.setAttribute("aria-pressed", String(isActive));
    item.setAttribute("aria-controls", "grocery");
    const logo = retailerLogo[retailer.retailer] ? element("img", "retailer-logo") : icon("cart");
    if (retailerLogo[retailer.retailer]) {
      logo.src = `/static/ref-pantry-${retailerLogo[retailer.retailer]}.webp`;
      logo.alt = "";
    }
    const copy = element("span", "retailer-copy");
    const total = element("strong", complete ? "retailer-price" : "retailer-price is-unknown",
      complete ? price(retailer.goods_subtotal_kopecks) : "Нет полной суммы");
    copy.append(element("span", "retailer-name", retailer.retailer), total);
    if (!complete) {
      const needed = retailer.ingredients.filter(row => row.status !== "covered_by_pantry");
      const known = needed.filter(row => row.cost_kopecks != null).length;
      copy.append(element("span", "retailer-extra", known
        ? `${known} из ${needed.length} · ${price(retailer.known_subtotal_kopecks)}` : "Нет цен по списку"));
    }
    const delta = result.replacement?.goods_subtotal_delta_kopecks.find((entry) => entry.retailer === retailer.retailer);
    if (delta?.delta_kopecks != null) {
      const sign = delta.delta_kopecks > 0 ? "+" : delta.delta_kopecks < 0 ? "−" : "";
      copy.append(element("span", "retailer-extra", `Замена ${sign}${price(Math.abs(delta.delta_kopecks))}`));
    }
    const indicator = element("span", "retailer-radio");
    indicator.setAttribute("aria-hidden", "true");
    item.append(logo, copy, indicator);
    return item;
  });
  $("retailer-options").replaceChildren(...retailers);
  $("comparison-note").textContent = basket.retailers.length < 2 ? "" : basket.status !== "compared"
    ? "Для сравнения нужны цены на все продукты хотя бы в двух сетях."
    : leaders.length > 1 ? "Суммы корзин равны." : "";
}

function packagedLine(item, pack) {
  const row = element("li", "package-row");
  const text = element("div", "");
  text.append(
    element("strong", "package-count", `${pack.count} × ${quantity(pack.amount_per_package, item.unit)}`),
    element("small", "package-name", pack.product_name),
  );
  if (pack.source?.startsWith("https://")) {
    const link = element("a", "text-link", "Источник ↗");
    Object.assign(link, {href:pack.source, target:"_blank", rel:"noopener noreferrer"});
    text.append(link);
  }
  row.append(text, element("span", "package-cost", price(pack.cost_kopecks)));
  return row;
}

function groceryPackageDetails(item) {
  const row = element("li", "grocery-package-detail");
  const heading = element("div", "grocery-row-head");
  heading.append(element("h4", "", item.name));
  if (item.status === "unknown") {
    heading.append(element("span", "unknown", "Цена неизвестна"));
    row.append(heading, element("p", "grocery-usage", `Нужно купить ${quantity(item.to_buy, item.unit)}`));
    return row;
  }
  const packages = element("ul", "package-list");
  packages.append(...item.packages.map((pack) => packagedLine(item, pack)));
  const info = element("p", "grocery-usage", `Нужно купить ${quantity(item.to_buy, item.unit)} · Останется ${quantity(item.leftover, item.unit)}`);
  row.append(heading, packages, info);
  return row;
}

const groceryGroups = [
  {name: "Мясо и яйца", icon: "chicken", ids: ["chicken", "eggs"]},
  {name: "Овощи", icon: "carrot", ids: ["carrot", "onion", "potatoes", "mushrooms", "peas"]},
  {name: "Бакалея", icon: "rice", ids: ["rice", "oil", "lentils", "pasta", "tomatoes", "white-beans", "buckwheat"]},
  {name: "Другие продукты", icon: "bread", ids: []},
];
const groceryProductForms = {one: "продукт", few: "продукта", many: "продуктов"};
const shoppingStorageKey = "edapro.shopping.checklist.v1";
const groceryMarks = new Set(loadGroceryMarks());

function loadGroceryMarks() {
  try {
    const entries = JSON.parse(localStorage.getItem(shoppingStorageKey) ?? "[]");
    return Array.isArray(entries) ? entries.filter((entry) => typeof entry === "string") : [];
  } catch {
    return [];
  }
}

function saveGroceryMarks() {
  try {
    localStorage.setItem(shoppingStorageKey, JSON.stringify([...groceryMarks]));
  } catch {
    // The current page still retains its marks.
  }
}

function shoppingRetailer() {
  const retailers = currentBasket().retailers;
  return retailers.find((item) => item.retailer === activeRetailer) ?? retailers[0];
}

function groceryMarkKey(retailer, item) {
  const dinners = currentBasket().dinners.map(({id, recipe_id, portions}) => [id, recipe_id, portions]);
  const packages = item.packages.map(({product_id, sku, count, amount_per_package}) => [product_id, sku, count, amount_per_package]);
  return JSON.stringify([plan.version, dinners, retailer.retailer, item.id, item.to_buy, packages]);
}

function groceryRow(retailer, item) {
  const row = element("li", "grocery-row");
  const label = element("label", "grocery-check-row");
  const checkbox = element("input", "grocery-checkbox");
  const key = groceryMarkKey(retailer, item);
  const name = ingredientDisplayName(item);
  checkbox.type = "checkbox";
  checkbox.value = key;
  checkbox.checked = groceryMarks.has(key);
  checkbox.addEventListener("change", () => {
    if (checkbox.checked) groceryMarks.add(key);
    else groceryMarks.delete(key);
    saveGroceryMarks();
    renderShoppingActions();
    document.dispatchEvent(new Event("edapro:shopping"));
  });
  const amount = item.purchased ?? item.to_buy;
  const copy = element("span", "grocery-product-name", name);
  if (item.status === "unknown") copy.append(element("small", "grocery-price-missing", "Цена неизвестна"));
  label.append(checkbox, productPic(item.id.startsWith("extra-") ? item.name : item.id), copy, element("strong", "grocery-amount", quantity(amount, item.unit)));
  row.append(label);
  for (const pack of item.packages) {
    const source = element("a", "sku-link", pack.product_name + " · " + price(pack.cost_kopecks) + " ↗");
    Object.assign(source, {href:pack.source, target:"_blank", rel:"noopener noreferrer"});
    row.append(source);
  }
  return row;
}

function renderShoppingActions() {
  const controls = [...$("grocery").querySelectorAll(".grocery-checkbox")];
  const count = controls.filter(({checked}) => checked).length;
  const all = count === controls.length;
  $("shopping-actions").hidden = !controls.length;
  $("shopping-mark-label").textContent = all ? "Снять все отметки" : "Отметить всё купленным";
  $("shopping-reset").hidden = !count || all;
  $("shopping-status").textContent = count ? `Куплено: ${count} из ${controls.length}` : "Покупки пока не отмечены.";
  $("shopping-status").classList.toggle("edapro-sr-only", count === 0);
}

function markShoppingItems(checked) {
  const controls = [...$("grocery").querySelectorAll(".grocery-checkbox")];
  for (const control of controls) {
    control.checked = checked;
    if (checked) groceryMarks.add(control.value);
    else groceryMarks.delete(control.value);
  }
  saveGroceryMarks();
  renderShoppingActions();
  document.dispatchEvent(new Event("edapro:shopping"));
}

function renderGrocery() {
  const retailer = shoppingRetailer();
  const toBuy = retailer.ingredients.filter((item) => item.status !== "covered_by_pantry");
  const covered = retailer.ingredients.filter((item) => item.status === "covered_by_pantry");
  $("shopping-count").textContent = countLabel(toBuy.length, groceryProductForms);
  const subtotal = retailer.goods_subtotal_kopecks;
  $("shopping-total").textContent = subtotal === null ? "Цена неполная" : price(subtotal);
  $("shopping-total").classList.toggle("is-unknown", subtotal === null);
  $("shopping-meta").textContent = planSummary();
  const title = element("h2", "edapro-sr-only", "Что купить");
  title.id = "grocery-heading";
  $("grocery").replaceChildren(title);
  const matched = new Set();
  for (const group of groceryGroups) {
    const items = toBuy.filter((item) => !matched.has(item.id) && (!group.ids.length || group.ids.includes(item.id)));
    if (!items.length) continue;
    items.forEach(({id}) => matched.add(id));
    const block = element("section", "grocery-group");
    const heading = element("h3", "grocery-group-title", group.name);
    heading.prepend(productPic(group.icon));
    const list = element("ul", "grocery-list");
    list.append(...items.map((item) => groceryRow(retailer, item)));
    block.append(heading, list);
    $("grocery").append(block);
  }
  if (!toBuy.length) $("grocery").append(element("p", "grocery-empty", "Для выбранных блюд всё уже есть дома."));
  const packages = element("ul", "grocery-package-list");
  packages.append(...toBuy.map(groceryPackageDetails));
  $("shopping-packages").replaceChildren(packages);
  if (covered.length) {
    const alreadyHave = element("details", "covered-items");
    alreadyHave.append(element("summary", "", `Уже есть дома · ${covered.length}`));
    const items = element("ul", "covered-list");
    covered.forEach((item) => {
      const row = element("li", "");
      row.append(element("span", "", item.name), element("strong", "", quantity(item.pantry_used, item.unit)));
      items.append(row);
    });
    alreadyHave.append(items);
    $("shopping-packages").append(alreadyHave);
  }
  renderShoppingActions();
}

function render() {
  renderMenu();
  renderFavorites();
  renderHomePlan();
  renderPantry();
  const validMarks = new Set(currentBasket().retailers.flatMap((retailer) => retailer.ingredients
    .filter((item) => item.status !== "covered_by_pantry").map((item) => groceryMarkKey(retailer, item))));
  const previousMarks = groceryMarks.size;
  for (const key of groceryMarks) if (!validMarks.has(key)) groceryMarks.delete(key);
  if (previousMarks !== groceryMarks.size) saveGroceryMarks();
  const empty = !currentBasket().dinners.length;
  $("empty-shopping").hidden = !empty;
  document.querySelector(".shopping-hero").hidden = empty;
  document.querySelector(".shopping-panel").hidden = empty;
  document.querySelector(".dashboard-comparison").hidden = empty;
  renderRetailers();
  renderGrocery();
  document.dispatchEvent(new Event("edapro:menu"));
}

$("open-pantry").addEventListener("click", openPantry);
$("pantry-search").addEventListener("input", filterPantryFields);
$("pantry-search").addEventListener("keydown", (event) => {
  if (event.key === "Enter") event.preventDefault();
});
$("pantry-fields").addEventListener("invalid", (event) => {
  if (!event.target.closest(".pantry-field").hidden) return;
  $("pantry-search").value = "";
  filterPantryFields();
}, true);
$("shopping-mark-all").addEventListener("click", () => {
  markShoppingItems(Boolean($("grocery").querySelector(".grocery-checkbox:not(:checked)")));
});
$("shopping-reset").addEventListener("click", () => {
  markShoppingItems(false);
  $("shopping-mark-all").focus();
});
let shoppingPreviousView = document.body.dataset.view;
document.addEventListener("edapro:view", ({detail}) => {
  if (detail.view === "shopping" && !["shopping", "prices"].includes(shoppingPreviousView)) $("shopping-back").href = `#${shoppingPreviousView}`;
  shoppingPreviousView = detail.view;
});
for (const id of ["notifications-shopping", "notifications-pantry"]) {
  $(id).addEventListener("click", () => $("site-notifications").hidePopover());
}
$("recipe-profile").addEventListener("click", () => $("recipe-dialog").close());
$("reset-menu").addEventListener("click", () => {
  if (busy) return;
  groceryMarks.clear();
  saveGroceryMarks();
  choices = initialChoices;
  result = initialResult;
  selectDefaultRetailer();
  showError($("feedback"));
  render();
  showStorageStatus(menuStorage.clear(), true);
});
$("pantry-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy) return;
  const form = event.currentTarget;
  const pantry = Object.fromEntries(new FormData(form));
  for (const id of Object.keys(pantry)) pantry[id] ||= "0";
  $("pantry-save").disabled = true;
  const saved = await update({...choices, pantry}, $("pantry-error"));
  $("pantry-save").disabled = false;
  if (saved && $("pantry-dialog").open) $("pantry-dialog").close();
});
for (const control of document.querySelectorAll(".close-dialog")) {
  control.addEventListener("click", () => control.closest("dialog").close());
}
$("recipe-dialog").addEventListener("close", () => {
  if (recipeTrigger?.isConnected) recipeTrigger.focus();
  else if (document.body.dataset.view === "menu") $("menu-title").focus();
  recipeTrigger = null;
});

async function start() {
  try {
    const payload = await request();
    plan = payload.plan;
    initialResult = payload.result;
    result = initialResult;
    const saved = menuStorage.load(plan.version);
    let storageAvailable = saved.available;
    if (saved.choices) {
      // Keep pantry and settings when retiring the old built-in recipes.
      const valid = new Set(plan.recipes.map(r => r.id));
      const stock = Object.fromEntries(Object.entries(saved.choices.pantry ?? {})
        .filter(([key]) => plan.ingredients.some(row => row.id === key)));
      saved.choices.pantry = stock;
      if (saved.choices.recipes) {
        const recipes = Object.fromEntries(Object.entries(saved.choices.recipes).filter(([,id]) => valid.has(id)));
        saved.choices = Object.keys(recipes).length
          ? {...saved.choices, recipes, replacement:valid.has(saved.choices.replacement?.recipe_id) ? saved.choices.replacement : null}
          : {...initialChoices, pantry:stock};
      } else saved.choices = {...initialChoices, pantry:stock};
      try {
        result = (await request(saved.choices)).result;
        choices = saved.choices;
        menuStorage.save(plan.version, choices);
      } catch (error) {
        if (error.status === 400) {
          storageAvailable = menuStorage.clear();
        } else {
          showError($("feedback"), "Не удалось восстановить сохранённое меню. Выберите блюда заново.");
        }
      }
    }
    selectDefaultRetailer();
    showStorageStatus(storageAvailable);
    render();
  } catch {
    showError($("feedback"), "Не удалось загрузить меню. Обновите страницу, чтобы повторить попытку.");
  } finally {
    $("loading").hidden = true;
  }
}

start();
