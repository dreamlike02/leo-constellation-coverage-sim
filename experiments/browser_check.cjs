// Optional smoke test against a local running M5. Requires Playwright.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");

async function test() {
  const dir = path.resolve(__dirname, "../.work");
  fs.mkdirSync(dir, { recursive: true });
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME_PATH || undefined
  });
  try {
    const page = await browser.newPage({viewport:{width:1440, height:1040}});
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/*", route => {
      const url = new URL(route.request().url());
      return url.hostname === "127.0.0.1" || ["data:", "blob:"].includes(url.protocol)
        ? route.continue() : route.abort();
    });
    page.setDefaultTimeout(9000);
    await page.goto("http://127.0.0.1:" + (process.env.DASH_PORT || 8050));
    const card = page.locator("#kpi strong").first();
    const slider = page.locator("#time [role=slider]");
    await page.locator("#pass-label").filter({hasText:"ONEWEB-0012"}).waitFor();
    for (const id of ["map", "heat", "series"])
      await page.locator("#" + id + " .js-plotly-plot").waitFor();
    assert.equal(await card.innerText(),"45");
    const delays = [], drags = [];
    async function drag(name, direction) {
      const handle = await slider.boundingBox();
      const before = await slider.getAttribute("aria-valuenow");
      const x = handle.x + handle.width / 2, y = handle.y + handle.height / 2;
      await page.mouse.move(x,y);
      await page.mouse.down();
      await page.mouse.move(x + direction*89, y, {steps: 8});
      const t = performance.now();
      await page.mouse.up();
      await page.waitForFunction(old => document.querySelector("#time [role=slider]")
        .getAttribute("aria-valuenow") !== old, before);
      const i = Number(await slider.getAttribute("aria-valuenow"));
      const clock = new Date(Date.UTC(2026,9,26,16,36,21) + 300000*i);
      const label = clock.toISOString().slice(5,16).replace("T"," ");
      await page.locator("#map .gtitle").filter({hasText:label}).waitFor();
      await page.locator("#time-label").filter({hasText:(i+1)+" of 289"}).waitFor();
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() =>
        requestAnimationFrame(() => resolve(true)))));
      drags.push({name, index:i, ms: Math.round(performance.now()-t)});
    }
    async function cycle(name) {
      for(const delta of [1,1,1,-1,-1]) await drag(name,delta);
      await slider.press("Home");
      await page.locator("#map .gtitle").filter({hasText:"16:36"}).waitFor();
      await measure(1);
    }
    async function measure(index) {
      const t = performance.now();
      await slider.press(index === 1 ? "ArrowRight" : "ArrowLeft");
      await page.locator("#map .gtitle").filter({hasText: index === 1 ? "16:41" : "16:36"}).waitFor();
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() =>
        requestAnimationFrame(() => resolve(true)))));
      delays.push(Math.round(performance.now()-t));
    }
    await measure(1);
    assert.equal(await card.innerText(), "44");
    await page.screenshot({path:path.join(dir, "dashboard.png"), fullPage:true});
    await page.locator("#elev [role=slider]").press("End");
    await page.locator("#pass-label").filter({hasText:"30°"}).waitFor();
    assert.equal(await card.innerText(),"9");
    await cycle("OneWeb");
    for(const name of ["Iridium", "Starlink"]) {
      await page.locator("#const").click();
      await page.getByText(new RegExp("^"+name+"\\s*\\(")).first().click();
      await page.locator("#heat .gtitle").filter({hasText:name}).waitFor();
      await measure(0);
      await measure(1);
      await cycle(name);
    }
    await page.locator("#play").click();
    await page.locator("#time-label").filter({hasText:"3 of 289"}).waitFor();
    await page.locator("#play").click();
    assert.deepEqual(errors, []);
    console.log("Slider keyboard input to map title + two frames (ms):", delays);
    console.log("Slider mouse release to map title + two frames (ms):", drags);
    fs.writeFileSync(path.join(dir,"ui.json"),JSON.stringify({version:browser.version(), delays, drags},null,2));
    assert.ok(Math.max(...delays, ...drags.map(x => x.ms)) < 2000);
  } finally {
    await browser.close();
  }
}
test().catch(e => { console.error(e); process.exitCode = 1; });
