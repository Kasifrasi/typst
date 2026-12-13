"""Check editable collection and variable fonts in PDF 2.0 and PDF/A-4."""

import argparse
import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont
from pypdf import PdfReader


def check(path, family, weight, glyph_count):
    pdf = PdfReader(path, strict=True)
    form = pdf.trailer["/Root"]["/AcroForm"]
    assert len(form["/CO"]) == 2 and len(form["/Fields"]) == 4
    resources = form["/DR"]["/Font"]
    # Inspect the editing resource selected by each field's default appearance.
    names = {field.get_object()["/DA"].split()[0] for field in form["/Fields"]}
    assert len(names) == 1
    font = resources[names.pop()]
    assert family.replace(" ", "") in font["/BaseFont"].replace(" ", "")
    descriptor = font["/DescendantFonts"][0].get_object()["/FontDescriptor"]
    with TTFont(io.BytesIO(descriptor["/FontFile2"].get_data()), checkChecksums=2) as tt:
        tt.ensureDecompiled()
        assert "glyf" in tt and "fvar" not in tt and "CFF2" not in tt
        assert all(ord(c) in tt.getBestCmap() for c in "März 99,50 €")
        assert tt["maxp"].numGlyphs == glyph_count
        assert tt["OS/2"].usWeightClass == weight
    print(path.name, font["/BaseFont"], weight, glyph_count)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("typst")
    parser.add_argument("krilla", type=Path, help="Checkout containing assets/fonts")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    fonts = args.krilla / "assets/fonts"
    example = Path(__file__).with_name("actions.typ").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        out = args.out or root
        out.mkdir(exist_ok=True, parents=True)
        for kind, filename, family in [
            ("collection", "NotoSans-Regular.ttf", "Noto Sans"),
            ("truetype", "NotoSans_variable.ttf", "Noto Sans"),
            ("cff2", "Cantarell-VF.otf", "Cantarell"),
        ]:
            folder = root / kind
            folder.mkdir()
            with TTFont(fonts / filename) as face:
                glyph_count = face["maxp"].numGlyphs
                if kind == "collection":
                    # The target face has nonzero index and shared table offsets.
                    with TTFont(fonts / "DejaVuSansMono.ttf") as first:
                        collection = TTCollection()
                        collection.fonts = [first, face]
                        collection.save(folder / "sample.ttc")
                else:
                    shutil.copyfile(fonts / filename, folder / filename)

            for profile in ("2.0", "a-4"):
                for weight in ([400] if kind == "collection" else [400, 800]):
                    path = out / f"{kind}-{weight}-{profile}.pdf"
                    source = f'#set text(font: "{family}", weight: {weight})\n' + example
                    result = subprocess.run([
                        args.typst, "compile", "--ignore-system-fonts",
                        "--font-path", folder, "--pdf-standard", profile, "-", path,
                    ], input=source, text=True, capture_output=True, check=True)
                    assert "unknown font" not in result.stderr, result.stderr
                    check(path, family, weight, glyph_count)


if __name__ == "__main__":
    main()
