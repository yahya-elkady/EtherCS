// Filtering and "Load more" without leaving the page. Without JavaScript both are ordinary links.
(() => {
  const results = document.getElementById("results");
  const form = document.getElementById("filter-form");
  const announce = document.getElementById("announce");
  const skeleton = document.getElementById("card-skeleton").content.firstElementChild;
  const KEY = "ethercs-market";
  let latest;
  let shown = location.pathname + location.search;

  const placeholders = (count) => Array.from({ length: count }, () => skeleton.cloneNode(true));

  // Only the newest request may change the page
  async function load(url) {
    latest?.abort();
    const request = new AbortController();
    latest = request;
    const timeout = setTimeout(() => request.abort("timeout"), 15000);
    results.setAttribute("aria-busy", "true");
    try {
      const res = await fetch(url, { signal: request.signal });
      if (!res.ok) throw new Error(res.status);
      const page = new DOMParser().parseFromString(await res.text(), "text/html");
      return latest === request ? page : null;
    } catch (error) {
      if (latest !== request) return null;
      throw error;
    } finally {
      clearTimeout(timeout);
      if (latest === request) results.setAttribute("aria-busy", "false");
    }
  }

  function failure(tag, retry) {
    const box = document.createElement(tag);
    box.className = "notice notice-bad load-failed";
    box.style.gridColumn = "1 / -1";
    box.setAttribute("role", "alert");
    box.textContent = "Couldn’t load listings ";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn";
    button.textContent = "Retry";
    button.addEventListener("click", () => { box.remove(); retry(); });
    box.append(button);
    return box;
  }

  // Whatever an abandoned request left behind
  function tidy() {
    results.querySelectorAll(".is-skeleton, .load-failed, .placeholder-grid").forEach((e) => e.remove());
    document.getElementById("updating").textContent = "";
  }

  async function filter(url) {
    tidy();
    document.getElementById("updating").textContent = "Updating listings…";
    if (!document.getElementById("market-grid")) {
      const grid = document.createElement("ul");
      grid.className = "grid placeholder-grid";
      grid.append(...placeholders(10));
      results.querySelector(".empty")?.replaceWith(grid);
    }
    let page;
    try {
      page = await load(url);
    } catch {
      tidy();
      results.prepend(failure("div", () => filter(url)));
      return;
    }
    if (!page) return;
    results.innerHTML = page.getElementById("results").innerHTML;
    EtherCS.images(results);
    document.querySelector(".filters summary").textContent = page.querySelector(".filters summary").textContent;
    document.getElementById("clear-filters").hidden = page.getElementById("clear-filters").hidden;
    history.pushState(null, "", url);
    shown = location.pathname + location.search;
    announce.textContent = document.getElementById("count").textContent;
  }

  async function more(link) {
    tidy();
    const grid = document.getElementById("market-grid");
    const pager = link.closest(".pager");
    pager.hidden = true;
    grid.append(...placeholders(5));
    let page;
    try {
      page = await load(link.href);
    } catch {
      tidy();
      grid.append(failure("li", () => more(link)));
      return;
    }
    if (!page) return;
    tidy();
    const cards = [...page.querySelectorAll("#market-grid > li")];
    grid.append(...cards);
    cards.forEach((card) => EtherCS.images(card));
    const next = page.querySelector(".pager");
    if (next) pager.replaceWith(next);
    else pager.remove();
    announce.textContent = `${grid.children.length} of ${document.getElementById("count").textContent}`;
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const params = new URLSearchParams([...new FormData(form)].filter(([name, value]) => value && !(name === "sort" && value === "price_asc")));
    filter(`${form.getAttribute("action")}${params.size ? `?${params}` : ""}`);
  });

  results.addEventListener("click", (event) => {
    const link = event.target.closest("a");
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (link.id === "load-more") {
      event.preventDefault();
      more(link);
    } else if (link.classList.contains("card-link")) {
      // Remember this view, so coming back shows the same cards in the same place
      tidy();
      history.scrollRestoration = "manual";
      sessionStorage.setItem(KEY, JSON.stringify({ url: location.href, html: results.innerHTML, y: scrollY, card: link.getAttribute("href") }));
    }
  });

  // The browser may bring the page back as it was, or load it afresh
  function restore(asItWas) {
    const saved = JSON.parse(sessionStorage.getItem(KEY) || "null");
    if (saved?.url !== location.href) return;
    if (!asItWas) {
      results.innerHTML = saved.html;
      EtherCS.images(results);
    }
    scrollTo(0, saved.y);
    results.querySelector(`a.card-link[href="${CSS.escape(saved.card)}"]`)?.focus({ preventScroll: true });
  }

  if (performance.getEntriesByType("navigation")[0]?.type === "back_forward") restore(false);
  window.addEventListener("pageshow", (event) => event.persisted && restore(true));
  // Back or forward between two filter settings
  window.addEventListener("popstate", () => {
    if (location.pathname + location.search !== shown) location.reload();
  });
})();
