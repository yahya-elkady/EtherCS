// A very small driver for a headless Chrome or Edge, over its DevTools protocol. No dependencies.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const BROWSERS = [
    process.env.BROWSER_PATH,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
];
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function openBrowser(port = 9333) {
    const path = BROWSERS.find((p) => p && existsSync(p));
    if (!path) throw new Error("No Chrome or Edge found. Set BROWSER_PATH.");
    const child = spawn(path, ["--headless=new", `--remote-debugging-port=${port}`, "--no-first-run",
        `--user-data-dir=${mkdtempSync(join(tmpdir(), "ethercs-browser-"))}`, "about:blank"], { stdio: "ignore" });

    let target;
    for (let i = 0; i < 100 && !target; i++) {
        await sleep(100);
        target = await fetch(`http://127.0.0.1:${port}/json/list`).then((r) => r.json())
            .then((list) => list.find((t) => t.type === "page")).catch(() => null);
    }
    if (!target) throw new Error("The browser did not start");

    const socket = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve) => socket.addEventListener("open", resolve, { once: true }));
    let next = 0;
    const waiting = new Map();
    const problems = [];
    const send = (method, params = {}) => new Promise((resolve, reject) => {
        waiting.set(++next, { resolve, reject });
        socket.send(JSON.stringify({ id: next, method, params }));
    });
    socket.addEventListener("message", ({ data }) => {
        const message = JSON.parse(data);
        if (message.id) {
            const { resolve, reject } = waiting.get(message.id);
            waiting.delete(message.id);
            message.error ? reject(new Error(message.error.message)) : resolve(message.result);
        } else if (message.method === "Runtime.exceptionThrown") {
            problems.push(message.params.exceptionDetails.exception?.description ?? "script error");
        } else if (message.method === "Page.javascriptDialogOpening") {
            send("Page.handleJavaScriptDialog", { accept: true });  // the "are you sure" boxes
        }
    });
    await send("Page.enable");
    await send("Runtime.enable");

    const evaluate = async (expression) =>
        (await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true })).result.value;

    async function settle() {
        for (let i = 0; i < 100; i++) {
            await sleep(100);
            if (await evaluate("document.readyState").catch(() => "") === "complete") return;
        }
        throw new Error("The page did not finish loading");
    }

    return {
        problems,
        evaluate,
        async size(width, height = 900) {
            await send("Emulation.setDeviceMetricsOverride",
                { width, height, deviceScaleFactor: 1, mobile: width < 600 });
        },
        async goto(url) {
            await send("Page.navigate", { url });
            await sleep(100);
            await settle();
        },
        // Clicks like a user and waits for whatever page follows
        async click(selector) {
            const found = await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(selector)});
                if (!e) return false; e.click(); return true; })()`);
            if (!found) throw new Error(`Nothing matches ${selector} on ${await evaluate("location.pathname")}`);
            await sleep(700);
            await settle();
        },
        text: () => evaluate("document.body.innerText"),
        async screenshot() {
            const { data } = await send("Page.captureScreenshot",
                { format: "jpeg", quality: 72, captureBeyondViewport: true });
            return Buffer.from(data, "base64");
        },
        close() {
            socket.close();
            child.kill();
        },
    };
}
