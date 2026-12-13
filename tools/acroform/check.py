"""Run python tools/acroform/check.py target/debug/typst with pypdf installed."""

import subprocess
import sys
import tempfile
from pathlib import Path

from pypdf import PdfReader


def compile_form(source, *args, error=None):
    with tempfile.TemporaryDirectory() as directory:
        pdf = Path(directory) / "form.pdf"
        result = subprocess.run(
            [sys.argv[1], "compile", *args, "-", pdf],
            input=source, text=True, capture_output=True,
        )
        if error is not None:
            assert result.returncode and error in result.stderr, result.stderr
            return result.stderr
        assert result.returncode == 0, result.stderr
        return PdfReader(pdf).trailer["/Root"]["/AcroForm"]


def initial_text(field):
    """Read the actual normal appearance, independently of the field value."""
    appearance = field["/AP"]["/N"]
    page = field.indirect_reference.pdf.pages[0]
    return page.extract_xform_text(appearance)


example = Path(__file__).with_name("actions.typ").read_text(encoding="utf-8")
form = compile_form(example)
fields = {ref.get_object()["/T"]: ref.get_object() for ref in form["/Fields"]}
assert list(fields) == ["qty", "total", "subtotal", "unit"]
assert list(form["/CO"]) == [form["/Fields"][2], form["/Fields"][1]]
assert fields["total"]["/V"] == fields["total"]["/DV"] == "5"
assert initial_text(fields["total"]) == "[5]"
assert initial_text(fields["subtotal"]) == "4"
assert fields["unit"]["/Ff"] & (1 << 18)
expected_actions = {
    "qty": {
        "/K": "event.rc = event.willCommit || /^[0-9]*$/.test(event.change);",
        "/V": "event.rc = /^[0-9]+$/.test(event.value); if (event.rc) event.value = Math.min(9, Number(event.value));",
    },
    "total": {
        "/C": "event.value = Number(this.getField('subtotal').value) + 1;",
        "/F": "event.value = '[' + event.value + ']';",
    },
    "subtotal": {"/C": "event.value = Number(this.getField('qty').value) * 2;"},
}
for field, expected in expected_actions.items():
    actions = fields[field]["/AA"]
    assert set(actions) == set(expected)
    for key, source in expected.items():
        assert actions[key]["/S"] == "/JavaScript"
        assert actions[key]["/JS"] == source


# A script alone must never run during export. The display can have more
# characters than the stored value, except in a fixed-width grid.
raw = compile_form(example.replace('pdf-initial-display: "[5]",', 'max-length: 1,'))
assert initial_text(raw["/Fields"][1].get_object()) == "5"
decorated = compile_form(example.replace('value: "5",', 'value: "5", max-length: 1,'))
assert initial_text(decorated["/Fields"][1].get_object()) == "[5]"
for missing in ('value: "5",', f'pdf-format: "{expected_actions["total"]["/F"]}",'):
    compile_form(example.replace(missing, ""), error="requires both value and pdf-format")
compile_form(
    example.replace('value: "5",', 'value: "5", kind: "fixed-width", max-length: 2,'),
    error="exceeds the number of fixed-width cells",
)

# An SVG label must stay searchable when a form is exported. Do not
# confuse the image's alternate text with its actual PDF text operators.
label = compile_form('''#set text(font: "Libertinus Serif")
#form[
  #form.label(<qty>)[
    #image(bytes(```
      <svg width="100" height="22" xmlns="http://www.w3.org/2000/svg">
        <text x="0" y="16">Quantity</text>
      </svg>
    ```.text), alt: "Item count")
  ]
  #form.textbox(name: "qty", value: "2") <qty>
]
''', "--ignore-system-fonts")
assert "Quantity" in label.indirect_reference.pdf.pages[0].extract_text()

plain = compile_form('#form[#form.textbox(name: "plain")]')
assert "/CO" not in plain and "/AA" not in plain["/Fields"][0].get_object()
ordered = compile_form('''#form[
  #form.textbox(name: "a.x", pdf-calculate: "event.value = 1;")
  #form.textbox(name: "b", pdf-calculate: "event.value = 2;")
  #form.textbox(name: "a.y", pdf-calculate: "event.value = 3;")
]''')
assert [ref.get_object()["/T"] for ref in ordered["/CO"]] == ["x", "b", "y"]
long = compile_form('#form[#form.textbox(pdf-format: "/*é*/" * 4000)]')
stream = long["/Fields"][0].get_object()["/AA"]["/F"]["/JS"]
assert stream.get_data().decode("utf-16") == "/*é*/" * 4000
# The older archival profiles reject additional actions independently of
# which editing font is selected.
for profile in ("a-1a", "a-1b", "a-2a", "a-2b", "a-2u", "a-3a", "a-3b", "a-3u"):
    compile_form(example, "--pdf-standard", profile, error="additional actions")

