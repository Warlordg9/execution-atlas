const { chromium } = require("playwright"),
  fs = require("node:fs");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage({
      viewport: { width: 1440, height: 1010 },
      locale: "ru-RU",
    });
    p.setDefaultTimeout(5000);
    const errors = [],
      network = [];
    p.on("pageerror", (e) => errors.push(String(e)));
    p.on("request", (req) => {
      if (
        /^http/.test(req.url()) &&
        !req.url().startsWith("http://127.0.0.1:8091/")
      )
        network.push(req.url());
    });
    fs.mkdirSync("runs/browser", { recursive: true });
    const text = async (id) => p.locator(id).innerText();
    await p.goto(pathToFileURL("runs/app/Execution_Atlas.html").href);
    assert.match(await text("#metrics"), /72,22/);
    await p.screenshot({ path: "runs/browser/overview.png", fullPage: true });
    const pdf = await p.pdf({
      path: "runs/browser/report.pdf",
      printBackground: true,
      preferCSSPageSize: true,
    });
    assert.equal(
      (pdf.toString("latin1").match(/\/Type\s*\/Page\b/g) || []).length,
      1,
    );
    await p.click("#review");
    assert.match(await text("#body"), /устарел/);
    await p.click("[data-group='1']");
    assert.match(await text("#metrics"), /259,72/);
    await p.click("#double");
    assert.match(await text("#metrics"), /240,62/);
    await p.selectOption("#variant", "2");
    assert.match(await text("#metrics"), /−49,87/);
    await p.click("#inspect");
    assert.match(await text("#content"), /Ridge/);
    await p.click("#close");
    await p.click("#agents");
    assert.equal(await p.locator("#body tr").count(), 89);
    await p.getByText("2025-06-20", { exact: true }).click();
    assert.match(await text("#content"), /−15,73/);
    await p.click("#close");
    await p.click("[data-group='2']");
    assert.match(await text("#metrics"), /15,30/);
    await p.click("[data-tab=events]");
    await p.click("#body tr:first-child button");
    assert.match(await text("#content"), /F02/);
    await p.click("#close");
    await p.click("[data-group='0']");
    await p.setViewportSize({ width: 390, height: 844 });
    await p.screenshot({ path: "runs/browser/mobile.png", fullPage: true });
    for (const i of [0, 1, 2]) {
      await p.click('[data-group="' + i + '"]');
      const count = await p.locator("#variant option").count();
      for (let j = 0; j < count; j++) {
        await p.selectOption("#variant", String(j));
        for (const m of ["base", "double"]) {
          await p.click("#" + m);
          assert.ok(
            await p.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
          );
          assert.ok(!/NaN|undefined/.test(await text("main")));
        }
      }
    }
    await p.goto("http://127.0.0.1:8091/");
    await p.click("#upload");
    await p.setInputFiles("#orders", "examples/orders.csv");
    await p.setInputFiles("#fills", "examples/orders.csv");
    await p.click("#run");
    await p.waitForSelector("#error:not(:empty)");
    await p.setInputFiles("#fills", "examples/fills.csv");
    await p.click("#run");
    await p.waitForSelector("#modal", { state: "hidden" });
    assert.match(await text("#title"), /Ваш журнал/);
    assert.match(await text("#metrics"), /15,30/);
    await p.selectOption("#variant", "1");
    assert.match(await text("#metrics"), /2,62/);
    await p.click("#reset");
    for (const mismatch of [false, true]) {
      await p.click("#upload");
      const source = "examples/pilot/day-2/";
      for (const field of ["orders", "fills", "mapping", "control"]) {
        const name = field + (field === "mapping" ? ".json" : ".csv");
        const file = source + name;
        await p.setInputFiles(
          "#" + field,
          mismatch && field === "control"
            ? {
                name,
                mimeType: "text/csv",
                buffer: Buffer.from(
                  fs.readFileSync(file, "utf8").replace("-0.9", "-0.7"),
                ),
              }
            : file,
        );
      }
      await p.click("#run");
      await p.waitForSelector("#modal", { state: "hidden" });
      assert.match(await text("#evidence"), mismatch ? /REVIEW/ : /PASS/);
      assert.match(await text("#metrics"), /2,30/);
      if (mismatch) {
        await p.click("#explain");
        assert.match(await text("#diff"), /A01/);
        assert.match(await text("#diff"), /Всего RUB/);
        await p.click("#close");
      }
      await p.setViewportSize({ width: 1440, height: 1010 });
      await p.screenshot({
        path: "runs/browser/" + (mismatch ? "review" : "pilot") + ".png",
        fullPage: true,
      });
      await p.click("#double");
      assert.match(await text("#verdict"), /вне контрольной/);
      await p.click("#reset");
      assert.equal(await p.locator("#audit").isVisible(), false);
    }
    await p.goto(pathToFileURL("runs/app/demo/review.html").href);
    assert.match(await text("#title"), /Учебная сверка/);
    assert.match(await text("#period"), /3 заявки/);
    assert.match(await text("#verdict"), /расхождений 4/);
    await p.click("#explain");
    assert.equal(await p.locator("#diff tr").count(), 4);
    await p.click("#close");
    await p.goto(pathToFileURL("runs/app/docs/Pilot.html").href);
    const setRun = async (id, day) => {
      await p.setInputFiles(id, "runs/day-" + day + "/manifest.json");
      await p.waitForFunction(
        ([selector]) =>
          document.querySelector(selector).textContent.includes("PASS"),
        [id === "#first" ? "#result1" : "#result2"],
      );
    };
    await setRun("#first", 1);
    await setRun("#second", 2);
    assert.match(await text("#why"), /Учебные/);
    await p.fill("#manual", "40");
    await p.fill("#atlas", "12");
    assert.match(await text("#speed"), /цель выполнена/);
    await p.screenshot({ path: "runs/browser/acceptance.png", fullPage: true });
    const act = await p.pdf({ printBackground: true, preferCSSPageSize: true });
    assert.equal(
      (act.toString("latin1").match(/\/Type\s*\/Page\b/g) || []).length,
      1,
    );
    assert.deepEqual(network, []);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
