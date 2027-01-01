// Posts, shows the server's reason if it refuses, and reloads.
async function postAndReload(url, body = null) {
  const res = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content
    },
    ...(body && { body: JSON.stringify(body) })
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    alert(data.message || "Something went wrong.");
  }
  window.location.reload();
}

document.querySelectorAll(".accept-trade-btn").forEach(button => {
  button.addEventListener("click", () => postAndReload(`/api/accept-trade/${button.dataset.id}`));
});

// The page only names the order. The extension fetches it, shows it and asks the seller to confirm.
document.querySelectorAll(".send-trade-btn").forEach(button => {
  button.addEventListener("click", async () => {
    const response = await askExtension({ type: "send_trade_offer", orderId: Number(button.dataset.id) });
    if (response?.status !== 202) {
      alert(response?.error || "The EtherCS extension did not answer. Install it, or send the offer by hand.");
      return;
    }
    // The seller comes back from the extension's window
    window.addEventListener("focus", () => window.location.reload(), { once: true });
  });
});

document.querySelectorAll(".manual-trade-btn").forEach(button => {
  button.addEventListener("click", async () => {
    const res = await fetch(`/api/get-trade-payload/${button.dataset.id}`);
    const data = await res.json().catch(() => ({}));
    if (!data.success) {
      alert(data.message || "Could not load the trade details.");
      return;
    }
    const panel = button.nextElementSibling;
    panel.querySelector(".manual-link").href = data.payload.trade_url;
    panel.hidden = false;
  });
});

document.querySelectorAll(".manual-submit").forEach(button => {
  button.addEventListener("click", () => {
    const value = button.closest("li").querySelector(".manual-offer").value.trim();
    const offerId = value.match(/(?:tradeoffer\/)?(\d{6,19})\/?$/)?.[1];
    if (!offerId) {
      alert("Paste the offer's address or its number.");
      return;
    }
    postAndReload("/api/send-trade-response", {
      transaction_id: button.dataset.id, status: "success", trade_offer_id: offerId
    });
  });
});
