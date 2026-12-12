"use strict";

function recipeFacts(row) {
  const rating = row.rating ? " · " + numbers.format(row.rating) + "/5 (" + row.votes + ")" : "";
  return row.minutes + " мин · " + countLabel(row.portions, portionForms) + rating;
}

async function openLibraryRecipe(id) {
  const dialog = $("library-detail");
  const body = $("library-body");
  dialog.dataset.recipe = id;
  $("library-name").textContent = "Загружаем рецепт…";
  body.replaceChildren();
  dialog.showModal();
  dialog.scrollTop = 0;
  try {
    const row = await request(undefined, "/api/recipes/" + encodeURIComponent(id));
    if (dialog.dataset.recipe !== id) return;
    $("library-name").textContent = row.name;
    const source = element("a", "text-link", "Рамблер/еда ↗");
    source.href = row.url;
    source.target = "_blank";
    source.rel = "noopener noreferrer";
    const origin = element("p", "", row.author ? row.author + " · " : "");
    origin.append(source);
    const list = element("ul", "");
    for (const item of row.ingredients) {
      const line = element("li", "");
      const [name, ...quantityParts] = item.split(", ");
      line.append(productPic(name), element("span", "", name), element("strong", "", quantityParts.join(", ")));
      list.append(line);
    }
    if (plan?.sources?.[id]) body.append(button("text-link", "Добавить в подбор меню →", () => {
      dialog.close();
      selectFromLibrary(id);
    }));
    const steps = element("ol", "");
    for (const step of row.steps ?? []) steps.append(element("li", "", step));
    if (!row.steps?.length) {
      source.textContent = "Открыть рецепт на Рамблер/еде ↗";
      body.append(origin, element("p", "library-meta", recipeFacts(row)), element("h3", "", "Ингредиенты"), list);
      return;
    }
    body.append(origin, element("p", "library-meta", recipeFacts(row)),
      element("h3", "", "Ингредиенты"), list, element("h3", "", "Приготовление"), steps);
  } catch {
    if (dialog.dataset.recipe === id) $("library-name").textContent = "Не удалось открыть рецепт";
  }
}

(() => {
  let rows;
  const normalize = value => value.toLowerCase().replaceAll("ё", "е");
  function draw() {
    if (!rows) return;
    const terms = normalize($("library-search").value.trim()).split(/\s+/);
    const matches = rows.filter(row => {
      const text = normalize([row.name, row.category, ...row.ingredients].join(" "));
      return terms.every(term => text.includes(term));
    });
    $("library-count").textContent = matches.length ? "Найдено " + matches.length + " из " + rows.length
      : "Рецептов не найдено";
    $("library-results").replaceChildren(...matches.map(row => {
      const card = button("library-card", "", () => openLibraryRecipe(row.id));
      const copy = element("span", "");
      copy.append(element("small", "", row.category), element("strong", "", row.name),
        element("small", "", recipeFacts(row)));
      const art = productPic(row.ingredients[0].split(",")[0]);
      card.append(art.src.endsWith("ui-pantry.webp") ? icon("recipe-book") : art, copy, icon("arrow"));
      return card;
    }));
  }
  $("library-search").addEventListener("input", draw);
  document.addEventListener("edapro:view", async ({detail}) => {
    if (detail.view !== "library") return;
    $("library-count").textContent = "Загружаем каталог…";
    try {
      rows = await request(undefined, "/api/recipes");
      draw();
    } catch {
      $("library-count").textContent = "Не удалось загрузить каталог. Обновите страницу.";
    }
  });
})();
