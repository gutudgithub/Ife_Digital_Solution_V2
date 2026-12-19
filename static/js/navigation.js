(() => {
  const language = document.querySelector(".language-switcher");
  if (language) {
    const select = language.querySelector("select");
    let dirty = false;
    document.addEventListener("input", event => {
      const form = event.target.closest("main form[method=post]");
      if (form && event.target.type !== "search") dirty = true;
    });
    document.addEventListener("click", event => {
      if (event.target.closest("[data-sale-picker-variant], .quantity-controls button")) dirty = true;
    });
    language.addEventListener("submit", event => {
      if (dirty && !window.confirm(language.dataset.warning)) {
        event.preventDefault();
        select.value = document.documentElement.lang;
      }
    });
    select.addEventListener("change", () => language.requestSubmit());
    language.querySelector("button").hidden = true;
    window.addEventListener("pageshow", () => { select.value = document.documentElement.lang; });
  }
  const menu = document.querySelector(".tools");
  if (menu) {
    const input = menu.querySelector("[data-tool-filter]");
    const sections = [...menu.querySelectorAll("section")];
    function filter() {
      const term = input.value.trim().toLocaleLowerCase();
      for (const section of sections) {
        const links = [...section.querySelectorAll("a")];
        for (const link of links) {
          link.hidden = !link.textContent.toLocaleLowerCase().includes(term);
        }
        section.hidden = links.every(link => link.hidden);
      }
      menu.querySelector("[data-tool-empty]").hidden = sections.some(section => !section.hidden);
    }
    input.hidden = false;
    input.addEventListener("input", filter);
    menu.addEventListener("toggle", () => {
      if (!menu.open) input.value = "";
      filter();
    });
    document.addEventListener("click", event => {
      if (!menu.contains(event.target)) menu.open = false;
    });
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && menu.open) {
        menu.open = false;
        menu.querySelector("summary").focus();
      }
    });
    for (const link of document.querySelectorAll(".nav a")) {
      if (link.pathname === location.pathname) link.setAttribute("aria-current", "page");
    }
  }
  const search = document.querySelector("[data-catalog-filter]");
  if (search) {
    search.hidden = false;
    const cards = [...document.querySelectorAll("[data-catalog-item]")];
    search.addEventListener("input", () => {
      const term = search.value.trim().toLocaleLowerCase();
      for (const card of cards) {
        card.hidden = !(card.textContent + " " + card.dataset.catalogItem).toLocaleLowerCase().includes(term);
      }
      document.querySelector("[data-catalog-empty]").hidden = !cards.length || cards.some(card => !card.hidden);
    });
  }
})();
