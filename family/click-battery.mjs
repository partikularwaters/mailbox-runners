// Click battery: deterministic Playwright steps from the inventory.
//
// Copied into a repo as scripts/click-battery.mjs at app-worker
// install; generated once, never rewritten per run. The runner
// validates the inventory and the flow ids before this script runs;
// this script trusts that validation and executes exactly the named
// flows. No model runs here. Waits are on conditions, never sleeps.
//
// Usage (invoked by app-runner only):
//   node scripts/click-battery.mjs --inventory <path> --base <url>
//     --out <reports dir> --playwright <module> --flows id,id
//   ... --screenshot /route
// Prints one JSON record as the last stdout line. Exit 0 only when
// every flow passed with no console or page errors.

import { readFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";

function arg(name) {
  const i = process.argv.indexOf("--" + name);
  return i >= 0 ? process.argv[i + 1] : null;
}

const inventory = JSON.parse(readFileSync(arg("inventory"), "utf8"));
const base = arg("base");
const outDir = arg("out");
mkdirSync(outDir, { recursive: true });

const routes = new Map(inventory.routes.map((r) => [r.id, r.path]));
const elements = new Map(inventory.elements.map((e) => [e.id, e]));
const flows = new Map(inventory.flows.map((f) => [f.id, f]));

const { chromium } = await import(arg("playwright") || "playwright");
const browser = await chromium.launch();

function locator(page, step) {
  const target = step.element ? elements.get(step.element) : step;
  // First in DOM order: nav links repeat in footer and mobile menu.
  return page.getByRole(target.role, { name: target.name }).first();
}

// Next dev-server HMR websocket noise is not an app error; it is
// counted separately so the record stays honest.
function isHmrNoise(text) {
  return text.includes("/_next/hmr") && text.includes("WebSocket");
}

// One shared context for all flows in a run: cookies persist, so a
// sign-in flow first and a sign-out flow last bracket the majors.
const context = await browser.newContext();

async function runFlow(flow) {
  const page = await context.newPage();
  const errors = [];
  let ignored = 0;
  page.on("console", (m) => {
    if (m.type() !== "error") return;
    if (isHmrNoise(m.text())) ignored += 1;
    else errors.push(m.text());
  });
  page.on("pageerror", (e) => errors.push(String(e)));
  const shots = [];
  let failedStep = null;
  try {
    for (const [index, step] of flow.steps.entries()) {
      try {
        if (step.do === "goto") {
          const response = await page.goto(base + routes.get(step.route), {
            waitUntil: "networkidle",
          });
          if (!response || response.status() !== 200) {
            throw new Error(`goto ${step.route} answered ${response?.status()}`);
          }
        } else if (step.do === "click") {
          await locator(page, step).click();
        } else if (step.do === "fill") {
          const value = step.value_env ? process.env[step.value_env] : step.value;
          if (value === undefined) throw new Error(`environment ${step.value_env} is not set`);
          await locator(page, step).fill(value);
        } else if (step.do === "expect-text") {
          await page.getByText(step.text).first().waitFor({ state: "visible" });
        } else if (step.do === "expect-url") {
          await page.waitForURL((url) => url.href.includes(step.contains));
        } else if (step.do === "screenshot") {
          const path = join(outDir, `flow-${flow.id}-${step.name || index}.png`);
          await page.screenshot({ path });
          shots.push(path);
        }
      } catch (error) {
        failedStep = { index, do: step.do, error: String(error).split("\n")[0] };
        break;
      }
    }
    const finalShot = join(outDir, `flow-${flow.id}-final.png`);
    await page.screenshot({ path: finalShot }).catch(() => {});
    shots.push(finalShot);
  } finally {
    var finalUrl = page.url();
    await page.close();
  }
  return {
    id: flow.id,
    ok: failedStep === null && errors.length === 0,
    failed_step: failedStep,
    console_errors: errors.slice(0, 10),
    ignored_hmr_errors: ignored,
    screenshots: shots,
    final_url: finalUrl,
  };
}

let record;
if (arg("screenshot")) {
  const route = arg("screenshot");
  const page = await browser.newPage();
  const errors = [];
  let ignored = 0;
  page.on("console", (m) => {
    if (m.type() !== "error") return;
    if (isHmrNoise(m.text())) ignored += 1;
    else errors.push(m.text());
  });
  page.on("pageerror", (e) => errors.push(String(e)));
  const response = await page.goto(base + route, { waitUntil: "networkidle" });
  const path = join(outDir, "shot" + route.replaceAll("/", "_") + ".png");
  await page.screenshot({ path });
  record = {
    ok: response?.status() === 200 && errors.length === 0,
    route,
    status: response?.status() ?? null,
    console_errors: errors.slice(0, 10),
    ignored_hmr_errors: ignored,
    screenshots: [path],
  };
  await page.close();
} else {
  const ids = (arg("flows") || "").split(",").filter(Boolean);
  const results = [];
  for (const id of ids) {
    results.push(await runFlow(flows.get(id)));
  }
  record = { ok: results.every((r) => r.ok), flows: results };
}

await browser.close();
console.log(JSON.stringify(record));
process.exit(record.ok ? 0 : 1);
