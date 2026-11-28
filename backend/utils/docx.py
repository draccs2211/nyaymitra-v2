"""
Minimal Word (.docx) writer using only the standard library.

A .docx is a zip of a few XML parts. Drafts are plain text, so each line
becomes a paragraph. Devanagari is a complex script in Word: it uses the
w:cs font (Nirmala UI ships with Windows 10+, Mangal with older Windows),
so both the Latin and complex-script fonts and sizes are set. Unfilled
blanks such as "[Client Name]" are highlighted yellow so the lawyer can't
miss them. A4 page, 1-inch margins.
"""
import io
import re
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape

PLACEHOLDER = re.compile(r"\[[^\[\]\n]{1,80}\]")   # same pattern as frontend/src/lib/draft.ts
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
# XML 1.0 forbids most control characters; drop them instead of producing a corrupt file
_INVALID_XML = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F￾￿]")

LATIN_FONT = "Times New Roman"
HINDI_FONT = "Nirmala UI"

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

_DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _styles(lang: str) -> str:
    bidi_lang = "hi-IN" if lang == "hi" else "en-IN"
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {_W}>
<w:docDefaults>
<w:rPrDefault><w:rPr>
<w:rFonts w:ascii="{LATIN_FONT}" w:hAnsi="{LATIN_FONT}" w:eastAsia="{LATIN_FONT}" w:cs="{HINDI_FONT}"/>
<w:sz w:val="24"/><w:szCs w:val="24"/>
<w:lang w:val="en-IN" w:bidi="{bidi_lang}"/>
</w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault>
</w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
</w:styles>"""


def _clean(text: str) -> str:
    return _INVALID_XML.sub("", text)


def _run(text: str, *, bold: bool = False, highlight: bool = False, color: str = "") -> str:
    props = ""
    if bold:
        props += "<w:b/><w:bCs/>"
    if color:
        props += f'<w:color w:val="{color}"/>'
    if highlight:
        props += '<w:highlight w:val="yellow"/>'
    if DEVANAGARI.search(text):
        props += "<w:cs/>"          # render with the complex-script (Devanagari) font
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{escape(_clean(text))}</w:t></w:r>'


def _paragraph(line: str, *, bold: bool = False, center: bool = False) -> str:
    ppr = '<w:pPr><w:jc w:val="center"/></w:pPr>' if center else ""
    runs, last = [], 0
    for m in PLACEHOLDER.finditer(line):
        if m.start() > last:
            runs.append(_run(line[last:m.start()], bold=bold))
        runs.append(_run(m.group(0), bold=bold, highlight=True))
        last = m.end()
    if last < len(line):
        runs.append(_run(line[last:], bold=bold))
    return f"<w:p>{ppr}{''.join(runs)}</w:p>"


def _document(text: str, *, banner: str = "") -> str:
    paras = []
    if banner:
        ppr = '<w:pPr><w:spacing w:after="240"/><w:jc w:val="center"/></w:pPr>'   # schema order: spacing before jc
        paras.append(f"<w:p>{ppr}{_run(banner, bold=True, color='8E2A2D')}</w:p>")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    for i, line in enumerate(lines):
        # the drafts' first non-empty line is the document title (e.g. "LEGAL NOTICE")
        paras.append(_paragraph(line, bold=i == first, center=i == first))
    sect = ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
            'w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f"<w:document {_W}><w:body>{''.join(paras)}{sect}</w:body></w:document>")


def _core(title: str) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<dc:title>{escape(_clean(title))}</dc:title><dc:creator>NyayMitra</dc:creator>
<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>
</cp:coreProperties>"""


def build_docx(text: str, *, title: str = "", lang: str = "en", banner: str = "") -> bytes:
    """The .docx bytes for a plain-text document. `banner` is a bold red first line (e.g. a draft warning)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        z.writestr("word/document.xml", _document(text or "", banner=banner))
        z.writestr("word/styles.xml", _styles(lang))
        z.writestr("docProps/core.xml", _core(title))
    return buf.getvalue()
