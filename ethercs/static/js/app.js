// Shared by every page: requests, messages, loading states, the menu, and the buy and sell actions.
const EtherCS = (() => {
  const token = document.querySelector('meta[name="csrf-token"]').content;

  function toast(message, tone = "bad") {
    const note = document.createElement("div");
    note.className = `notice notice-${tone}`;
    note.textContent = message;
    document.querySelector(".toasts").append(note);
    setTimeout(() => note.remove(), 7000);
  }

  // Posts JSON. Resolves {ok, message}; a network failure is a message too, not an exception.
  async function post(url, body = null) {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
        ...(body && { body: JSON.stringify(body) }),
      });
      const data = await res.json().catch(() => ({}));
      return { ok: res.ok, data, message: data.message || (res.ok ? "" : "Something went wrong.") };
    } catch {
      return { ok: false, message: "No connection. Check your internet and try again." };
    }
  }

  const busy = (button, on) => {
    button.disabled = on;
    button.setAttribute("aria-busy", on);
  };

  return { toast, post, busy };
})();

const menu = document.querySelector(".menu-button");
menu.addEventListener("click", () => {
  const open = document.getElementById("links").classList.toggle("open");
  menu.setAttribute("aria-expanded", open);
});

// Filters are open beside the results on a wide screen and folded away on a phone
document.querySelectorAll("details[data-wide-open]").forEach((details) => {
  details.open = window.matchMedia("(min-width: 821px)").matches;
});

// A bar at the top while the next page loads
document.addEventListener("click", (event) => {
  const link = event.target.closest("a[href]");
  if (link && !link.target && link.origin === location.origin && !link.hash && !event.ctrlKey && !event.metaKey) {
    document.body.classList.add("loading");
  }
});
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (event.defaultPrevented || form.matches(".setting-form")) return;
  if (form.dataset.confirm && !confirm(form.dataset.confirm)) {
    event.preventDefault();
    return;
  }
  document.body.classList.add("loading");
  if (event.submitter) event.submitter.setAttribute("aria-busy", "true");
});
window.addEventListener("pageshow", () => document.body.classList.remove("loading"));

// Item images shimmer until they arrive, and say so if they cannot
document.querySelectorAll(".well img, .hero-image img").forEach((img) => {
  const settle = () => img.parentElement.classList.remove("skeleton");
  const fail = () => { settle(); img.removeAttribute("src"); img.alt = "Image unavailable"; };
  if (img.complete) return img.naturalWidth ? settle() : fail();
  img.parentElement.classList.add("skeleton");
  img.addEventListener("load", settle);
  img.addEventListener("error", fail);
});

document.querySelectorAll(".buy-button").forEach((button) => {
  button.addEventListener("click", async () => {
    if (!confirm(`Buy ${button.dataset.name} for $${button.dataset.price}?`)) return;
    EtherCS.busy(button, true);
    const result = await EtherCS.post("/api/buy-listing", { listing_id: Number(button.dataset.listingId) });
    if (result.ok) {
      location.href = result.data.pay_url || "/my-purchases";
      return;
    }
    EtherCS.toast(result.message);
    EtherCS.busy(button, false);
  });
});

const checkout = document.getElementById("checkout");
checkout?.addEventListener("click", async () => {
  if (!confirm("Buy everything in your cart? Each item is a separate order.")) return;
  EtherCS.busy(checkout, true);
  const failures = [];
  let bought = 0;
  for (const id of checkout.dataset.ids.split(",")) {
    const result = await EtherCS.post("/api/buy-listing", { listing_id: Number(id) });
    if (result.ok) bought += 1;
    else failures.push(result.message);
  }
  if (!failures.length) {
    location.href = "/my-purchases";
    return;
  }
  EtherCS.toast(`${bought} bought. ${failures.length} not: ${failures[0]}`);
  EtherCS.busy(checkout, false);
});

// Selling several items at once: only ticked items are sent, and the total received is shown
const sell = document.getElementById("sell-form");
if (sell) {
  const fee = Number(sell.dataset.fee);
  // The same rounding as the server: the fee is rounded down, in whole cents
  const receives = (price) => {
    const cents = Math.round(Number(price) * 100);
    return (cents - Math.floor((cents * fee) / 10000)) / 100;
  };
  const update = () => {
    let count = 0;
    let total = 0;
    sell.querySelectorAll(".card").forEach((card) => {
      const pick = card.querySelector(".pick");
      const price = card.querySelector(".price-input");
      if (!pick || !price) return;
      price.disabled = !pick.checked;
      card.classList.toggle("selected", pick.checked);
      card.querySelector(".receive").textContent = price.value > 0 ? `You receive $${receives(price.value).toFixed(2)}` : "";
      if (pick.checked) {
        count += 1;
        total += price.value > 0 ? receives(price.value) : 0;
      }
    });
    document.getElementById("sell-summary").textContent =
      count ? `${count} selected · you receive $${total.toFixed(2)}` : "Nothing selected";
    sell.querySelector('button[type="submit"]').disabled = !count;
  };
  sell.addEventListener("input", update);
  sell.addEventListener("change", update);
  update();
}
