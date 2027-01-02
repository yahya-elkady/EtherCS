// The wallet pages against a local chain: link, sign a listing, pay. The "wallet" is the local
// chain's own test accounts. Start fresh first:
//   anvil, then DEMO_ANVIL=http://127.0.0.1:8545 python scripts/demo_server.py 3200
import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { openBrowser } from "./browser.mjs";

const BASE = process.argv[2] ?? "http://localhost:3200";
const ANVIL = process.env.ANVIL_URL ?? "http://127.0.0.1:8545";
const SELLER = 1, BUYER = 2;

const rpc = async (method, params = []) => (await (await fetch(ANVIL, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
})).json()).result;
const accounts = await rpc("eth_accounts");

const browser = await openBrowser(9335);
const open = (path) => browser.goto(BASE + path);

// A stand-in for window.ethereum that signs with one test account
const wallet = (address) => browser.evaluate(`window.ethereum = { request: async ({ method, params }) => {
    if (method === "eth_requestAccounts") return [${JSON.stringify(address)}];
    if (method === "wallet_switchEthereumChain") return null;
    if (method === "eth_signTypedData_v4") params = [params[0], JSON.parse(params[1])];
    const res = await fetch(${JSON.stringify(ANVIL)}, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
    const data = await res.json();
    if (data.error) throw new Error(data.error.message);
    return data.result;
} }; true`);

async function until(name, check) {
    for (let i = 0; i < 50; i++) {
        if (await browser.evaluate(check).catch(() => false)) return console.log(`ok ${name}`);
        await new Promise((resolve) => setTimeout(resolve, 200));
    }
    throw new Error(`${name} did not happen\n${(await browser.text()).slice(0, 800)}`);
}

async function signIn(user) {
    await open(`/demo-login/${user}`);
}

async function linkWallet(address) {
    await open("/settings");
    await wallet(address);
    await browser.click("#connect-wallet-button");
    await until("wallet linked", `document.getElementById("wallet-address").textContent.toLowerCase() === "${address}"`);
}

try {
    await browser.size(390, 844);

    await signIn(SELLER);
    await linkWallet(accounts[2].toLowerCase());
    await open("/my-listings/");
    await wallet(accounts[2]);
    const listing = await browser.evaluate(`Number(document.querySelector(".sign-listing-btn").dataset.id)`);
    await browser.click(".sign-listing-btn");
    await until("listing signed", `!document.querySelector('.sign-listing-btn[data-id="${listing}"]')`);

    await signIn(BUYER);
    await linkWallet(accounts[3].toLowerCase());
    await open(`/listing/${listing}`);
    await browser.click(".buy-button");
    await until("order opened", `location.pathname.startsWith("/orders/") && !!document.querySelector(".pay-btn")`);
    await wallet(accounts[3]);
    await browser.click(".pay-btn");
    await until("paid", `!document.querySelector(".pay-btn") && /Paid, waiting for the seller/.test(document.body.innerText)`);
    writeFileSync("docs/screenshots/chain-paid-phone.jpg", await browser.screenshot());

    assert.deepEqual(browser.problems, [], "script errors");
    console.log("Paid on the local chain");
} finally {
    browser.close();
}
