"""Run python tools/acroform/check-example.py target/debug/typst with pypdf."""

import argparse
import subprocess
import tempfile
from pathlib import Path

from pypdf import PdfReader


LABELS = {
    "de": ("Menge", "Betrag", "Währung", "Gesamtsumme"),
    "en": ("Quantity", "Amount", "Currency", "Grand total"),
    "es": ("Cantidad", "Importe", "Moneda", "Total general"),
    "fr": ("Quantité", "Montant", "Devise", "Total général"),
    "pt": ("Quantidade", "Valor", "Moeda", "Total geral"),
}


def check(path, lang, ua2):
    pdf = PdfReader(path)
    root = pdf.trailer["/Root"]
    assert root["/Lang"] == lang
    if ua2:
        assert pdf.pdf_header == "%PDF-2.0"
        assert root["/MarkInfo"]["/Marked"]
        assert all(page["/Tabs"] == "/S" for page in pdf.pages)

        # ISO 32005 treats Div as transparent for Document containment.
        def check_document_children(obj):
            for ref in obj["/K"]:
                child = ref.get_object()
                assert child["/S"] != "/Span"
                if child["/S"] == "/Div":
                    check_document_children(child)

        doc = root["/StructTreeRoot"]["/K"]
        if isinstance(doc, list):
            assert len(doc) == 1
            doc = doc[0].get_object()
        assert doc["/S"] == "/Document"
        check_document_children(doc)
    assert [len(page["/Annots"]) for page in pdf.pages] == [18, 20]
    form = root["/AcroForm"]
    fields = {ref.get_object()["/T"]: ref.get_object() for ref in form["/Fields"]}
    assert len(fields) == len(form["/Fields"]) == 26
    rows = range(1, 13)
    order = [f"line{i}" for i in rows] + ["sum"]
    assert list(form["/CO"]) == [fields[name].indirect_reference for name in order]
    qty, amount, unit, total = LABELS[lang]
    for i in rows:
        field = fields[f"q{i}"]
        assert field["/TU"] == qty and field["/V"] == "1"
        assert not field["/Ff"] & 1 and set(field["/AA"]) == {"/K", "/V"}
        line = fields[f"line{i}"]
        assert line["/TU"] == amount and line["/V"] == str(i * 10)
    for name in order:
        field = fields[name]
        assert field["/Ff"] & 1
        assert field["/AA"]["/C"]["/S"] == "/JavaScript"
    assert fields["sum"]["/TU"] == total and fields["sum"]["/V"] == "780"

    currency = fields["currency"]
    assert currency["/TU"] == unit and currency["/V"] == "EUR"
    assert currency["/FT"] == "/Ch" and currency["/Opt"] == ["EUR", "MZN", "USD"]
    assert currency["/Ff"] & (1 << 17) and currency["/Ff"] & (1 << 18)
    assert not currency["/Ff"] & 1 and len(currency["/Kids"]) == 13
    for i, ref in enumerate(currency["/Kids"]):
        widget = ref.get_object()
        assert widget.raw_get("/Parent") == currency.indirect_reference
        assert widget.raw_get("/P") == pdf.pages[int(i >= 6)].indirect_reference
        assert "/T" not in widget and "/V" not in widget

    # Compare each stored value with the text painted by every normal appearance.
    remaining = {ref for page in pdf.pages for ref in page["/Annots"]}
    for field in fields.values():
        da = field["/DA"].split()
        assert da[0] in form["/DR"]["/Font"] and da[1:3] == ["0", "Tf"]
        assert field["/V"] == field["/DV"]
        for ref in field.get("/Kids", [field.indirect_reference]):
            remaining.remove(ref)
            widget = ref.get_object()
            assert widget["/F"] & 4
            if ua2:
                assert widget["/Contents"] == field["/TU"]
                assert "/StructParent" in widget
            text = pdf.pages[0].extract_xform_text(widget["/AP"]["/N"])
            assert text.split()[0] == field["/V"], (field["/T"], text)
    assert not remaining
    print(lang, pdf.pdf_header, "26 fields, 13 calculations and 38 appearances OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("typst")
    parser.add_argument("--out", type=Path, help="keep the five example PDFs here")
    parser.add_argument("--pdf-standard", default="1.7")
    args = parser.parse_args()
    source = Path(__file__).with_name("example.typ")
    with tempfile.TemporaryDirectory() as directory:
        out = args.out or Path(directory)
        out.mkdir(exist_ok=True, parents=True)
        for lang in LABELS:
            path = out / f"example-{lang}.pdf"
            subprocess.run([
                args.typst, "compile", "--ignore-system-fonts", "--input", f"lang={lang}",
                "--pdf-standard", args.pdf_standard, source, path,
            ], check=True)
            check(path, lang, "ua-2" in args.pdf_standard.split(","))


if __name__ == "__main__":
    main()
