"""
Word (.docx) export of saved documents — standard-library writer + download endpoint.
Run: pytest tests/test_docx_export.py -v
"""
import io
import zipfile
from xml.dom import minidom

from backend.database.models import Case, Document, User
from backend.utils.docx import build_docx
from tests.test_approval_api import client  # noqa: F401  (fixture)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def parts(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n).decode("utf-8") for n in z.namelist()}


def document_xml(data: bytes) -> str:
    return parts(data)["word/document.xml"]


class TestBuildDocx:
    def test_package_is_complete_and_well_formed(self):
        p = parts(build_docx("LEGAL NOTICE\nTo ABC Ltd", title="Legal Notice"))
        assert set(p) == {"[Content_Types].xml", "_rels/.rels", "word/_rels/document.xml.rels",
                          "word/document.xml", "word/styles.xml", "docProps/core.xml"}
        for xml in p.values():
            minidom.parseString(xml.encode("utf-8"))        # raises if malformed

    def test_lines_become_paragraphs_title_bold_centered(self):
        xml = document_xml(build_docx("\nLEGAL NOTICE\n\nTo ABC Ltd"))
        dom = minidom.parseString(xml.encode())
        paras = dom.getElementsByTagName("w:p")
        assert len(paras) == 4
        title = paras[1]
        assert title.getElementsByTagName("w:jc") and title.getElementsByTagName("w:b")
        assert "To ABC Ltd" in paras[3].toxml() and not paras[3].getElementsByTagName("w:b")

    def test_unfilled_blanks_highlighted(self):
        xml = document_xml(build_docx("Pay [Amount] to [Client Name] now"))
        assert xml.count('<w:highlight w:val="yellow"/>') == 2
        assert ">[Amount]<" in xml and "> to <" in xml

    def test_escaping_and_control_chars(self):
        xml = document_xml(build_docx("Sharma & Sons <Ltd> \x01ok"))
        minidom.parseString(xml.encode())
        assert "Sharma &amp; Sons &lt;Ltd&gt; ok" in xml

    def test_hindi_uses_complex_script_font(self):
        data = build_docx("कानूनी नोटिस\nसेवा में [नाम]", lang="hi")
        xml = document_xml(data)
        assert "कानूनी नोटिस" in xml and "<w:cs/>" in xml
        styles = parts(data)["word/styles.xml"]
        assert 'w:cs="Nirmala UI"' in styles and 'w:bidi="hi-IN"' in styles

    def test_banner_first(self):
        xml = document_xml(build_docx("LEGAL NOTICE", banner="DRAFT — NOT APPROVED"))
        assert xml.index("DRAFT — NOT APPROVED") < xml.index("LEGAL NOTICE")


def add_doc(client, owner="associate", status="final", en="LEGAL NOTICE\nTo [Name]", hi="कानूनी नोटिस", title="Ramesh v ABC"):
    with client.Session() as db:
        case = Case(user_id=client.ids[owner], title=title)
        db.add(case)
        db.flush()
        doc = Document(case_id=case.id, user_id=client.ids[owner], doc_type="legal_notice",
                       content_english=en, content_hindi=hi, status=status)
        db.add(doc)
        db.commit()
        return doc.id


class TestDownloadEndpoint:
    def test_final_document_downloads(self, client):
        doc_id = add_doc(client)
        r = client.get(f"/api/documents/{doc_id}/download?lang=en", headers=client.headers_for("associate"))
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument")
        assert 'filename="legal_notice_Ramesh_v_ABC_' in r.headers["content-disposition"]
        assert r.headers["content-disposition"].endswith('_en.docx"')
        xml = document_xml(r.content)
        assert "LEGAL NOTICE" in xml and "DRAFT" not in xml

    def test_hindi_and_draft_banner(self, client):
        doc_id = add_doc(client, status="draft")
        r = client.get(f"/api/documents/{doc_id}/download?lang=hi", headers=client.headers_for("associate"))
        assert r.status_code == 200
        xml = document_xml(r.content)
        assert "मसौदा — स्वीकृत नहीं" in xml and "कानूनी नोटिस" in xml

    def test_other_user_and_missing_language(self, client):
        doc_id = add_doc(client, hi=None)
        assert client.get(f"/api/documents/{doc_id}/download",
                          headers=client.headers_for("senior")).status_code == 404
        assert client.get(f"/api/documents/{doc_id}/download?lang=hi",
                          headers=client.headers_for("associate")).status_code == 404
        assert client.get(f"/api/documents/{doc_id}/download?lang=fr",
                          headers=client.headers_for("associate")).status_code == 422

    def test_download_is_audited(self, client):
        from backend.database.models import AuditLog
        doc_id = add_doc(client)
        client.get(f"/api/documents/{doc_id}/download", headers=client.headers_for("associate"))
        with client.Session() as db:
            assert db.query(AuditLog).filter(AuditLog.action == "document.download").count() == 1

    def test_case_listing_route_still_works(self, client):
        doc_id = add_doc(client)
        with client.Session() as db:
            case_id = db.get(Document, doc_id).case_id
        r = client.get(f"/api/documents/{case_id}", headers=client.headers_for("associate"))
        assert r.status_code == 200 and [d["id"] for d in r.json()] == [doc_id]
