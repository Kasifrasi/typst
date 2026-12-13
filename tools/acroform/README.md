# Native interactive PDF examples

Use the CLI from this branch. The workspace pins krilla and krilla-svg to
the same revision. Building or generating the examples requires no Java.
All scripts and values in this directory are synthetic.

```sh
cargo build --locked -p typst-cli
bin=target/debug/typst
tool=tools/acroform
"$bin" compile "$tool/actions.typ" actions.pdf
"$bin" compile --pdf-standard a-4 "$tool/mixed.typ" mixed.pdf
"$bin" compile --input lang=de "$tool/example.typ" amounts.pdf
```

## Authoring

- Use `pdf-keystroke`, `pdf-validate`, `pdf-format` and `pdf-calculate` on
  textboxes, dropdowns or lists. Only embed trusted source. Typst writes
  these actions without running them. Supply initial values and, for
  formatted textboxes, an optional `pdf-initial-display`.
- Set `pdf-calculation-order` on calculating fields. Smaller numbers go first,
  with document order breaking ties. The default is zero. In mixed.typ one
  quantity edit updates a subtotal, then an editable choice, then a total.
  The source places the total first to exercise the exported order.
- Use `pdf-shared: true` and the same explicit name for every placement of a
  dropdown. Its options, initial selection, flags, actions and order must
  agree. Its editing style belongs to the field. Each widget has its own
  rectangle and initial drawing. Use `pdf-editable: true` for free entry.
  Duplicate options are rejected. The availability of free typing depends
  on the viewer.
- Use `pdf-sort-locale: "de-DE"` on a dropdown or listbox for German
  alphabetical order. For example, German places Ä before Z and Swedish
  (`"sv-SE"`) places Ä after Z. Sorting uses display labels, preserves export
  values and keeps equal labels in source order. The default is source order.
  Supply the same locale on every placement of a shared dropdown.
- Set `pdf-auto-size: true` to request automatic editing size in /DA. Typst
  still draws the initial content at the specified size. Disable scrolling
  with `pdf-scrollable: false` on textboxes. Set `pdf-spellcheck: false` on
  editable dropdowns to disable spell-checking. The existing textbox option
  remains `spellcheck`.
- PDF/A-1 through PDF/A-3 reject these field actions. PDF/A-4 and PDF 2.0
  require a supported editing font. The examples use a bundled static
  TrueType font where needed. Validate original and edited files separately.

## Experimental PDF/UA-2

Use `--pdf-standard ua-2` for PDF 2.0 or `--pdf-standard a-4,ua-2`
for both profiles. Supply a descriptive form label for each field. Typst
copies the accessible name to each widget's /Contents. For repeated
controls, review the name in context on each page. The profile includes
metadata and form checks. Verify the exported file with an independent
validator and assistive technology before relying on its accessibility.

## Check the generated files

Use Python with pypdf and assertions enabled. The browser checks require
Playwright with Firefox. Run them only on these trusted examples.

```sh
python3 "$tool/check.py" "$bin"
python3 "$tool/check-example.py" "$bin" --out samples
python3 "$tool/check-example.py" "$bin" --pdf-standard 2.0
python3 "$tool/check-example.py" "$bin" --pdf-standard ua-2
python3 "$tool/check-example.py" "$bin" --pdf-standard a-4,ua-2 --out combined
verapdf --format text combined/*.pdf
python3 "$tool/check-example.py" "$bin" --pdf-standard ua-1 --out ua
verapdf --format text -f ua1 ua/example-*.pdf
verapdf --format text mixed.pdf
node "$tool/roundtrip.cjs" "$bin"
node "$tool/verify-example.cjs" "$bin"
```

The example suite uses de, en, es, fr and pt. One currency field has
13 widgets across two pages. Twelve line calculations precede the sum.
The total starts at 780. Enter 3 in the first quantity and 2 in the last
to obtain 800 then 920. Choose MZN in the last dropdown. Check all copies
after saving and reopening with scripting disabled. A successful Firefox
test provides no assurance about other readers or physical printing.

## Reference comparison

For the pin update from 18d0131 run the model/form.typ tests in the
parent checkout and the new checkout. Compare their stores with pypdf
and pypdfium2 before accepting new PDF hashes.

```sh
python3 tools/acroform/compare.py path/to/old/tests/store tests/store --render --upgrade
```

This one-time comparison requires explicit zero-width borders on the
new widgets. It allows dropping redundant list indices for an empty
selection or a uniquely specified single value. Missing rollover and
down states in the old file must match their normal drawings in the new
file. Use the default comparison for subsequent changes.

## Exporting selected pages

A page range filters visible widgets. A calculation on a selected page may
still depend on a field from an omitted page. The PDF retains the field
tree, values, editing styles and actions for those dependencies. Never use
page selection to remove sensitive values. A shared dropdown uses the
first exported placement's style. If the selected radio is excluded, the
remaining options start unselected. Distinct buttons may share an export
name while only the labelled selection has an active appearance.

### Optional editing font checks

With fontTools and pypdf installed, pass the matching Krilla checkout.
Temporary test fonts stay outside the source tree. The check embeds the
second face of a generated collection and two weights of both variable
fonts. It reads the editing resources and verifies previously unused
characters, glyph counts, checksums and weight.

```sh
python3 "$tool/check-fonts.py" "$bin" /path/to/krilla --out font-examples
verapdf --format text font-examples/*-a-4.pdf
```