# Keep the standard editing font on PDF 1.x. PDF 2.0 requires a real font,
# including for empty widgets that have no initial glyphs to draw.
legacy_fonts = form["/DR"]["/Font"]
assert legacy_fonts and all(
    ref.get_object()["/Subtype"] == "/Type1" for ref in legacy_fonts.values()
)
embedded = '#set text(font: "DejaVu Sans Mono")\n'
for profile in ("2.0", "a-4", "a-4f", "a-4e"):
    modern = compile_form(
        embedded + example, "--ignore-system-fonts", "--pdf-standard", profile,
    )
    fonts = modern["/DR"]["/Font"]
    assert len(fonts) == 1
    name = next(iter(fonts))
    font = fonts[name]
    assert font["/Subtype"] == "/Type0"
    assert font["/BaseFont"] == "/DejaVuSansMono"
    assert font["/Encoding"] == "/Identity-H"
    descendant = font["/DescendantFonts"][0].get_object()
    assert descendant["/Subtype"] == "/CIDFontType2"
    program = descendant["/FontDescriptor"]["/FontFile2"].get_data()
    assert program.startswith(b"\x00\x01\x00\x00")
    # Greek capital omega never appears in the fixture. The editing font
    # must cover it independently of the page and appearance subsets.
    assert b"<03A9>" in font["/ToUnicode"].get_data().upper()
    for ref in modern["/Fields"]:
        field = ref.get_object()
        assert field["/DA"].split()[0] == name
        assert field.get("/AA") == fields[field["/T"]].get("/AA")
    assert list(modern["/CO"]) == [modern["/Fields"][2], modern["/Fields"][1]]

# PDF/UA-2 requires PDF 2.0, tags and descriptions on these widgets.
unlabeled = embedded + '#set document(title: "Test")\n#form[#form.textbox()]'
for profile, reason in [
    ("ua-2", "a PDF/UA-2 form widget needs a description"),
    ("1.7,ua-2", "PDF 1.7 is not compatible with PDF/UA-2"),
    ("ua-1,ua-2", "choose at most one PDF/UA standard"),
]:
    compile_form(unlabeled, "--pdf-standard", profile, error=reason)
compile_form(
    unlabeled, "--pdf-standard", "ua-2", "--pdf-tagged=false",
    error="cannot disable PDF tags when exporting a PDF/UA-2 document",
)

empty = compile_form(
    embedded + '#form[#form.textbox() #form.choice(options: ("x",), multiple: true)]',
    "--ignore-system-fonts", "--pdf-standard", "2.0",
)
assert len(empty["/DR"]["/Font"]) == 1
for ref in empty["/Fields"]:
    assert ref.get_object()["/DA"].split()[0] in empty["/DR"]["/Font"]
# Static OpenType CFF1 is usable as an editing font even for a blank field.
cff = compile_form(
    '#set text(font: "Libertinus Serif")\n#form[#form.textbox()]',
    "--ignore-system-fonts", "--pdf-standard", "2.0",
)
font_key = cff["/Fields"][0].get_object()["/DA"].split()[0]
font = cff["/DR"]["/Font"][font_key]
cid = font["/DescendantFonts"][0].get_object()
assert cid["/Subtype"] == "/CIDFontType0" and "LibertinusSerif" in font["/BaseFont"]
assert cid["/FontDescriptor"]["/FontFile3"]["/Subtype"] == "/OpenType"

compile_form('#form[#form.textbox(pdf-calculation-order: 1)]',
             error="pdf-calculation-order requires pdf-calculate")
compile_form('#form[#form.choice(options: ("x",), multiple: true, pdf-editable: true)]',
             error="pdf-editable requires a dropdown")

for name in ("", ".x", "x.", "x..y"):
    message = compile_form(f'#form[#form.textbox(name: "{name}")]',
                           error="has an empty component")
    assert f'"{name}"' in message and "<stdin>:1:" in message

# Only the labelled radio is selected even if its sibling exports the same text.
radio = '''#form[#form.radio-group(selected: <second>)[
    #form.radio(value: "same") <first>
    #form.radio(value: "same") <second>
]]'''
group = compile_form(radio)["/Fields"][0].get_object()
assert group["/V"] == group["/DV"] == "/same"
assert [ref.get_object()["/AS"] for ref in group["/Kids"]] == ["/Off", "/same"]
assert not group["/Ff"] & (1 << 25)
compile_form(radio.replace("same", "Off", 1), error="PDF reserves the radio button value")

