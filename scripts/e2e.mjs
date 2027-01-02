// One sale through the real pages, from sign-in to a completed order. Runs against the demo
// server only: pretend Steam, fake sign-in, simulated money.
// Start it first, fresh: python scripts/demo_server.py 3200
import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { openBrowser } from "./browser.mjs";

const BASE = process.argv[2] ?? "http://localhost:3200";
const SELLER = 1, BUYER = 2;

const browser = await openBrowser(9334);
const signIn = (user) => browser.goto(`${BASE}/demo-login/${user}`);
const open = (path) => browser.goto(BASE + path);

async function step(name, path, expected) {
    if (path) await open(path);
    const text = await browser.text();
    assert.match(text, expected, `${name}: not on the page\n${text.slice(0, 600)}`);
    writeFileSync(`docs/screenshots/flow-${name}.jpg`, await browser.screenshot());
    console.log(`ok ${name}`);
}

try {
    await browser.size(1280, 844);

    await signIn(SELLER);
    await step("1-sell", "/inventory/", /Sell your items/);
    await browser.evaluate(`(() => {
        const pick = document.querySelector('input.pick[value="9002"]');
        pick.click();
        const price = document.querySelector('input[name="price_9002"]');
        price.value = "55.00";
        price.dispatchEvent(new Event("input", { bubbles: true }));
    })()`);
    await browser.click('#sell-form button[type="submit"]');
    await step("2-listed", "/my-listings/", /\$55\.00/);

    await signIn(BUYER);
    await open("/market?sort=newest");
    const listing = await browser.evaluate(
        `[...document.querySelectorAll('a[href^="/listing/"]')].find((a) => a.closest("li")?.innerText.includes("$55.00"))?.getAttribute("href")`);
    assert.ok(listing, "the new listing is not on the market");
    await open(listing);
    await browser.click(".buy-button");
    await step("3-bought", null, /Purchases/);
    const order = await browser.evaluate(
        `Math.max(...[...document.querySelectorAll('a[href^="/orders/"]')].map((a) => Number(a.pathname.split("/")[2])))`);
    await step("4-buyer-paid", `/orders/${order}`, /\$55\.00/);

    await signIn(SELLER);
    await open(`/orders/${order}`);
    await browser.click(".accept-trade-btn");
    await step("5-accepted", null, /Send by hand/);
    await browser.click(".manual-trade-btn");
    await browser.evaluate(`document.querySelector(".manual-offer").value = "7000000001"`);
    await browser.click(".manual-submit");
    await step("6-delivered", `/orders/${order}`, /protection period/i);

    // Steam's protection period passes
    await open(`/demo-advance/${order}/9`);
    assert.equal(await browser.text(), "Released");
    await step("7-seller-paid", `/orders/${order}`, /You have been paid|Complete/i);
    await signIn(BUYER);
    await step("8-buyer-complete", `/orders/${order}`, /Complete/i);
    await step("9-notifications", "/notifications", new RegExp(`Order #${order} is complete`));

    assert.deepEqual(browser.problems, [], "script errors");
    console.log("The whole sale went through");
} finally {
    browser.close();
}
