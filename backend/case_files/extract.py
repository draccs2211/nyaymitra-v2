"""
Text from uploaded case files, extracted on the server only (nothing leaves it):

- PDF: the text layer (poppler `pdftotext`); pages without usable text are rendered
  (`pdftoppm`, 300 dpi) and read with Tesseract OCR.
- JPG/PNG photos: re-encoded without metadata (EXIF GPS location, camera details) and
  upright (EXIF rotation applied) by sanitize_image(); the clean copy is what gets stored
  and read with Tesseract.

Files are passed to the tools through stdin/stdout, so the plain document is never
written to a temporary file. The type is decided by the file's bytes, not its name.
"""
import csv
import io
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Tuple

from backend import config

PDF, JPEG, PNG = "application/pdf", "image/jpeg", "image/png"
MIN_TEXT_CHARS = 25            # fewer non-space characters on a PDF page -> treat it as a scan
OCR_DPI = 300
TOOL_TIMEOUT = 120             # seconds per tool call (one page)
MAX_IMAGE_PIXELS = 40_000_000  # refuse decompression bombs (a 12 MP photo is ~12 M)


class ExtractionError(Exception):
    """Extraction failed. `code` is short and safe to store/show (never client text)."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@dataclass
class PageText:
    page_no: int
    text: str
    method: str                       # "text" (PDF text layer) or "ocr"
    confidence: Optional[float] = None  # mean OCR word confidence 0-100


def sniff_media_type(data: bytes) -> Optional[str]:
    if data.startswith(b"%PDF-"):
        return PDF
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    return None


# ─── tools ────────────────────────────────────────────────────────────────────

def _poppler(name: str) -> str:
    """poppler tool path: POPPLER_BIN, else next to pdftoppm on PATH (an older xpdf
    pdftotext earlier on PATH cannot read stdin), else PATH."""
    if config.POPPLER_BIN:
        return str(Path(config.POPPLER_BIN) / name)
    found = shutil.which("pdftoppm")
    if found:
        for cand in (Path(found).parent / name, Path(found).parent / f"{name}.exe"):
            if cand.is_file():
                return str(cand)
    return name


def _tessdata_dir() -> Optional[str]:
    if config.TESSDATA_DIR:
        return config.TESSDATA_DIR
    local = Path("data/tessdata")
    return str(local) if (local / "eng.traineddata").is_file() else None


def _run(cmd: List[str], data: bytes) -> bytes:
    try:
        proc = subprocess.run(cmd, input=data, capture_output=True, timeout=TOOL_TIMEOUT)
    except FileNotFoundError:
        raise ExtractionError("tool_missing", f"{Path(cmd[0]).name} is not installed")
    except subprocess.TimeoutExpired:
        raise ExtractionError("timeout", f"{Path(cmd[0]).name} took longer than {TOOL_TIMEOUT}s")
    if proc.returncode != 0:
        raise ExtractionError("unreadable", f"{Path(cmd[0]).name} exit {proc.returncode}")
    return proc.stdout


@lru_cache(maxsize=8)
def _available_langs(tesseract: str, tessdata: Optional[str]) -> Tuple[str, ...]:
    cmd = [tesseract, "--list-langs"] + (["--tessdata-dir", tessdata] if tessdata else [])
    out = _run(cmd, b"").decode("utf-8", "replace")
    return tuple(ln.strip() for ln in out.splitlines()[1:] if ln.strip())


def ocr_langs() -> str:
    """The configured OCR languages that are installed (e.g. "eng+hin")."""
    have = set(_available_langs(config.TESSERACT_CMD, _tessdata_dir()))
    langs = [lang for lang in config.OCR_LANGS.split("+") if lang in have]
    if not langs:
        raise ExtractionError("ocr_unavailable", f"none of {config.OCR_LANGS} installed for Tesseract")
    return "+".join(langs)


# ─── OCR ──────────────────────────────────────────────────────────────────────

def tsv_to_text(tsv: str) -> Tuple[str, Optional[float]]:
    """Tesseract TSV -> (text with lines and paragraphs kept, mean word confidence)."""
    paragraphs, confs = {}, []
    rows = csv.reader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    next(rows, None)                                   # header
    for row in rows:
        if len(row) < 12 or row[0] != "5":             # level 5 = word
            continue
        word = row[11].strip()
        if not word:
            continue
        para = (int(row[2]), int(row[3]))              # block, paragraph
        line = int(row[4])
        paragraphs.setdefault(para, {}).setdefault(line, []).append(word)
        conf = float(row[10])
        if conf >= 0:
            confs.append(conf)
    text = "\n\n".join("\n".join(" ".join(words) for words in lines.values())
                       for lines in paragraphs.values())
    return text, (round(sum(confs) / len(confs), 1) if confs else None)


def ocr_image(png: bytes) -> Tuple[str, Optional[float]]:
    tessdata = _tessdata_dir()
    cmd = [config.TESSERACT_CMD, "stdin", "stdout", "-l", ocr_langs(), "--psm", "3"]
    if tessdata:
        cmd += ["--tessdata-dir", tessdata]
    # TSV via settings, not the "tsv" config file: that file lives in <tessdata>/configs,
    # which a custom --tessdata-dir may not have (Tesseract then silently prints plain text)
    cmd += ["-c", "tessedit_create_txt=0", "-c", "tessedit_create_tsv=1"]
    return tsv_to_text(_run(cmd, png).decode("utf-8", "replace"))


# ─── PDF ──────────────────────────────────────────────────────────────────────

def pdf_page_count(data: bytes) -> int:
    try:
        info = _run([_poppler("pdfinfo"), "-"], data).decode("utf-8", "replace")
    except ExtractionError as e:
        if e.code == "unreadable":
            raise ExtractionError("unreadable", "not a readable PDF (damaged or password-protected)")
        raise
    m = re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE)
    if not m:
        raise ExtractionError("unreadable", "PDF page count not found")
    return int(m.group(1))


def pdf_text_pages(data: bytes, count: int) -> List[str]:
    out = _run([_poppler("pdftotext"), "-layout", "-enc", "UTF-8", "-f", "1", "-l", str(count), "-", "-"], data)
    pages = out.decode("utf-8", "replace").split("\f")
    return [(pages[i] if i < len(pages) else "").rstrip() for i in range(count)]


def render_pdf_page(data: bytes, page_no: int, dpi: int = OCR_DPI, gray: bool = True) -> bytes:
    """One page as PNG (grayscale 300 dpi for OCR; smaller and in colour for previews)."""
    return _run([_poppler("pdftoppm"), "-f", str(page_no), "-l", str(page_no), "-r", str(dpi)]
                + (["-gray"] if gray else []) + ["-png", "-singlefile", "-"], data)


def _usable(text: str) -> bool:
    return len(re.sub(r"\s", "", text)) >= MIN_TEXT_CHARS


def extract_pdf(data: bytes, max_pages: int) -> List[PageText]:
    count = pdf_page_count(data)
    if count < 1:
        raise ExtractionError("unreadable", "PDF has no pages")
    if count > max_pages:
        raise ExtractionError("too_many_pages", f"{count} pages (limit {max_pages})")
    pages = []
    for no, text in enumerate(pdf_text_pages(data, count), start=1):
        if _usable(text):
            pages.append(PageText(no, text, "text"))
        else:
            ocr_text, conf = ocr_image(render_pdf_page(data, no))
            pages.append(PageText(no, ocr_text, "ocr", conf))
    return pages


# ─── images ───────────────────────────────────────────────────────────────────

def _open_image(data: bytes):
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.width * probe.height > MAX_IMAGE_PIXELS:
                raise ExtractionError("too_large", f"image {probe.width}x{probe.height} is too large")
            probe.verify()
        img = Image.open(io.BytesIO(data))
        img.load()
        return img
    except ExtractionError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as e:
        raise ExtractionError("unreadable", f"image cannot be read ({type(e).__name__})")


def sanitize_image(data: bytes, media_type: str) -> bytes:
    """The photo upright and without metadata (EXIF incl. GPS, comments, ICC kept out):
    this copy is stored instead of the original."""
    from PIL import ImageOps
    img = ImageOps.exif_transpose(_open_image(data))
    if img.mode not in ("RGB", "L"):
        if "A" in img.getbands():
            from PIL import Image
            bg = Image.new("RGB", img.size, "white")
            bg.paste(img.convert("RGBA"), mask=img.convert("RGBA").getchannel("A"))
            img = bg
        else:
            img = img.convert("RGB")
    out = io.BytesIO()
    if media_type == JPEG:
        img.save(out, "JPEG", quality=90)          # no exif= argument: metadata is dropped
    else:
        img.save(out, "PNG")
    return out.getvalue()


def image_for_ocr(data: bytes) -> bytes:
    """Grayscale PNG, small photos enlarged (Tesseract reads ~300 dpi text best)."""
    from PIL import Image
    img = _open_image(data).convert("L")
    longest = max(img.size)
    if longest < 1800:
        scale = 1800 / longest
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def extract_image(data: bytes) -> List[PageText]:
    text, conf = ocr_image(image_for_ocr(data))
    return [PageText(1, text, "ocr", conf)]


def extract(data: bytes, media_type: str, max_pages: Optional[int] = None) -> List[PageText]:
    """Text of every page. Raises ExtractionError with a short code."""
    if media_type == PDF:
        return extract_pdf(data, max_pages or config.MAX_UPLOAD_PAGES)
    if media_type in (JPEG, PNG):
        return extract_image(data)
    raise ExtractionError("unsupported_type", media_type or "unknown")


def tools_status() -> dict:
    """For /ready and the upload screen: which extraction tools work here."""
    status = {}
    for name in ("pdfinfo", "pdftotext", "pdftoppm"):
        path = _poppler(name)
        status[name] = bool(shutil.which(path) or os.path.isfile(path))
    try:
        status["ocr_langs"] = ocr_langs()
    except ExtractionError as e:
        status["ocr_langs"] = ""
        status["ocr_error"] = e.code
    return status
