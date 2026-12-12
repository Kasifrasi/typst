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
            return
        assert result.returncode == 0, result.stderr
        return PdfReader(pdf).trailer["/Root"]["/AcroForm"]


example = Path(__file__).with_name("actions.typ").read_text(encoding="utf-8")
form = compile_form(example)
fields = {ref.get_object()["/T"]: ref.get_object() for ref in form["/Fields"]}
assert list(fields) == ["qty", "total", "subtotal", "unit"]
assert [ref.get_object()["/T"] for ref in form["/CO"]] == ["subtotal", "total"]
assert fields["unit"]["/Ff"] & (1 << 18)
for field, keys in [("qty", {"/K", "/V"}), ("total", {"/C", "/F"}), ("subtotal", {"/C"})]:
    actions = fields[field]["/AA"]
    assert set(actions) == keys
    for key in keys:
        assert actions[key]["/S"] == "/JavaScript"
        assert actions[key]["/JS"] in example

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
compile_form(example, "--pdf-standard", "a-2b", error="additional actions")
compile_form('#form[#form.textbox(pdf-calculation-order: 1)]',
             error="pdf-calculation-order requires pdf-calculate")
compile_form('#form[#form.choice(options: ("x",), multiple: true, pdf-editable: true)]',
             error="pdf-editable requires a dropdown")

dropdown = '#form.choice(name: "currency", options: ("EUR", "USD"), pdf-shared: true)'
shared = compile_form(f"#form[{dropdown} #pagebreak() {dropdown}]")
assert len(shared["/Fields"]) == 1
parent = shared["/Fields"][0]
kids = parent.get_object()["/Kids"]
assert len(kids) == 2
assert all(kid.get_object().raw_get("/Parent") == parent for kid in kids)
assert kids[0].get_object().raw_get("/P") != kids[1].get_object().raw_get("/P")
different = dropdown.replace("USD", "GBP")
compile_form(f"#form[{dropdown} {different}]", error="inconsistent shared dropdown")
ordinary = dropdown.replace(", pdf-shared: true", "")
compile_form(f"#form[{ordinary} {ordinary}]", error="two distinct form fields")
print("AcroForm export checks passed")
