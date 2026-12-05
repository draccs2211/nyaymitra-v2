"""
Case files, step 2: text extraction on the server (backend/case_files/extract.py).
Test documents are generated here (no client data). Tests that need poppler/Tesseract
skip when the tools are not installed.
Run: pytest tests/test_case_file_extract.py -v
"""
import io
import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.case_files import extract
from backend.case_files.extract import JPEG, PDF, PNG, ExtractionError


def text_pdf(pages):
    """Minimal PDF with a real text layer, one line per page (Helvetica)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for line in pages:
        stream = f"BT /F1 14 Tf 72 720 Td ({line}) Tj ET".encode("latin-1")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream.decode('latin-1')}\nendstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for i, body in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1"))
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def _font(size):
    for name in ("arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    pytest.skip("no TrueType font to draw test text")


def text_image(lines, size=(1700, 900)):
    img = Image.new("L", size, "white")
    draw = ImageDraw.Draw(img)
    font = _font(48)
    for i, line in enumerate(lines):
        draw.text((80, 80 + i * 90), line, fill="black", font=font)
    return img


def png_bytes(img):
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def scanned_pdf(lines):
    """Image-only PDF (like a scanner's output): no text layer."""
    out = io.BytesIO()
    text_image(lines).convert("RGB").save(out, "PDF", resolution=200)
    return out.getvalue()


def _have_poppler():
    s = extract.tools_status()
    return s["pdfinfo"] and s["pdftotext"] and s["pdftoppm"]


def _have_ocr():
    return bool(extract.tools_status().get("ocr_langs"))


needs_poppler = pytest.mark.skipif(not shutil.which("pdftoppm") and not extract.config.POPPLER_BIN,
                                   reason="poppler not installed")
needs_ocr = pytest.mark.skipif(not shutil.which(extract.config.TESSERACT_CMD), reason="Tesseract not installed")


class TestSniff:
    @pytest.mark.parametrize("data,expected", [
        (b"%PDF-1.7\n...", PDF), (b"\xff\xd8\xff\xe0JFIF", JPEG), (b"\x89PNG\r\n\x1a\n....", PNG),
        (b"PK\x03\x04 docx", None), (b"<html>", None), (b"", None), (b"MZ\x90\x00", None),
    ])
    def test_by_bytes_not_name(self, data, expected):
        assert extract.sniff_media_type(data) == expected

    def test_unsupported_type(self):
        with pytest.raises(ExtractionError) as e:
            extract.extract(b"PK..", "application/zip")
        assert e.value.code == "unsupported_type"


class TestTsv:
    def test_lines_paragraphs_and_confidence(self):
        head = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        rows = [
            "5\t1\t1\t1\t1\t1\t0\t0\t1\t1\t90\tFIR",
            "5\t1\t1\t1\t1\t2\t0\t0\t1\t1\t80\tNo.",
            "5\t1\t1\t1\t2\t1\t0\t0\t1\t1\t70\t123/2026",
            "4\t1\t1\t1\t2\t0\t0\t0\t1\t1\t-1\t",
            "5\t1\t2\t1\t1\t1\t0\t0\t1\t1\t60\tथाना",
            "5\t1\t2\t1\t1\t2\t0\t0\t1\t1\t-1\t ",
        ]
        text, conf = extract.tsv_to_text(head + "\n".join(rows) + "\n")
        assert text == "FIR No.\n123/2026\n\nथाना"
        assert conf == 75.0

    def test_empty(self):
        assert extract.tsv_to_text("level\ttext\n") == ("", None)


class TestImages:
    def test_metadata_removed_and_rotation_applied(self):
        img = Image.new("RGB", (400, 200), "white")
        exif = Image.Exif()
        exif[0x010F] = "PhoneMaker"                 # camera make
        exif[0x0112] = 6                            # orientation: rotate 90° to display
        gps = exif.get_ifd(0x8825)
        gps[1], gps[2] = "N", (26.0, 50.0, 30.0)    # GPS latitude
        raw = io.BytesIO()
        img.save(raw, "JPEG", exif=exif)
        assert b"PhoneMaker" in raw.getvalue()
        clean = extract.sanitize_image(raw.getvalue(), JPEG)
        assert b"PhoneMaker" not in clean and b"Exif" not in clean
        out = Image.open(io.BytesIO(clean))
        assert dict(out.getexif()) == {}
        assert out.size == (200, 400)               # stored upright

    def test_png_with_alpha_flattened(self):
        img = Image.new("RGBA", (50, 50), (255, 0, 0, 0))
        clean = extract.sanitize_image(png_bytes(img), PNG)
        out = Image.open(io.BytesIO(clean))
        assert out.mode == "RGB" and out.getpixel((10, 10)) == (255, 255, 255)

    def test_not_an_image(self):
        with pytest.raises(ExtractionError) as e:
            extract.sanitize_image(b"\xff\xd8\xff garbage", JPEG)
        assert e.value.code == "unreadable"

    def test_decompression_bomb_refused(self, monkeypatch):
        monkeypatch.setattr(extract, "MAX_IMAGE_PIXELS", 100 * 100)
        with pytest.raises(ExtractionError) as e:
            extract.sanitize_image(png_bytes(Image.new("L", (200, 200))), PNG)
        assert e.value.code == "too_large"

    def test_small_photo_enlarged_for_ocr(self):
        out = Image.open(io.BytesIO(extract.image_for_ocr(png_bytes(Image.new("RGB", (600, 300))))))
        assert out.mode == "L" and max(out.size) == 1800


@needs_poppler
class TestPdf:
    def test_text_layer_used(self):
        pages = extract.extract(text_pdf(["Notice dated 1 March 2026 to the tenant",
                                          "Second page: rent due for three months"]), PDF)
        assert [(p.page_no, p.method) for p in pages] == [(1, "text"), (2, "text")]
        assert "Notice dated 1 March 2026" in pages[0].text
        assert "rent due for three months" in pages[1].text

    def test_page_limit(self):
        with pytest.raises(ExtractionError) as e:
            extract.extract(text_pdf(["a long enough line of text for page"] * 3), PDF, max_pages=2)
        assert e.value.code == "too_many_pages"

    def test_damaged_pdf(self):
        with pytest.raises(ExtractionError) as e:
            extract.extract(b"%PDF-1.4\nthis is not really a pdf", PDF)
        assert e.value.code == "unreadable"

    @needs_ocr
    def test_scanned_page_is_ocred(self):
        pages = extract.extract(scanned_pdf(["FIR No 123 of 2026", "Police Station Hazratganj"]), PDF)
        assert len(pages) == 1 and pages[0].method == "ocr"
        assert "123" in pages[0].text and "Hazratganj" in pages[0].text
        assert pages[0].confidence and pages[0].confidence > 50


@needs_ocr
class TestOcrImage:
    def test_photo_text(self):
        img = text_image(["Rent Agreement", "Monthly rent Rs 15000"])
        pages = extract.extract(png_bytes(img), PNG)
        assert len(pages) == 1 and pages[0].method == "ocr"
        assert "Agreement" in pages[0].text and "15000" in pages[0].text

    def test_langs_are_the_installed_subset(self, monkeypatch):
        monkeypatch.setattr(extract.config, "OCR_LANGS", "eng+zzz")
        assert extract.ocr_langs() == "eng"
        monkeypatch.setattr(extract.config, "OCR_LANGS", "zzz")
        with pytest.raises(ExtractionError) as e:
            extract.ocr_langs()
        assert e.value.code == "ocr_unavailable"

    def test_hindi_model_available_locally(self):
        if not Path("data/tessdata/hin.traineddata").is_file() and "hin" not in extract._available_langs(
                extract.config.TESSERACT_CMD, extract._tessdata_dir()):
            pytest.skip("Hindi model not installed")
        assert "hin" in extract.ocr_langs()


def test_missing_tool_is_reported(monkeypatch):
    monkeypatch.setattr(extract.config, "POPPLER_BIN", str(Path("no/such/dir")))
    with pytest.raises(ExtractionError) as e:
        extract.pdf_page_count(b"%PDF-1.4")
    assert e.value.code == "tool_missing"