# A group can span pages. Never point to an option omitted by --pages.
split_radio = (
    '#set page(width: 8cm, height: 6cm, margin: 1cm)\n'
    '#form[#form.radio-group(selected: <first>)[#form.radio(value: "foo") <first>\n\n'
    + 'row\n\n' * 6 + '#form.radio(value: "bar") <second>]]'
)
for page, expected in (("1", "/foo"), ("2", "/Off")):
    group = compile_form(split_radio, "--ignore-system-fonts", "--pages", page)
    field = group["/Fields"][0].get_object()
    assert field["/V"] == field["/DV"] == field["/AS"] == expected

dropdown = '#form.choice(name: "currency", options: ("EUR", "USD"), pdf-shared: true)'
shared = compile_form(f"#form[{dropdown} #pagebreak() {dropdown}]")
assert len(shared["/Fields"]) == 1
parent = shared["/Fields"][0]
kids = parent.get_object()["/Kids"]
assert len(kids) == 2
assert all(kid.get_object().raw_get("/Parent") == parent for kid in kids)
assert kids[0].get_object().raw_get("/P") != kids[1].get_object().raw_get("/P")

# The source uses Unicode code point order. The selected exports must follow
# their labels through sorting in both the PDF dictionary and the drawing.
places = 'options: (b: "Berlin", z: "Zürich", a: "Ägypten")'
for locale, order in [(None, "bza"), ("de-DE", "abz"), ("sv-SE", "bza")]:
    sort = f', pdf-sort-locale: "{locale}"' if locale else ""
    listing = f'#form.choice({places}, multiple: true, value: ("z", "a"){sort})'
    field = compile_form(f"#form[{listing}]")["/Fields"][0].get_object()
    assert bool(field["/Ff"] & (1 << 19)) == bool(locale)
    assert [key for key, label in field["/Opt"]] == list(order)
    assert field["/V"] == field["/DV"] == [key for key in order if key != "b"]
    assert field["/I"] == [i for i, key in enumerate(order) if key != "b"]
    drawing = initial_text(field)
    positions = [drawing.index(label) for key, label in field["/Opt"]]
    assert positions == sorted(positions)

sorted_choice = f'''#form.choice({places}, name: "place", value: "a",
    pdf-shared: true, pdf-sort-locale: "de-DE")'''
shared = compile_form(f"#form[{sorted_choice} #pagebreak() {sorted_choice}]")
assert len(shared["/Fields"]) == 1
field = shared["/Fields"][0].get_object()
assert field["/V"] == field["/DV"] == "a"
assert field["/Opt"][0] == ["a", "Ägypten"] and len(field["/Kids"]) == 2
assert all("Ägypten" in initial_text(k.get_object()) for k in field["/Kids"])
different_sort = sorted_choice.replace("de-DE", "sv-SE")
compile_form(f"#form[{sorted_choice} {different_sort}]", error="inconsistent shared dropdown")
compile_form("#form[" + sorted_choice.replace("de-DE", "bad tag") + "]",
             error="invalid pdf-sort-locale")


# Physical widget pages must keep their logical labels, even if a page
# number cannot be expressed as a positive signed 32-bit PDF /St offset.
def check_labels(start, expected, *args):
    source = (
        '#set page(numbering: "§ 1")\n'
        f'#counter(page).update({start})\n'
        f'#form[{dropdown} #pagebreak() {dropdown} #pagebreak() {dropdown}]'
    )
    result = compile_form(source, *args)
    pdf = result.indirect_reference.pdf
    assert pdf.page_labels == expected, pdf.page_labels
    widgets = result["/Fields"][0].get_object()["/Kids"]
    assert [w.get_object().raw_get("/P") for w in widgets] == [
        page.indirect_reference for page in pdf.pages
    ]


check_labels(0, ["§ 0", "§ 1", "§ 2"])
check_labels(2147483646, ["§ 2147483646", "§ 2147483647", "§ 2147483648"])
check_labels(4294967296, ["§ 4294967296", "§ 4294967298"], "--pages", "1,3")

different = dropdown.replace("USD", "GBP")
compile_form(f"#form[{dropdown} {different}]", error="inconsistent shared dropdown")
ordinary = dropdown.replace(", pdf-shared: true", "")
compile_form(f"#form[{ordinary} {ordinary}]", error="two distinct form fields")

