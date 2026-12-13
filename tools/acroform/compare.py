"""Compare the model/form.typ PDF outputs of two test runs with pypdf.

Run the form suite in both checkouts, then pass the two tests/store directories.
The first checkout is the reference. The second must include widget page links.
Use --render with pypdfium2 to compare the visible pages and widgets at 144 dpi.
For the upgrade from Krilla 18d0131, --upgrade checks the explicit zero
border, omitted redundant list indices and complete button states.
Use only locally generated test outputs.
"""

import argparse
import tarfile
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
from pypdf.generic import NullObject, StreamObject


def outputs(store):
    pdfs = {p.name: p.read_bytes() for p in (store / "pdf").glob("form-*.pdf")}
    with tarfile.open(store / "bundle/form-bundle.tar") as archive:
        pdfs["form-bundle/index.pdf"] = archive.extractfile("index.pdf").read()
    return pdfs


def appearance(obj):
    """Include every appearance state, ignoring compression and object numbers."""
    if isinstance(obj, StreamObject):
        return obj.get("/BBox"), obj.get("/Matrix"), obj.get_data()
    return {key: appearance(obj[key]) for key in obj}


def selection(field, upgrade=False):
    """An unambiguous single-choice /V can stand on its own without /I."""
    indices = field.get("/I")
    if upgrade and field.get("/FT") == "/Ch" and indices == [] and isinstance(field.get("/V"), NullObject):
        return None
    combo = field.get("/Ff", 0) & (1 << 17)
    if field.get("/FT") == "/Ch" and (combo or upgrade) and indices:
        exports = [item[0] if isinstance(item, list) else item for item in field["/Opt"]]
        value = field.get("/V")
        if exports.count(value) == 1 and indices == [exports.index(value)]:
            return None
    return indices


def inspect(data, require_page, upgrade=False):
    pdf = PdfReader(BytesIO(data), strict=True)
    paths = {}
    fields = {}
    owners = {}
    widgets = []

    def visit(ref, prefix=()):
        field = ref.get_object()
        path = prefix + (field["/T"],)
        assert path not in fields, f"duplicate field {path}"
        paths[ref] = path
        keys = ("/FT", "/Ff", "/TU", "/TM", "/V", "/DV", "/Opt", "/DA",
                "/Q", "/MaxLen", "/TI", "/Lock")
        fields[path] = {key: field[key] for key in keys if key in field}
        fields[path]["/I"] = selection(field, upgrade and not require_page)
        # A merged widget shares /AA with its terminal field. Widget actions
        # are checked in page order below, field actions belong to the field.
        actions = field.get("/AA", {})
        fields[path]["/AA"] = {
            key: actions[key] for key in ("/K", "/F", "/V", "/C") if key in actions
        }
        if field.get("/Subtype") == "/Widget":
            owners[ref] = path
        for child in field.get("/Kids", []):
            obj = child.get_object()
            assert obj.raw_get("/Parent") == ref, f"wrong parent at {path}"
            if "/T" in obj:
                visit(child, path)
            else:
                assert obj["/Subtype"] == "/Widget" and child not in owners
                owners[child] = path

    form = pdf.trailer["/Root"]["/AcroForm"]
    for ref in form["/Fields"]:
        visit(ref)
    for index, page in enumerate(pdf.pages):
        for ref in page.get("/Annots", []):
            obj = ref.get_object()
            if obj.get("/Subtype") != "/Widget":
                continue
            path = owners.pop(ref)
            if require_page or "/P" in obj:
                assert obj.raw_get("/P") == page.indirect_reference, f"wrong page at {path}"
            keys = ("/Rect", "/F", "/AS", "/H", "/StructParent", "/A")
            if not upgrade:
                keys += ("/BS",)
            props = {key: obj[key] for key in keys if key in obj}
            actions = obj.get("/AA", {})
            props["/AA"] = {
                k: actions[k] for k in actions if k not in ("/K", "/F", "/V", "/C")
            }
            art = appearance(obj["/AP"])
            if upgrade:
                if require_page:
                    assert obj["/BS"] == {"/Type": "/Border", "/W": 0}
                else:
                    assert "/BS" not in obj
                    # Only allow new states whose drawing exactly matches /N.
                    for key in ("/R", "/D"):
                        if key in art and isinstance(art[key], dict):
                            for state, drawing in art["/N"].items():
                                art[key].setdefault(state, drawing)
            widgets.append((index, path, props, art))
    assert not owners, "widget missing from page annotations"
    order = [paths[ref] for ref in form.get("/CO", [])]
    return fields, widgets, order


def render(data):
    """Render one page at a time with the interactive form layer enabled."""
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(data)
    try:
        document.init_forms()
        for page in document:
            try:
                bitmap = page.render(scale=2, may_draw_forms=True, draw_annots=True)
                try:
                    yield bitmap.width, bitmap.height, bytes(bitmap.buffer)
                finally:
                    bitmap.close()
            finally:
                page.close()
    finally:
        document.close()


def compare(before, after, check_pixels=False, upgrade=False):
    old, new = outputs(before), outputs(after)
    assert old.keys() == new.keys() and len(old) > 1, "different or missing PDF fixtures"
    total = 0
    for name in sorted(old):
        try:
            fields, widgets, order = inspect(old[name], False, upgrade)
            current, actual, new_order = inspect(new[name], True, upgrade)
            assert order == new_order, "different calculation order"
            assert list(fields) == list(current), "different field names or order"
            for path, expected in fields.items():
                assert current[path] == expected, f"field changed at {path}"
            assert len(actual) == len(widgets), "different widget counts"
            for prior, now in zip(widgets, actual):
                assert prior == now, f"widget or appearance changed at {prior[1]}"
            if check_pixels:
                pages = zip(render(old[name]), render(new[name]), strict=True)
                for number, (a, b) in enumerate(pages, start=1):
                    assert a == b, f"rendered page {number} changed"
            total += len(actual)
        except Exception as error:
            raise AssertionError(f"{name}: {error}") from error
    print(f"Compared {len(old)} PDFs and {total} widgets")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--render", action="store_true", help="compare PDFium pixels")
    parser.add_argument("--upgrade", action="store_true", help="check the 18d0131 upgrade")
    args = parser.parse_args()
    compare(args.before, args.after, args.render, args.upgrade)
