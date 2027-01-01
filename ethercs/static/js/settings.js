async function save(setting, value) {
  const result = await EtherCS.post("/api/me/save-settings", { setting, value });
  EtherCS.toast(result.ok ? "Saved." : result.message, result.ok ? "good" : "bad");
  return result.ok;
}

document.querySelectorAll(".setting-form").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    const input = form.querySelector("input");
    EtherCS.busy(button, true);
    const ok = await save(form.dataset.setting, input.value);
    EtherCS.busy(button, false);
    if (ok && input.type === "password") location.reload();
  });
});

document.getElementById("connect-wallet-button").addEventListener("click", async () => {
  const shown = document.getElementById("wallet-address");
  if (!window.ethereum) {
    EtherCS.toast("No wallet found in this browser.");
    return;
  }
  try {
    const [address] = await window.ethereum.request({ method: "eth_requestAccounts" });
    if (await save("wallet_address", address)) shown.textContent = address;
  } catch {
    EtherCS.toast("The wallet connection was refused.");
  }
});
