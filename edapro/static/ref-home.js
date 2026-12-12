"use strict";

(() => {
  const hero = $("dashboard-feature");
  const indicators = [...hero.querySelectorAll(".dashboard-indicators button")];
  let slide = 0;
  let touchStart;

  function showSlide(index) {
    slide = (index + indicators.length) % indicators.length;
    indicators.forEach((control, position) => {
      const active = position === slide;
      control.setAttribute("aria-pressed", String(active));
      $(control.getAttribute("aria-controls")).hidden = !active;
    });
  }

  indicators.forEach((control, index) => {
    control.addEventListener("click", () => showSlide(index));
  });

  hero.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "touch" && event.isPrimary) {
      touchStart = {x: event.clientX, y: event.clientY};
    }
  });
  hero.addEventListener("pointerup", (event) => {
    if (!touchStart || !event.isPrimary) return;
    const distance = event.clientX - touchStart.x;
    const vertical = event.clientY - touchStart.y;
    if (Math.abs(distance) >= 40 && Math.abs(distance) > Math.abs(vertical)) {
      showSlide(slide + (distance < 0 ? 1 : -1));
    }
    touchStart = undefined;
  });
  hero.addEventListener("pointercancel", () => { touchStart = undefined; });

  function renderComparison(basket) {
    const total = $("dashboard-comparison-value");
    const caption = $("dashboard-comparison-caption");
    const rate = $("dashboard-comparison-rate");
    const priced = basket.retailers.filter(({status}) => status === "complete")
      .sort((first, second) => first.goods_subtotal_kopecks - second.goods_subtotal_kopecks);
    rate.hidden = true;

    if (basket.status !== "compared" || priced.length < 2) {
      total.classList.add("is-status");
      total.textContent = basket.retailers.length < 2 ? "Выбран один магазин" : "Нет полной цены";
      caption.textContent = "По текущему списку · по витринам";
      return;
    }

    const lowest = priced[0];
    const highest = priced.at(-1);
    const difference = highest.goods_subtotal_kopecks - lowest.goods_subtotal_kopecks;
    caption.textContent = difference ? `${lowest.retailer} дешевле · по витринам` : "Суммы корзин равны · по витринам";
    total.classList.remove("is-status");
    total.textContent = price(difference);
    if (difference) {
      const percent = new Intl.NumberFormat("ru-RU", {style: "percent", maximumFractionDigits: 1});
      rate.replaceChildren(icon("down"), percent.format(difference / highest.goods_subtotal_kopecks));
      rate.hidden = false;
    }
  }

  function renderNotification() {
    const retailer = shoppingRetailer();
    const count = retailer.ingredients.filter((item) => item.status !== "covered_by_pantry"
      && !groceryMarks.has(groceryMarkKey(retailer, item))).length;
    const amount = (value) => {
      const [numerator, denominator = "1"] = String(value).replace(",", ".").split("/");
      return Number(numerator) / Number(denominator);
    };
    const lowStock = retailer.ingredients.filter((item) => {
      const ingredient = plan.ingredients.find(({id}) => id === item.id);
      const stock = ingredient && amount(pantryAmount(ingredient));
      return stock > 0 && amount(item.pantry_used) >= stock;
    }).length;
    $("notifications-summary").textContent = "Новых уведомлений нет.";
    $("notifications-summary").hidden = Boolean(count || lowStock);
    $("notifications-buy-count").textContent = countLabel(count, groceryProductForms);
    $("notifications-stock-count").textContent = countLabel(lowStock, groceryProductForms);
    $("notifications-shopping").hidden = !count;
    $("notifications-pantry").hidden = !lowStock;
  }

  function renderDashboard() {
    const basket = currentBasket();
    renderComparison(basket);
    renderNotification();
    const cards = $("home-dinners").children;
    basket.dinners.forEach((dinner, index) => {
      const card = cards[index];
      const minutes = dinner.cooking?.minutes;
      if (!minutes || !card || card.querySelector(".home-cook-badge")) return;
      const badge = element("span", "home-cook-badge", `${minutes} мин`);
      badge.setAttribute("aria-hidden", "true");
      badge.classList.toggle("is-quick", minutes <= 25);
      badge.prepend(icon("clock"));
      card.prepend(badge);
    });
  }

  document.addEventListener("edapro:menu", renderDashboard);
  document.addEventListener("edapro:shopping", renderNotification);
  if (result) renderDashboard();
})();
