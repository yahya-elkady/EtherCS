// Actions on an order, for the seller and the buyer.
async function actAndReload(button, url, body = null) {
  EtherCS.busy(button, true);
  const result = await EtherCS.post(url, body);
  if (result.ok) {
    location.reload();
    return;
  }
  EtherCS.toast(result.message);
  EtherCS.busy(button, false);
}

const onClick = (selector, handler) =>
  document.querySelectorAll(selector).forEach((button) => button.addEventListener("click", () => handler(button)));

onClick(".accept-trade-btn", (button) => actAndReload(button, `/api/accept-trade/${button.dataset.id}`));

// The page only names the order. The extension fetches it, shows it and asks the seller to confirm.
onClick(".send-trade-btn", async (button) => {
  EtherCS.busy(button, true);
  const response = await askExtension({ type: "send_trade_offer", orderId: Number(button.dataset.id) });
  EtherCS.busy(button, false);
  if (response?.status !== 202) {
    EtherCS.toast(response?.error || "The EtherCS extension did not answer. Install it, or send the offer by hand.");
    return;
  }
  // The seller comes back from the extension's window
  window.addEventListener("focus", () => location.reload(), { once: true });
});

onClick(".manual-trade-btn", async (button) => {
  EtherCS.busy(button, true);
  const res = await fetch(`/api/get-trade-payload/${button.dataset.id}`).catch(() => null);
  const data = res ? await res.json().catch(() => ({})) : {};
  EtherCS.busy(button, false);
  if (!data.success) {
    EtherCS.toast(data.message || "Could not load the trade details.");
    return;
  }
  const panel = button.nextElementSibling;
  panel.querySelector(".manual-link").href = data.payload.trade_url;
  panel.hidden = false;
});

onClick(".manual-submit", (button) => {
  const value = button.parentElement.querySelector(".manual-offer").value.trim();
  const offerId = value.match(/(\d{6,19})\/?$/)?.[1];
  if (!offerId) {
    EtherCS.toast("Paste the offer's address or its number.");
    return;
  }
  actAndReload(button, "/api/send-trade-response",
    { transaction_id: button.dataset.id, status: "success", trade_offer_id: offerId });
});

onClick(".report-problem-btn", (button) => {
  if (!confirm("This freezes the order until it has been looked into. Continue?")) return;
  actAndReload(button, `/api/report-problem/${button.dataset.id}`, { reason: button.dataset.reason });
});