# One field has one editing style, but each widget has its own geometry.
def placements(first, second):
    return f"#form[{first} #pagebreak() {second}]"


for style, prop in [
    ('text(font: "DejaVu Sans Mono")', "font"),
    ('text(weight: "bold")', "font"),
    ("text(size: 17pt)", "font size"),
    ("text(fill: blue)", "text color"),
    ("text(fill: luma(0, 50%))", "text opacity"),
    ("align(right)", "horizontal alignment"),
]:
    message = compile_form(
        placements(dropdown, f"#{style}[{dropdown}]"),
        "--ignore-system-fonts",
        error=f"inconsistent {prop} for shared dropdown `currency`",
    )
    assert "the first exported widget is here" in message

# Compare editing fonts after PDF conversion. These two bundled families
# both resolve to Helvetica for editing in PDF 1.x.
regular = f'#text(font: "New Computer Modern")[{dropdown}]'
math = f'#text(font: "New Computer Modern Math")[{dropdown}]'
compile_form(placements(regular, math), "--ignore-system-fonts", "--pdf-standard", "1.7")
mono = f'#text(font: "DejaVu Sans Mono")[{dropdown}]'
bold = f'#text(weight: "bold")[{mono}]'
compile_form(placements(mono, bold), "--ignore-system-fonts", "--pdf-standard", "2.0",
             error="inconsistent font for shared dropdown")

wide = dropdown[:-1] + ", width: 140pt)"
narrow = dropdown[:-1] + ", width: 80pt)"
styled = compile_form("#set text(size: 10pt)\n#set align(right)\n" + placements(wide, narrow))
field = styled["/Fields"][0].get_object()
assert field["/Q"] == 2 and " 10 Tf" in field["/DA"]
rects = [ref.get_object()["/Rect"] for ref in field["/Kids"]]
assert rects[0][2] - rects[0][0] > rects[1][2] - rects[1][0]

# Page selection can skip the canonical placement. The first exported
# widget determines the style, including when its dictionary is merged.
partial = compile_form(
    placements(dropdown, f"#align(right)[#text(size: 17pt)[{dropdown}]]"),
    "--pages", "2",
)
field = partial["/Fields"][0].get_object()
assert field["/Q"] == 2 and " 17 Tf" in field["/DA"]

# Editable dropdowns may start outside /Opt. Every placement draws the
# free text, but only the shared parent carries the current and reset values.
currency = Path(__file__).with_name("currency.typ").read_text(encoding="utf-8")
custom = compile_form(currency)
choices = [ref for ref in custom["/Fields"] if ref.get_object()["/FT"] == "/Ch"]
assert len(choices) == 1
parent = choices[0]
field = parent.get_object()
assert field["/Ff"] & (1 << 18)
assert field["/V"] == field["/DV"] == "MZN"
assert field["/Opt"] == ["EUR", "USD"] and "/I" not in field
assert len(field["/Kids"]) == 2
for kid in field["/Kids"]:
    widget = kid.get_object()
    assert widget.raw_get("/Parent") == parent
    assert not {"/V", "/DV", "/Opt", "/T", "/I"}.intersection(widget)
    assert "MZN" in initial_text(widget)

editable = dropdown[:-1] + ', pdf-editable: true, value: "MZN")'
other = editable.replace("MZN", "CAD")
compile_form(f"#form[{editable} {other}]", error="inconsistent shared dropdown")
compile_form(f"#form[{editable}]", "--features", "html", "--format", "html",
             error="unknown value")
compile_form('#form[#form.choice(options: ("EUR",), value: "MZN")]',
             error="unknown value")
compile_form('#form[#form.choice(options: ("EUR",), pdf-editable: true, value: ("MZN", "CAD"))]',
             error="field cannot have more than one value")
compile_form(f'#form[{editable.replace("USD", "EUR")}]', error="duplicate option")
for value, display in [("EUR", "Euro"), ("São Tomé", "São Tomé")]:
    source = f'''#form[#form.choice(
      options: ("EUR": "Euro"), pdf-editable: true, value: "{value}",
    )]'''
    choice = compile_form(source)["/Fields"][0].get_object()
    assert choice["/V"] == choice["/DV"] == value
    assert display in initial_text(choice)
    assert choice["/Opt"] == [["EUR", "Euro"]]

