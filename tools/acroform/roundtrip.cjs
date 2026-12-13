// With Playwright and its Firefox installed, run:
// node tools/acroform/roundtrip.cjs target/debug/typst
// Only the self-contained actions.typ fixture is loaded with scripting enabled.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { firefox } = require("playwright");

async function openForm(path, scripting, test) {
  const browser = await firefox.launch({
    firefoxUserPrefs: {
      "pdfjs.disabled": false,
      "pdfjs.enableScripting": scripting,
    },
  });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(10000);
    await page.goto(pathToFileURL(path).href);
    const qty = page.locator('.annotationLayer input[name="qty"]');
    await qty.waitFor();
    await test(page, qty);
    console.log("Firefox", browser.version(), scripting ? "edit and save" : "reopen", "OK");
  } finally {
    await browser.close();
  }
}

async function checkResult(page, expected) {
  await page.waitForFunction(([qty, subtotal, total]) => {
    const value = name =>
      document.querySelector('.annotationLayer input[name="' + name + '"]')?.value;
    return value("qty") === qty && value("subtotal") === subtotal && value("total") === total;
  }, expected);
}

async function checkCurrency(page, expected) {
  await page.waitForFunction(value => {
    const widgets = document.querySelectorAll('.annotationLayer [name="unit"]');
    return widgets.length === 2 && Array.from(widgets).every(widget => widget.value === value);
  }, expected);
}

async function roundtrip() {
  const dir = mkdtempSync(join(tmpdir(), "typst-form-"));
  const original = join(dir, "actions.pdf");
  const saved = join(dir, "saved.pdf");
  try {
    execFileSync(process.argv[2], ["compile", join(__dirname, "actions.typ"), original]);
    await openForm(original, true, async (page, qty) => {
      await checkResult(page, ["2", "4", "[5]"]);
      await checkCurrency(page, "EUR");
      const enter = async input => {
        await qty.click();
        await qty.press("ControlOrMeta+a");
        await page.keyboard.type(input);
        await qty.press("Tab");
      };
      // Only the validation action can turn 12 into 9. Both calculations
      // must see the normalized value, even before saving the document.
      await enter("12");
      await checkResult(page, ["9", "18", "[19]"]);
      await enter("3x");
      await checkResult(page, ["3", "6", "[7]"]);
      const currency = page.locator('.annotationLayer [name="unit"]').last();
      await currency.selectOption("USD");
      await currency.press("Tab");
      await checkCurrency(page, "USD");
      const bytes = await page.evaluate(async () =>
        Array.from(await window.PDFViewerApplication.pdfDocument.saveDocument())
      );
      writeFileSync(saved, Buffer.from(bytes));
    });
    // Prevent scripts from repairing missing values on reopen.
    await openForm(saved, false, async page => {
      await checkResult(page, ["3", "6", "[7]"]);
      await checkCurrency(page, "USD");
      const fields = await page.evaluate(() =>
        window.PDFViewerApplication.pdfDocument.getFieldObjects()
      );
      assert.equal(fields.total[0].value, "7");
      assert.equal(fields.total[0].defaultValue, "5");
    });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

roundtrip().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
