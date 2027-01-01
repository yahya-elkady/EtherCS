// Signing with the buyer's or seller's own wallet. Nothing here sends a transaction or needs POL.
(() => {
  const wallet = () => {
    if (!window.ethereum) throw new Error("No wallet found in this browser.");
    return window.ethereum;
  };

  async function account() {
    const [address] = await wallet().request({ method: "eth_requestAccounts" });
    return address;
  }

  async function fetchJson(url, body) {
    const res = await fetch(url, body && {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || "Something went wrong.");
    return data;
  }

  async function signTyped(typedData) {
    const address = await account();
    await wallet().request({
      method: "wallet_switchEthereumChain",
      params: [{ chainId: `0x${typedData.domain.chainId.toString(16)}` }],
    });
    return wallet().request({ method: "eth_signTypedData_v4", params: [address, JSON.stringify(typedData)] });
  }

  async function link() {
    const address = await account();
    const { message_to_sign: message } = await fetchJson("/api/wallet/challenge", { address });
    const hex = "0x" + Array.from(new TextEncoder().encode(message), (b) => b.toString(16).padStart(2, "0")).join("");
    const signature = await wallet().request({ method: "personal_sign", params: [hex, address] });
    const { address: linked } = await fetchJson("/api/wallet/link", { signature });
    document.getElementById("wallet-address").textContent = linked;
    EtherCS.toast("Wallet linked.", "good");
  }

  async function signListing(id) {
    const { typed_data: data } = await fetchJson(`/api/listings/${id}/sign-data`);
    await fetchJson(`/api/listings/${id}/signature`, { signature: await signTyped(data) });
    location.reload();
  }

  async function pay(id) {
    const { typed_data: data } = await fetchJson(`/api/orders/${id}/payment-data`);
    const signature = await signTyped(data);
    let paid;
    try {
      ({ paid } = await fetchJson(`/api/orders/${id}/pay`, { signature }));
    } catch (error) {
      if (!(error instanceof TypeError)) throw error;
      // The payment may have reached the server. Show the order as it is before offering it again.
      EtherCS.toast("Checking payment status…");
      while (!(await fetch(location.href).then((res) => res.ok, () => false))) {
        await new Promise((resolve) => setTimeout(resolve, 3000));
      }
      return location.reload();
    }
    if (paid) return location.reload();
    EtherCS.toast("Payment sent. It shows here once the network confirms it.", "good");
  }

  const on = (selector, action) => document.querySelectorAll(selector).forEach((button) => {
    button.addEventListener("click", async () => {
      EtherCS.busy(button, true);
      try {
        await action(button.dataset.id);
      } catch (error) {
        EtherCS.toast(error.code === 4001 ? "You refused the request in your wallet." : error.message);
      }
      EtherCS.busy(button, false);
    });
  });

  on("#connect-wallet-button", link);
  on(".sign-listing-btn", signListing);
  on(".pay-btn", pay);
})();
