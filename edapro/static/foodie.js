"use strict";

(() => {
  const page = $("foodie");
  if (!page) return;

  const maxTurns = 4;
  const maxMessageLength = 1000;
  const maxReplyLength = 2000;
  const timeLabel = new Intl.DateTimeFormat("ru-RU", {hour: "2-digit", minute: "2-digit"});
  const connectionLabels = {
    idle: "Проверяем подключение Фуди…",
    available: "Спроси Фуди о блюдах, меню или продуктах.",
    unavailable: "Для начала включи облачный ИИ",
    error: "Не удалось проверить подключение Фуди",
  };

  const turns = [];
  let connection = "idle";
  let checking = false;
  let sending = false;
  let saving;

  const shell = element("div", "foodie-shell");
  const header = element("header", "foodie-header");
  const back = link("foodie-round foodie-back", "#home", "На главную", "back");
  const identity = element("div", "foodie-identity");
  const title = element("h1", "", "Фуди");
  title.id = "foodie-title";
  title.tabIndex = -1;
  const identityText = element("div", "");
  identityText.append(title, element("p", "", "Помощник по питанию"));
  identity.append(foodieAvatar(), identityText);
  const navigation = element("details", "foodie-navigation");
  const navigationToggle = element("summary", "foodie-round");
  navigationToggle.setAttribute("aria-label", "Разделы ЕдаПро");
  navigationToggle.append(icon("checklist"));
  const navigationLinks = element("div", "foodie-navigation-links");
  navigationLinks.append(link("", "#preferences", "Параметры подбора", "settings"),
    link("", "#menu", "План питания", "utensils"), link("", "#pantry", "Запасы", "archive"));
  navigationLinks.addEventListener("click", (event) => {
    if (event.target.closest("a")) navigation.open = false;
  });
  navigation.append(navigationToggle, navigationLinks);
  header.append(back, identity, navigation);

  const scrollbox = element("div", "foodie-scroll");
  const intro = element("div", "foodie-intro");
  const connectionPanel = element("div", "foodie-bubble foodie-connection");
  const connectionText = element("p", "");
  connectionText.id = "foodie-connection";
  connectionText.setAttribute("role", "status");
  const recheck = button("foodie-apply foodie-recheck", "Проверить подключение", async () => {
    await checkStatus();
    if (!input.disabled && !page.hidden) input.focus();
  });
  let cloud = false;
  const opt = button("foodie-apply foodie-recheck", "Включить облачный ИИ", () => {
    cloud = !cloud;
    opt.textContent = cloud ? "Отключить ИИ" : "Включить облачный ИИ";
    syncControls();
    if (cloud) input.focus();
  });
  opt.id = "cloud-toggle";
  connectionPanel.append(connectionText, opt, recheck);
  const mascot = element("img", "foodie-chef");
  mascot.src = "/static/foodie-chef.webp";
  mascot.alt = "";
  intro.append(mascot, connectionPanel);

  const actions = element("nav", "foodie-quick");
  actions.setAttribute("aria-label", "Быстрые действия");
  const choose = link("foodie-quick-choice foodie-quick-primary", "#preferences", "Подобрать блюда", "chef-hat");
  const schedule = link("foodie-quick-choice", "#menu", "План", "calendar");
  actions.append(choose, schedule, link("foodie-quick-choice", "#shopping", "Покупки", "cart"));

  const history = element("div", "foodie-history");
  history.setAttribute("role", "log");
  history.setAttribute("aria-label", "Разговор с Фуди");
  const shortcuts = element("div", "foodie-shortcuts");
  shortcuts.append(link("", "#library", "Рецепты из «Еды»", "recipe-book"), link("", "#pantry", "Мои запасы", "fridge"));
  const planned = element("section", "foodie-planned");
  async function showCurrentPlan() {
    if (!result || page.hidden) return;
    if (!currentBasket().dinners.length) { planned.replaceChildren(); return; }
    const prices = element("div", "foodie-planned-prices");
    planned.replaceChildren(element("h2", "", "Сейчас в плане"), drawRecipes(currentBasket().dinners),
      prices, link("foodie-prices-link", "#prices", "Сравнить цены на продукты", "cart"));
    try {
      const data = await request(choices, "/api/showcase");
      if (!prices.isConnected) return;
      const complete = data.estimates.filter(store => store.total_kopecks != null);
      for (const store of complete.sort((a,b) => a.total_kopecks - b.total_kopecks).slice(0,2)) {
        const card = element("div", "");
        card.append(element("span", "", store.retailer), element("strong", "",
          store.total_kopecks == null ? "Нет итога" : "≈ " + price(store.total_kopecks)));
        prices.append(card);
      }
      prices.append(element("small", "", complete.length ? "По витринам без учёта адреса и доставки" : "Недостаточно цен для полной корзины"));
    } catch {
      prices.textContent = "Цены витрин временно недоступны";
    }
  }
  scrollbox.append(intro, actions, shortcuts, planned, history);

  const footer = element("footer", "foodie-footer");
  const activity = element("p", "foodie-activity");
  activity.setAttribute("role", "status");
  activity.hidden = true;
  const promptForm = element("form", "foodie-composer");
  const input = element("input", "foodie-input");
  input.type = "text";
  input.name = "message";
  input.maxLength = maxMessageLength;
  input.autocomplete = "off";
  input.autocapitalize = "sentences";
  input.enterKeyHint = "send";
  input.setAttribute("aria-label", "Запрос для Фуди");
  input.setAttribute("aria-describedby", connectionText.id);
  const submit = element("button", "foodie-round foodie-send");
  submit.type = "submit";
  submit.setAttribute("aria-label", "Отправить запрос");
  submit.append(icon("arrow"));
  promptForm.append(input, submit);
  promptForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!submit.disabled) send(input.value.trim());
  });
  input.addEventListener("input", syncControls);
  footer.append(activity, promptForm);
  shell.append(header, scrollbox, footer);
  page.append(shell);

  function link(className, hash, label, glyph) {
    const item = element("a", className, label);
    item.href = hash;
    if (glyph) item.prepend(icon(glyph));
    return item;
  }

  function foodieAvatar() {
    const avatar = icon("foodie");
    avatar.classList.add("foodie-avatar");
    return avatar;
  }

  function syncControls() {
    planned.hidden = cloud || connection === "available" || !result;
    opt.hidden = !cloud && (checking || connection === "available");
    opt.disabled = sending || Boolean(saving);
    const label = cloud ? "Pollinations. Отправляется текст текущего сообщения. Не указывай личные данные."
      : !opt.hidden ? "Включи ИИ, чтобы подобрать блюда или узнать цены. Текст запроса получит Pollinations. Не вводи личные данные." : connectionLabels[checking ? "idle" : connection];
    if (connectionText.textContent !== label) connectionText.textContent = label;
    recheck.hidden = cloud || connection !== "error";
    recheck.disabled = checking;
    input.disabled = (!cloud && (checking || connection !== "available")) || !initialized;
    input.readOnly = sending || saving;
    input.placeholder = input.disabled
      ? (connection === "available" && !checking ? "Загружаем настройки меню…" : "Сообщения пока недоступны")
      : "Напиши Фуди…";
    submit.disabled = input.disabled || input.readOnly || !input.value.trim();
    for (const turn of turns) {
      if (turn.proposal) syncProposal(turn.proposal);
    }
  }

  async function checkStatus() {
    if (page.hidden || checking) return;
    checking = true;
    syncControls();
    try {
      const status = await foodieRequest("status");
      if (typeof status?.available !== "boolean") throw new Error();
      connection = status.available ? "available" : "unavailable";
      if (status.available && !sending) showError(activity);
    } catch {
      connection = "error";
    } finally {
      checking = false;
      syncControls();
    }
  }

  async function foodieRequest(action, data) {
    if (cloud && action === "chat") {
      action = "resolve";
      data = {context:data, decision:await cloudDecision(data.message)};
    }
    const options = data ? {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(data),
    } : {signal: AbortSignal.timeout(6000)};
    const response = await fetch("/api/foodie/" + action, options);
    const payload = await response.json();
    if (!response.ok) {
      const error = new Error();
      error.code = payload?.code;
      throw error;
    }
    return payload;
  }

  function profileContext(value) {
    return {
      stores: value.stores,
      budget: value.budget,
      servings: value.servings,
      exclude_ingredients: value.exclude_ingredients,
      max_minutes: value.max_minutes,
    };
  }

  function knownEntries(items, values, allowed) {
    return Object.fromEntries(items.filter(({id}) => Object.hasOwn(values ?? {}, id) && allowed(values[id]))
      .map(({id}) => [id, values[id]]));
  }

  function pantryContext(value) {
    return knownEntries(plan.ingredients, value, (amount) => typeof amount === "string" || Number.isFinite(amount));
  }

  function menuContext(value) {
    const knownRecipe = (id) => plan.recipes.some((recipe) => recipe.id === id);
    const {replacement} = value;
    const menu = {
      pantry: pantryContext(value.pantry),
      portions: knownEntries(plan.dinners, value.portions, Number.isInteger),
      replacement: replacement && knownRecipe(replacement.recipe_id)
        && plan.dinners.some(({id}) => id === replacement.dinner_id)
        ? {dinner_id: replacement.dinner_id, recipe_id: replacement.recipe_id} : null,
    };
    if (value.profile) menu.profile = profileContext(value.profile);
    if (value.recipes) menu.recipes = knownEntries(plan.dinners, value.recipes, knownRecipe);
    return menu;
  }

  function revealLatest() {
    requestAnimationFrame(() => {
      if (!page.hidden) scrollbox.scrollTop = scrollbox.scrollHeight;
    });
  }

  function addTurn(message) {
    const node = element("section", "foodie-turn");
    const user = element("div", "foodie-user");
    user.append(element("p", "", message), element("span", "foodie-message-meta", timeLabel.format(Date.now())));
    node.append(user);
    history.append(node);
    return {message, node};
  }

  function drawRecipes(dinners) {
    const cards = element("div", "foodie-cards");
    for (const dinner of dinners) {
      if (dinner?.source === "eda") {
        const card = element("article", "foodie-card");
        const link = button("foodie-recipe", "", () => openLibraryRecipe(dinner.id));
        link.append(photo(dinner.id), element("strong", "foodie-card-name", dinner.name),
          element("span", "", "Рамблер/еда · " + dinner.minutes + " мин"));
        card.append(link);
        cards.append(card);
        continue;
      }
      if (!dinner?.cooking || !plan.recipes.some(({id}) => id === dinner.recipe_id)) continue;
      const card = element("article", "foodie-card");
      const recipe = button("foodie-recipe", "", (event) => openRecipe(dinner, event.currentTarget));
      recipe.setAttribute("aria-label", "Рецепт. " + dinner.name);
      recipe.setAttribute("aria-haspopup", "dialog");
      const duration = element("span", "foodie-card-time", dinner.cooking.minutes + " мин");
      duration.prepend(icon("clock"));
      recipe.append(photo(dinner.recipe_id), element("strong", "foodie-card-name", dinner.name), duration);
      card.append(recipe);
      cards.append(card);
    }
    return cards;
  }

  function drawAnalysis(analysis, results) {
    const basket = analysis?.replacement?.basket ?? analysis?.basket;
    if (!Array.isArray(basket?.retailers) || !basket.retailers.length) return;
    const prices = element("ul", "foodie-analysis-prices");
    for (const retailer of basket.retailers) {
      const total = Number.isFinite(retailer.goods_subtotal_kopecks)
        ? price(retailer.goods_subtotal_kopecks) : "Полная стоимость неизвестна";
      const entry = element("li", "");
      entry.append(element("span", "", retailer.retailer), element("strong", "", total));
      prices.append(entry);
    }
    const report = element("section", "foodie-analysis");
    report.append(element("h2", "", "Расчёт покупок"), prices);
    results.append(report);
  }

  function drawProposal(proposal, results, menu, baseProfile) {
    const calculation = proposal.result?.personalization;
    const dinners = proposal.result?.basket?.dinners;
    if (!proposal.choices?.profile || !proposal.choices.recipes || !Array.isArray(dinners)
        || !["ok", "over_budget", "no_prices"].includes(calculation?.status)) return null;
    const cards = drawRecipes(dinners);
    if (!cards.childElementCount) return null;

    const settings = menuContext(proposal.choices);
    if (JSON.stringify(settings.pantry) !== JSON.stringify(menu.pantry)) return null;
    const bar = element("div", "foodie-result-bar");
    const total = Number.isFinite(calculation.total_kopecks)
      ? "Корзина ≈ " + price(calculation.total_kopecks) : "Корзина · полная стоимость неизвестна";
    bar.append(element("p", "foodie-summary", total));
    const status = element("p", "foodie-summary foodie-status");
    status.setAttribute("role", "status");
    const calculationNote = element("p", "foodie-summary foodie-calculation", calculation.message);
    if (calculation.status !== "ok") calculationNote.classList.add("foodie-warning");
    const item = {settings, baseMenu: JSON.stringify(menu), baseProfile, status, applied: false,
      blocked: calculation.status === "over_budget"};
    item.apply = button("foodie-apply", "Применить к меню", () => applyProposal(item));
    item.menu = link("foodie-open-shopping", "#menu", "Открыть меню", "utensils");
    item.shopping = link("foodie-open-shopping", "#shopping", "Покупки", "cart");
    bar.append(item.apply, item.menu, item.shopping);
    results.append(cards, bar, calculationNote, status);
    showError(status);
    syncProposal(item);
    return item;
  }

  function proposalIsStale(item) {
    return item.baseMenu !== JSON.stringify(menuContext(choices))
      || item.baseProfile !== JSON.stringify(profileContext(profile));
  }

  function syncProposal(item) {
    const stale = saving !== item && proposalIsStale(item);
    item.apply.hidden = item.applied;
    item.apply.disabled = sending || saving || stale || item.blocked;
    item.menu.hidden = !item.applied;
    item.shopping.hidden = !item.applied;
    if (!item.applied && stale) {
      item.stale = true;
      showError(item.status, "Меню или запасы изменились. Попроси Фуди пересчитать предложение.");
    } else if (item.stale) {
      item.stale = false;
      showError(item.status);
    }
  }

  async function applyProposal(item) {
    if (sending || saving || busy || item.applied || item.blocked || proposalIsStale(item)) return;
    saving = item;
    syncControls();
    try {
      item.applied = await update(item.settings, item.status);
    } finally {
      saving = undefined;
      syncControls();
      if (item.applied) {
        showError(item.status, "Меню сохранено.");
        if (!page.hidden) item.menu.focus({preventScroll: true});
      }
    }
  }

  function drawReply(turn, payload, menu) {
    const reply = element("div", "foodie-reply");
    reply.append(foodieAvatar(), element("p", "foodie-bubble foodie-reply-bubble", payload.message));
    const results = element("div", "foodie-results");
    drawAnalysis(payload.analysis, results);
    for (const data of payload.prices ?? []) results.append(marketResults(data));
    turn.proposal = payload.proposal ? drawProposal(payload.proposal, results, menu, turn.baseProfile) : null;
    if (Array.isArray(payload.recipes)) {
      const proposed = turn.proposal ? payload.proposal.result.basket.dinners : [];
      const recipes = payload.recipes.filter((recipe) => !proposed.some((dinner) =>
        dinner.recipe_id === recipe?.recipe_id && dinner.portions === recipe?.portions));
      const cards = drawRecipes(recipes);
      if (cards.childElementCount) results.append(cards);
    }
    turn.node.append(reply, results);
  }

  function showChatError(error) {
    if (cloud) {
      showError(activity, error.code === "quota" ? "Лимит Pollinations. Подожди минуту и повтори запрос." : "Не удалось обработать запрос. Проверь связь или уточни вопрос.");
    } else if (error.code === "provider_unavailable") {
      connection = "unavailable";
      showError(activity, "Сообщение сохранено в поле ввода.");
    } else if (error instanceof TypeError || error instanceof SyntaxError) {
      connection = "error";
      showError(activity, "Нет связи с ЕдаПро. Проверь подключение и отправь сообщение снова.");
    } else if (error.code === "busy") {
      showError(activity, "Фуди обрабатывает другой запрос. Повтори попытку чуть позже.");
    } else {
      showError(activity, "Фуди не смог обработать запрос. Попробуй отправить сообщение снова.");
    }
  }

  async function send(message) {
    const menu = menuContext(choices);
    const conversation = turns.flatMap((turn) => [
      {role: "user", content: turn.message},
      {role: "assistant", content: turn.reply},
    ]);
    const turn = addTurn(message);
    turn.baseProfile = JSON.stringify(profileContext(profile));
    sending = true;
    showError(activity, "Ждём ответ Фуди…");
    syncControls();
    revealLatest();
    try {
      const payload = await foodieRequest("chat", {
        message,
        history: conversation,
        profile: profileContext(profile),
        menu,
      });
      if (typeof payload?.message !== "string" || !payload.message.trim()) throw new Error();
      drawReply(turn, payload, menu);
      turn.reply = Array.from(payload.message).slice(0, maxReplyLength).join("");
      turns.push(turn);
      if (turns.length > maxTurns) turns.shift().node.remove();
      input.value = "";
      showError(activity);
    } catch (error) {
      turn.node.remove();
      showChatError(error);
    } finally {
      sending = false;
      syncControls();
      if (!input.disabled && !page.hidden && document.activeElement === document.body) input.focus({preventScroll: true});
      revealLatest();
    }
  }

  document.addEventListener("edapro:view", ({detail}) => {
    navigation.open = false;
    if (detail?.view === "foodie") {
      showCurrentPlan();
      checkStatus();
    }
  });
  document.addEventListener("edapro:menu", () => { showCurrentPlan(); syncControls(); });
  showCurrentPlan();
  window.addEventListener("online", checkStatus);
  syncControls();
  checkStatus();
})();
