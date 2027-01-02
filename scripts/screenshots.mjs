// Every page at phone and desktop width, saved to docs/screenshots. Also reports sideways
// scrolling, script errors, unlabelled controls and slow pages.
// Start the demo first: python scripts/demo_server.py 3200
import { writeFileSync } from "node:fs";
import { openBrowser } from "./browser.mjs";

const BASE = process.argv[2] ?? "http://localhost:3200";
const SELLER = 1, BUYER = 2, NOBODY = 0;
const PAGES = [
    ["home", "/", NOBODY], ["market", "/market", NOBODY],
    ["market-filtered", "/market?q=ak+redline&float_min=0.15&float_max=0.18&wear=FT", NOBODY],
    ["market-empty", "/market?q=nothing-like-this", NOBODY], ["item", "/market/item/1/", BUYER],
    ["listing", "/listing/1", BUYER], ["cart-empty", "/cart", NOBODY], ["error", "/no-such-page", NOBODY],
    ["sell", "/inventory/", SELLER], ["my-listings", "/my-listings/", SELLER], ["sales", "/my-sales", SELLER],
    ["purchases", "/my-purchases", BUYER], ["order-seller", "/orders/4", SELLER],
    ["order-buyer", "/orders/2", BUYER], ["watchlist", "/watchlist", BUYER], ["settings", "/settings", SELLER],
    ["offers", "/trading", SELLER], ["notifications", "/notifications", SELLER],
    ["staff", "/admin", SELLER], ["staff-case", "/admin/cases/1", SELLER], ["staff-user", "/admin/users/2", SELLER],
    ["shop", "/shop/1", NOBODY],
];

const browser = await openBrowser();
const failures = [];
try {
    let signedIn = NOBODY;
    for (const [name, path, user] of PAGES) {
        if (user !== signedIn) {
            await browser.goto(`${BASE}${user ? `/demo-login/${user}` : "/logout"}`);
            signedIn = user;
        }
        for (const [device, width] of [["phone", 390], ["desktop", 1280]]) {
            await browser.size(width, 844);
            const started = Date.now();
            await browser.goto(BASE + path);
            const ms = Date.now() - started;
            const check = await browser.evaluate(`({
                heading: document.querySelector("h1, h2")?.textContent.trim(),
                overflow: document.documentElement.scrollWidth - window.innerWidth,
                unlabelled: [...document.querySelectorAll("input:not([type=hidden]), select")]
                    .filter((e) => !e.labels.length && !e.ariaLabel).length,
            })`);
            if (name !== "error" && check.heading === "Not found") failures.push(`${name} ${device}: not found`);
            if (check.overflow > 0) failures.push(`${name} ${device}: scrolls sideways by ${check.overflow}px`);
            if (check.unlabelled) failures.push(`${name} ${device}: ${check.unlabelled} unlabelled controls`);
            if (ms > 2000) failures.push(`${name} ${device}: took ${ms} ms`);
            writeFileSync(`docs/screenshots/${name}-${device}.jpg`, await browser.screenshot());
            console.log(`${name} ${device} ${ms}ms`);
        }
    }
} finally {
    browser.close();
}
failures.push(...browser.problems.map((p) => `script error: ${p}`));
console.log(failures.length ? failures.join("\n") : "No problems found");
process.exit(failures.length ? 1 : 0);
