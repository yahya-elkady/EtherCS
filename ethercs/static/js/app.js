// Shared by every page: requests, messages, loading states, the menu, and the buy and sell actions.
const EtherCS = (() => {
  const token = document.querySelector('meta[name="csrf-token"]').content;

  // Brief confirmations disappear. Errors stay until the next attempt.
  function toast(message, tone = "bad") {
    const note = document.createElement("div");
    note.className = `notice notice-${tone}`;
    note.textContent = message;
    if (tone === "good") {
      document.querySelector(".toasts").append(note);
      setTimeout(() => note.remove(), 4000);
      return;
    }
    document.getElementById("errors").replaceChildren(note);
    note.scrollIntoView({ block: "nearest" });
  }

  const clearError = () => document.getElementById("errors").replaceChildren();

  // Posts JSON. Resolves {ok, message}; a network failure is a message too, not an exception.
  // `unknown` means the server may or may not have done it.
  async function post(url, body = null) {
    clearError();
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
        signal: AbortSignal.timeout(20000),
        ...(body && { body: JSON.stringify(body) }),
      });
      const data = await res.json().catch(() => ({}));
      return { ok: res.ok, unknown: res.status >= 500 && res.status !== 503, data, message: data.message || (res.ok ? "" : "Something went wrong.") };
    } catch {
      return { ok: false, unknown: true, message: "No connection. Check your internet and try again." };
    }
  }

  // The button keeps its width while it works, and cannot be pressed twice
  function busy(button, on, label = "Processing…") {
    if (on) {
      if (!button.dataset.label) {
        button.dataset.label = button.innerHTML;
        button.style.width = `${button.offsetWidth}px`;
      }
      const fits = parseInt(button.style.width, 10) >= 120;
      button.textContent = fits ? label : "";
      if (!fits) button.setAttribute("aria-label", label);
    } else if (button.dataset.label) {
      button.innerHTML = button.dataset.label;
      delete button.dataset.label;
      button.style.width = "";
      button.removeAttribute("aria-label");
    }
    button.disabled = on;
    button.setAttribute("aria-busy", on);
  }

  // Item images shimmer until they are decoded, and say so if they cannot be
  function images(root = document) {
    root.querySelectorAll(".well img, .hero-image img").forEach((img) => {
      const box = img.parentElement;
      box.classList.add("skeleton");
      img.decode().then(
        () => box.classList.remove("skeleton"),
        () => { box.classList.remove("skeleton"); box.classList.add("failed"); },
      );
    });
  }

  // The buyer's order for a listing, if the server made one. Null if it cannot be asked.
  async function findOrder(listingId) {
    try {
      const res = await fetch(`/api/listing-order/${listingId}`, { signal: AbortSignal.timeout(10000) });
      return res.ok ? await res.json() : null;
    } catch {
      return null;
    }
  }

  return { toast, post, busy, images, findOrder, clearError };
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
  if (!event.defaultPrevented && link && !link.target && link.origin === location.origin && !link.hash && !event.ctrlKey && !event.metaKey) {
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
  if (form.dataset.sending) {
    event.preventDefault();
    return;
  }
  form.dataset.sending = "true";
  document.body.classList.add("loading");
  // After the browser has read the form, so the pressed button's value is still sent
  const button = event.submitter;
  if (button) setTimeout(() => EtherCS.busy(button, true));
});
window.addEventListener("pageshow", () => {
  document.body.classList.remove("loading");
  document.querySelectorAll("form[data-sending]").forEach((form) => delete form.dataset.sending);
  document.querySelectorAll("button[data-label]").forEach((button) => EtherCS.busy(button, false));
});

EtherCS.images();

document.querySelectorAll(".copy-button").forEach((button) => {
  button.addEventListener("click", () => navigator.clipboard.writeText(button.dataset.copy)
    .then(() => EtherCS.toast(button.dataset.done, "good"), () => EtherCS.toast("Your browser did not allow copying.")));
});

// A purchase that timed out is looked up before it can be tried again
async function checkPurchase(button, listingId) {
  EtherCS.busy(button, true, "Checking payment status…");
  const found = await EtherCS.findOrder(listingId);
  if (found?.order_id) {
    location.href = `/orders/${found.order_id}`;
  } else if (found) {
    EtherCS.busy(button, false);
    EtherCS.toast("No order was placed. You can try again.");
  } else {
    EtherCS.toast("We could not check your payment. Reconnect, then open Purchases before buying again.");
  }
}

document.querySelectorAll(".buy-button").forEach((button) => {
  button.addEventListener("click", async () => {
    if (!confirm(`Buy ${button.dataset.name} for $${button.dataset.price}?`)) return;
    EtherCS.busy(button, true);
    const result = await EtherCS.post("/api/buy-listing", { listing_id: Number(button.dataset.listingId) });
    if (result.ok) {
      location.href = result.data.pay_url || "/my-purchases";
      return;
    }
    if (result.unknown) {
      await checkPurchase(button, button.dataset.listingId);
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
    if (result.unknown) {
      await checkPurchase(checkout, id);
      return;
    }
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