# Every widget of a shared dropdown has the same field actions. Calculation
# order spans text, list and dropdown fields and references each field once.
actions = """
    pdf-keystroke: "event.rc = true;",
    pdf-validate: "event.rc = !!event.value;",
    pdf-format: "event.value = String(event.value);",
    pdf-calculate: "event.value = 'USD';",
"""
combo = dropdown[:-1] + f""", {actions}
    value: "EUR", pdf-auto-size: true, pdf-editable: true, pdf-spellcheck: false,
    pdf-calculation-order: 2,
)"""
textbox = '''#form.textbox(name: "amount", value: "12", pdf-auto-size: true,
    pdf-scrollable: false, pdf-calculate: "event.value = 12;", pdf-calculation-order: 3)'''
listing = f'''#form.choice(name: "options", multiple: true, options: ("USD", "EUR"),
    {actions} pdf-calculation-order: 1)'''
mixed = compile_form(placements(f"{textbox} {combo} {listing}", combo))
amount, currency, options = mixed["/Fields"]
assert list(mixed["/CO"]) == [options, currency, amount]
assert len(currency.get_object()["/Kids"]) == 2
for ref in (options, currency):
    aa = ref.get_object()["/AA"]
    assert {key: aa[key]["/JS"] for key in aa} == {
        "/K": "event.rc = true;", "/V": "event.rc = !!event.value;",
        "/F": "event.value = String(event.value);", "/C": "event.value = 'USD';",
    }
for ref in (currency, amount):
    assert float(ref.get_object()["/DA"].split()[1]) == 0
assert "12" in initial_text(amount.get_object())
assert amount.get_object()["/Ff"] & (1 << 23)
assert currency.get_object()["/Ff"] & (1 << 22)
for changed in [
    combo.replace("event.rc = true", "event.rc = false"),
    combo.replace("order: 2", "order: 3"),
    combo.replace("size: true", "size: false"),
    combo.replace("spellcheck: false", "spellcheck: true"),
]:
    compile_form(placements(combo, changed), error="inconsistent shared dropdown")
compile_form('#form[#form.choice(options: ("x",), pdf-spellcheck: false)]',
             error="requires an editable dropdown")
compile_form('#form[#form.choice(options: ("x",), pdf-calculation-order: 2)]',
             error="pdf-calculation-order requires pdf-calculate")

# Isolate choice actions from the existing textbox profile tests.
for profile in ("a-1b", "a-2b", "a-3b"):
    compile_form(f"#form[{combo}]", "--pdf-standard", profile, error="additional actions")
archive = compile_form(embedded + f"#form[{combo}]", "--pdf-standard", "a-4")
assert list(archive["/CO"]) == list(archive["/Fields"])
assert set(archive["/Fields"][0].get_object()["/AA"]) == {"/K", "/F", "/C", "/V"}

# Auto sizing applies to the shared editing style. Each initial widget
# retains its own drawing, even when drawn at a different point size.
auto = dropdown[:-1] + ', value: "EUR", pdf-auto-size: true)'
sizes = compile_form(placements(f"#text(size: 9pt)[{auto}]", f"#text(size: 15pt)[{auto}]"))
field = sizes["/Fields"][0].get_object()
assert float(field["/DA"].split()[1]) == 0
assert all("EUR" in initial_text(k.get_object()) for k in field["/Kids"])
assert len({k.get_object()["/AP"]["/N"].get_data() for k in field["/Kids"]}) == 2

# Partial export keeps fields referenced from calculations, even when
# their widgets are omitted. Their editing font must still be valid.
partial = embedded + '''#form[
  #align(right)[#form.choice(
    name: "rate", options: ("1", "2"), value: "3", pdf-editable: true,
    pdf-auto-size: true, pdf-calculate: "event.value = '3';",
  )]
  #text(size: 13pt)[#form.textbox(name: "factor", value: "2")]
  #pagebreak()
  #form.textbox(name: "total", value: "6",
    pdf-calculate: "event.value = this.getField('rate').value * this.getField('factor').value;")
]'''
for profile in ("1.7", "2.0", "a-4"):
    part = compile_form(partial, "--ignore-system-fonts", "--pages", "2",
                        "--pdf-standard", profile)
    rate, factor, total = part["/Fields"]
    assert list(part["/CO"]) == [rate, total]
    for ref, size in [(rate, "0"), (factor, "13")]:
        hidden = ref.get_object()
        assert "/Subtype" not in hidden and not hidden.get("/Kids")
        font, points = hidden["/DA"].split()[:2]
        assert font in part["/DR"]["/Font"] and points == size
    assert rate.get_object()["/Q"] == 2
    assert rate.get_object()["/V"] == "3"
print("AcroForm export checks passed")
