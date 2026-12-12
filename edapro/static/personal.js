"use strict";

const views = ["home", "preferences", "recommendations", "menu", "shopping", "pantry", "foodie", "library", "prices"];
const workspaceViews = ["menu", "shopping", "pantry"];
const stores = {};
const defaultProfile = {stores: ["magnit", "vkusvill"], budget: 700, servings: 2, exclude_ingredients: [], max_minutes: 35};
const featuredExclusions = new Map([["eggs", "Яйца"], ["chicken", "Курица"], ["rice", "Рис"]]);
const dishForms = {one: "блюдо", few: "блюда", many: "блюд"};
const form = $("preferences-form");

let view;
let profile = defaultProfile;
let manualSelection = null;
let selection = [];
let recipeServings = {};
let recommendations;
let preview;
let recommendationKey;
let recommendationRequest;
let previewRequest;
let applying = false;
let initialized = false;
let preferenceTarget;

function showView(focusHeading = false) {
  const hash = location.hash.slice(1);
  const next = views.includes(hash) ? hash : "home";
  const changed = view !== next;
  if (changed && next === "preferences") {
    const back = views.includes(view) && view !== "preferences" ? view : "home";
    $("preferences-back").href = `#${back}`;
  }
  view = next;
  document.body.dataset.view = view;
  for (const id of views) $(id).hidden = id !== view;
  $("workspace").hidden = !workspaceViews.includes(view) || !result;
  const activeNav = ["menu", "library"].includes(view) ? "recommendations" : view === "prices" ? "shopping" : view;
  for (const link of document.querySelectorAll("[data-nav]")) {
    if (link.dataset.nav === activeNav) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (changed) {
    $("site-notifications").hidePopover();
    document.dispatchEvent(new CustomEvent("edapro:view", {detail: {view}}));
  }
  if (changed && focusHeading) {
    const field = view === "preferences" && preferenceTarget ? $(preferenceTarget) : null;
    preferenceTarget = undefined;
    const heading = $(`${view}-title`);
    if (heading?.getClientRects().length) heading.focus({preventScroll: true});
    requestAnimationFrame(() => {
      if (field) {
        field.focus({preventScroll: true});
        field.scrollIntoView({block: "center", behavior: "instant"});
      } else {
        window.scrollTo({top: 0, behavior: "instant"});
      }
    });
  }
  if (view === "recommendations" && initialized) getRecommendations();
}

function storedProfile() {
  const saved = menuStorage.loadDraft(plan.version);
  const configured = saved?.profile ?? choices.profile;
  if (configured) {
    const supportedStores = [...new Set(configured.stores)].filter((id) => Object.hasOwn(stores, id));
    if (supportedStores.length) {
      profile = {
        ...configured,
        stores: supportedStores,
        exclude_ingredients: plan.ingredients.filter(({id}) => configured.exclude_ingredients.includes(id)).map(({id}) => id),
      };
    }
  }
  if (saved) {
    manualSelection = saved.selection;
    for (const {id} of plan.recipes) {
      const n = saved.servings[id];
      if (Number.isInteger(n) && n > 0 && n <= 100) recipeServings[id] = n;
    }
  }
  else if (choices.recipes) manualSelection = Object.values(choices.recipes);
}

function updateExclusionCount() {
  const count = form.querySelectorAll('[name="exclude_ingredients"]:checked').length;
  $("exclusion-count").textContent = count ? `· ${count}` : "";
}

function updatePreferenceControls() {
  for (const control of form.querySelectorAll("[data-step-field]")) {
    const field = $(control.dataset.stepField);
    const boundary = Number(control.dataset.change) < 0 ? field.min : field.max;
    control.disabled = boundary !== "" && field.valueAsNumber === Number(boundary);
  }
  for (const control of form.querySelectorAll("[data-minutes]")) {
    control.setAttribute("aria-pressed", String(Number(control.dataset.minutes) === $("recipe-limit").valueAsNumber));
  }
}

function initializePreferences() {
  Object.assign(stores, plan.stores ?? {pyaterochka: "Пятёрочка", magnit: "Магнит"});
  const colors = {lenta:"#164d9b", metro:"#12437c", globus:"#cb6120", ashan:"#d12f38",
    chizhik:"#966500", perekrestok:"#0a8c45", svetofor:"#b33638", okey:"#bf262e", vkusvill:"#2b8c31"};
  form.querySelector(".store-choices").replaceChildren(...Object.entries(stores).map(([id, name]) => {
    const row = element("label", "store-choice");
    const input = element("input", "");
    Object.assign(input, {type:"checkbox", name:"stores", value:id});
    const logo = colors[id] ? element("b", "store-initial", id === "vkusvill" ? "ВВ" : name[0]) : element("img", "");
    if (colors[id]) logo.style.backgroundColor = colors[id];
    else logo.src = "/static/ref-pantry-" + id + ".webp";
    logo.setAttribute("aria-hidden", "true");
    row.append(input, logo, element("span", "", name), element("span", "planner-status-dot"));
    return row;
  }));
  storedProfile();
  for (const control of form.querySelectorAll('[name="stores"]')) {
    control.checked = profile.stores.includes(control.value);
  }
  $("people-count").value = profile.servings;
  $("menu-budget").value = profile.budget;
  $("recipe-limit").value = profile.max_minutes;
  const orderedIngredients = [
    ...[...featuredExclusions.keys()].map((id) => plan.ingredients.find((item) => item.id === id)).filter(Boolean),
    ...plan.ingredients.filter(({id}) => !id.startsWith("extra-") && !featuredExclusions.has(id)),
  ];
  const exclusions = orderedIngredients.map(({id, name}) => {
    const label = element("label", "exclude-choice");
    const input = element("input", "");
    input.type = "checkbox";
    input.name = "exclude_ingredients";
    input.value = id;
    input.checked = profile.exclude_ingredients.includes(id);
    label.append(input, productPic(id), element("span", "exclude-name", featuredExclusions.get(id) ?? name));
    label.append(element("span", "planner-status-dot"));
    label.lastChild.setAttribute("aria-hidden", "true");
    return label;
  });
  $("exclude-choices").replaceChildren(...exclusions);
  $("toggle-exclusions").hidden = exclusions.length <= 3;
  updateExclusionCount();
  updatePreferenceControls();
  $("find-menu").disabled = false;
  initialized = true;
}

function saveDraft() {
  menuStorage.saveDraft(plan.version, profile, manualSelection, recipeServings);
}

function renderProfileSummary() {
  const people = profile.servings === 1 ? "1 человек" : `${profile.servings} чел.`;
  const excluded = plan.ingredients.filter(({id}) => profile.exclude_ingredients.includes(id)).map(({name}) => name.toLowerCase());
  const summary = [people, `до ${money.format(profile.budget)}`, `до ${profile.max_minutes} мин`, profile.stores.map((id) => stores[id]).join(", ")];
  if (excluded.length) summary.push(`без продуктов (${excluded.join(", ")})`);
  $("profile-summary").textContent = summary.join(" · ");
  $("filter-portions").textContent = countLabel(profile.servings, portionForms);
  $("filter-time").textContent = `До ${profile.max_minutes} мин`;
  $("filter-budget").textContent = `До ${money.format(profile.budget)}`;
}

function showEmpty(title, message, retry = false) {
  $("recommendations-empty").hidden = false;
  $("recommendations-content").hidden = true;
  $("empty-title").textContent = title;
  $("empty-message").textContent = message;
  $("retry-recommendations").hidden = !retry;
}

function selectionLimit() {
  return plan.dinners.length;
}

function menuSettings() {
  const recipes = Object.fromEntries(selection.map((id, index) => [plan.dinners[index].id, id]));
  const portions = Object.fromEntries(Object.entries(recipes).filter(([, id]) => recipeServings[id])
    .map(([slot, id]) => [slot, recipeServings[id]]));
  return {profile, recipes, portions, pantry: choices.pantry, replacement: null};
}

function openSuggestedRecipe(id, trigger) {
  const recipe = plan.recipes.find((item) => item.id === id);
  const servings = recipeServings[id] ?? profile.servings;
  const ingredients = recipe.ingredients.map((item) => {
    const ingredient = plan.ingredients.find((entry) => entry.id === item.ingredient);
    const amount = Number(String(item.amount).replace(",", ".")) * servings / recipe.portions;
    return {...item, amount, name: ingredient.name};
  });
  openRecipe({...recipe, ingredients, recipe_id: id, portions: servings}, trigger);
}

function renderRecommendations() {
  const cards = recommendations.recipes.map((dish) => {
    const article = element("article", "recommendation-card");
    article.dataset.recipeId = dish.id;
    const body = element("div", "recommendation-body");
    const duration = element("span", "recommendation-duration", `${dish.minutes} мин`);
    duration.prepend(icon("timer"));
    const cost = element("span", "dish-quote", dish.price_kopecks == null ? "Нет полной цены" : `${price(dish.price_kopecks)} отдельно`);
    if (dish.price_kopecks == null) {
      const c = dish.coverage;
      cost.textContent = c?.known ? price(c.subtotal) + " за " + c.known + " из " + c.needed + " поз." : "Только список покупок";
      if (c?.known) cost.title = c.store + " · часть продуктов без цены";
    }
    cost.id = `dish-cost-${dish.id}`;
    const choose = button("recommendation-choice", "", () => toggleRecipe(dish.id));
    choose.dataset.choice = dish.id;
    choose.dataset.dishName = dish.name;
    const recipe = button("recommendation-recipe", dish.name, (event) => openSuggestedRecipe(dish.id, event.currentTarget));
    recipe.title = cost.textContent;
    recipe.setAttribute("aria-label", `Рецепт. ${dish.name}`);
    recipe.setAttribute("aria-haspopup", "dialog");
    recipe.setAttribute("aria-describedby", cost.id);
    const heading = element("h2", "");
    heading.append(recipe);
    body.append(heading, choose, cost);
    const cover = photo(dish.id);
    cover.addEventListener("click", () => recipe.click());
    article.append(cover, duration, body);
    return article;
  });
  $("recommendation-feed").replaceChildren(...cards);
}

function renderSelection() {
  const limit = selectionLimit();
  for (const control of $("recommendation-feed").querySelectorAll("[data-choice]")) {
    const added = selection.includes(control.dataset.choice);
    control.setAttribute("aria-pressed", String(added));
    const swap = !added && selection.length >= limit;
    const action = added ? "Убрать из выбора" : swap ? "Заменить выбранное блюдо" : "Выбрать блюдо";
    control.setAttribute("aria-label", action + ". " + control.dataset.dishName);
    control.title = action;
    control.replaceChildren(icon(added ? "check" : swap ? "swap" : "plus"));
    control.disabled = applying;
  }
  $("selection-count").textContent = `Выбрано ${countLabel(selection.length, dishForms)}`;
  $("selection-list").replaceChildren(...selection.map((id) => {
    const item = element("li", "", recommendations.recipes.find((recipe) => recipe.id === id).name);
    item.prepend(icon("check"));
    return item;
  }));
  const cost = $("selection-cost");
  $("apply-menu").disabled = applying || !selection.length || !["ok", "no_prices"].includes(preview?.status);
  $("selection-note").hidden = !selection.length;
  if (!selection.length) {
    cost.textContent = "Выберите хотя бы одно блюдо.";
  } else if (!preview) {
    cost.textContent = "Считаем покупки…";
  } else {
    const details = preview.total_kopecks == null
      ? [element("p", "selection-note", preview.message)]
      : [element("strong", "", price(preview.total_kopecks)), element("span", "selection-store", preview.retailer),
        element("span", "planner-sr", `Покупки в сети «${preview.retailer}»`)];
    if (preview.status === "over_budget") details.push(element("p", "selection-note over-budget", preview.message));
    cost.replaceChildren(...details);
  }
}

async function previewSelection() {
  previewRequest?.abort();
  preview = null;
  showError($("selection-error"));
  renderSelection();
  if (!selection.length) return;
  const controller = new AbortController();
  previewRequest = controller;
  try {
    const payload = await request(menuSettings(), "/api/menu", controller.signal);
    if (controller.signal.aborted) return;
    preview = payload.result.personalization;
    renderSelection();
  } catch (error) {
    if (controller.signal.aborted) return;
    $("selection-cost").textContent = "Сумма недоступна";
    showError($("selection-error"), error instanceof TypeError ? "Не удалось пересчитать покупки. Измените выбор или повторите подбор." : error.message);
  }
}

function toggleRecipe(id, servings) {
  if (applying) return;
  if (!selection.includes(id) && selection.length >= selectionLimit()) {
    const dialog = $("swap-choice");
    const next = recommendations.recipes.find(r => r.id === id);
    $("swap-next").textContent = "Добавить «" + next.name + "» вместо одного из выбранных блюд";
    $("swap-items").replaceChildren(...selection.map(old => {
      const row = button("saved-recipe", "", () => {
        dialog.close();
        selection = selection.map(r => r === old ? id : r);
        commitSelection(id, servings);
      });
      row.append(photo(old), element("span", "", recommendations.recipes.find(r => r.id === old).name), icon("swap"));
      return row;
    }));
    dialog.showModal();
    return;
  }
  if (!selection.includes(id)) selection = [...selection, id];
  else if (!servings) selection = selection.filter(recipe => recipe !== id);
  commitSelection(id, servings);
}

function commitSelection(id, servings) {
  if (servings) recipeServings[id] = servings;
  manualSelection = selection;
  saveDraft();
  previewSelection();
}

let libraryChoice;
function selectFromLibrary(id) {
  libraryChoice = id;
  recommendationKey = null;
  location.hash = "recommendations";
}

async function getRecommendations(force = false) {
  const key = JSON.stringify([profile, choices.pantry]);
  if (key === recommendationKey && !force) return;
  recommendationKey = key;
  recommendationRequest?.abort();
  previewRequest?.abort();
  const controller = new AbortController();
  recommendationRequest = controller;
  renderProfileSummary();
  $("recommendations-loading").hidden = false;
  $("recommendations-empty").hidden = true;
  $("recommendations-content").hidden = true;
  $("jump-selection").hidden = true;
  try {
    const payload = await request({...profile, pantry: choices.pantry}, "/api/recommendations", controller.signal);
    if (controller.signal.aborted) return;
    recommendations = payload;
    const requested = libraryChoice;
    libraryChoice = null;
    if (payload.status === "no_matches") {
      showEmpty("Блюда не найдены", payload.message);
      return;
    }
    const eligible = payload.recipes.map(({id}) => id);
    const suggested = Object.values(payload.selected_recipes);
    selection = manualSelection === null ? suggested : [...new Set(manualSelection)].filter((id) => eligible.includes(id)).slice(0, selectionLimit());
    if (manualSelection?.length && !selection.length) selection = suggested;
    if (manualSelection !== null) {
      manualSelection = selection;
      saveDraft();
    }
    renderRecommendations();
    $("recommendations-content").hidden = false;
    $("jump-selection").hidden = false;
    if (!selection.some(id => recipeServings[id]) && JSON.stringify(selection) === JSON.stringify(suggested)) {
      showError($("selection-error"));
      preview = payload;
      renderSelection();
    } else {
      previewSelection();
    }
    if (requested && eligible.includes(requested)) {
      if (!selection.includes(requested)) toggleRecipe(requested);
      $("selection-title").scrollIntoView({block:"center"});
    } else if (requested) {
      showError($("selection-error"), "Рецепт не подходит по времени или исключённым продуктам. Проверьте настройки.");
      $("selection-error").scrollIntoView({block:"center"});
    }
  } catch (error) {
    if (controller.signal.aborted) return;
    showEmpty("Не удалось подобрать блюда", error instanceof TypeError ? "Проверьте подключение и попробуйте ещё раз." : error.message, true);
  } finally {
    if (!controller.signal.aborted) $("recommendations-loading").hidden = true;
  }
}

form.addEventListener("change", (event) => {
  if (event.target.name === "stores") showError($("preferences-error"));
  if (event.target.name === "exclude_ingredients") updateExclusionCount();
});

form.addEventListener("input", (event) => {
  if (event.target.type === "number") updatePreferenceControls();
});

for (const control of form.querySelectorAll("[data-step-field]")) {
  control.addEventListener("click", () => {
    const field = $(control.dataset.stepField);
    const step = Number(control.dataset.change);
    const next = (Number.isFinite(field.valueAsNumber) ? field.valueAsNumber : Number(field.min)) + step;
    field.value = Math.min(field.max === "" ? Infinity : Number(field.max), Math.max(Number(field.min), Number(next.toFixed(2))));
    updatePreferenceControls();
    if (control.disabled) field.focus();
  });
}

for (const control of form.querySelectorAll("[data-minutes]")) {
  control.addEventListener("click", () => {
    $("recipe-limit").value = control.dataset.minutes;
    updatePreferenceControls();
  });
}

$("toggle-exclusions").addEventListener("click", (event) => {
  const control = event.currentTarget;
  const expanded = control.getAttribute("aria-expanded") === "false";
  $("exclude-choices").classList.toggle("is-expanded", expanded);
  control.setAttribute("aria-expanded", String(expanded));
  control.setAttribute("aria-label", expanded ? "Свернуть список продуктов" : "Показать все продукты");
});

for (const link of $("recommendations").querySelectorAll("[data-preference-target]")) {
  link.addEventListener("click", (event) => {
    if (!(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)) preferenceTarget = link.dataset.preferenceTarget;
  });
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const data = new FormData(form);
  const selectedStores = data.getAll("stores");
  if (!selectedStores.length) {
    showError($("preferences-error"), "Выберите хотя бы один магазин.");
    form.querySelector('[name="stores"]').focus();
    return;
  }
  if (profile.servings !== Number(data.get("servings"))) recipeServings = {};
  profile = {
    stores: selectedStores,
    budget: Number(data.get("budget")),
    servings: Number(data.get("servings")),
    exclude_ingredients: data.getAll("exclude_ingredients"),
    max_minutes: Number(data.get("max_minutes")),
  };
  showError($("preferences-error"));
  saveDraft();
  recommendationKey = undefined;
  location.hash = "recommendations";
});

$("retry-recommendations").addEventListener("click", () => getRecommendations(true));
$("jump-selection").addEventListener("click", () => {
  $("selection-title").scrollIntoView({block: "start"});
  $("selection-title").focus({preventScroll: true});
});
$("apply-menu").addEventListener("click", async () => {
  if (applying || busy || !["ok", "no_prices"].includes(preview?.status)) return;
  const selected = selection;
  const appliedProfile = profile;
  applying = true;
  renderSelection();
  const applied = await update(menuSettings(), $("selection-error"));
  applying = false;
  if (applied && profile === appliedProfile) {
    manualSelection = selected;
    saveDraft();
    if (view === "recommendations") location.hash = "menu";
  }
  if (recommendations && !$("recommendations-content").hidden) renderSelection();
});

document.addEventListener("edapro:menu", () => {
  if (!initialized) initializePreferences();
  showView();
});
window.addEventListener("hashchange", () => showView(true));
$("skip-link").addEventListener("click", (event) => {
  event.preventDefault();
  $(`${view}-title`)?.focus();
});
if (plan && !initialized) initializePreferences();
showView();
