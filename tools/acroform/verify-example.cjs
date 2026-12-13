// With Playwright and Firefox installed, run:
// node tools/acroform/verify-example.cjs target/debug/typst
// Only run scripts from the locally compiled synthetic fixture.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { firefox } = require("playwright");

async function openForm(browser, path) {
  // Keep the annotation layers on both pages in view at the same time.
  const page = await browser.newPage({ viewport: { width: 1300, height: 2500 } });
  page.setDefaultTimeout(15000);
  await page.goto(pathToFileURL(path).href);
  await page.locator('.annotationLayer input[name="q12"]').scrollIntoViewIfNeeded();
  return page;
}

async function checkForm(page, first, last, currency) {
  const values = { sum: 0 };
  for (let i = 1; i <= 12; i++) {
    const quantity = i === 1 ? first : i === 12 ? last : 1;
    values["q" + i] = quantity;
    values["line" + i] = quantity * i * 10;
    values.sum += values["line" + i];
  }
  await page.waitForFunction(([expected, unit]) => {
    const widgets = document.querySelectorAll('.annotationLayer select[name="currency"]');
    return widgets.length === 13 && Array.from(widgets).every(w => w.value === unit)
      && Object.entries(expected).every(([name, value]) =>
        document.querySelector('.annotationLayer input[name="' + name + '"]')?.value === String(value)
      );
  }, [values, currency]);
}

async function enter(page, name, value) {
  const field = page.locator('.annotationLayer input[name="' + name + '"]');
  await field.click();
  await field.press("ControlOrMeta+a");
  await page.keyboard.type(value);
  await field.press("Tab");
}

async function run() {
  const launch = enabled => firefox.launch({
    firefoxUserPrefs: { "pdfjs.disabled": false, "pdfjs.enableScripting": enabled },
  });
  const dir = mkdtempSync(join(tmpdir(), "typst-example-"));
  let editor, reader;
  try {
    editor = await launch(true);
    reader = await launch(false);
    for (const lang of ["de", "en", "es", "fr", "pt"]) {
      const original = join(dir, lang + ".pdf");
      const saved = join(dir, lang + "-saved.pdf");
      execFileSync(process.argv[2], [
        "compile", "--ignore-system-fonts", "--input", "lang=" + lang,
        join(__dirname, "example.typ"), original,
      ]);
      const page = await openForm(editor, original);
      await checkForm(page, 1, 1, "EUR");
      await enter(page, "q1", "3x");
      await checkForm(page, 3, 1, "EUR");
      await enter(page, "q12", "2");
      await checkForm(page, 3, 2, "EUR");
      const unit = page.locator('.annotationLayer select[name="currency"]').last();
      await unit.focus();
      await unit.selectOption("MZN");
      await unit.press("Tab");
      await checkForm(page, 3, 2, "MZN");
      const bytes = await page.evaluate(async () =>
        Array.from(await window.PDFViewerApplication.pdfDocument.saveDocument())
      );
      writeFileSync(saved, Buffer.from(bytes));
      await page.close();

      // Reopen without scripting so calculations cannot mask a stale saved total.
      const reopened = await openForm(reader, saved);
      await checkForm(reopened, 3, 2, "MZN");
      const fields = await reopened.evaluate(() =>
        window.PDFViewerApplication.pdfDocument.getFieldObjects()
      );
      assert.equal(fields.sum[0].value, "920");
      assert.equal(fields.sum[0].defaultValue, "780");
      await reopened.close();
      console.log("Firefox", editor.version(), lang, "edit, save and reopen OK");
    }
  } finally {
    await Promise.all([reader?.close(), editor?.close()]);
    rmSync(dir, { recursive: true, force: true });
  }
}

run().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
