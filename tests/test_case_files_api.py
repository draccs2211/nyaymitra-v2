"""
Case files, step 3: upload / list / view / edit / download / delete API
(backend/api/case_files.py). SQLite in-memory DB, generated test documents, no paid APIs.
Extraction is mocked except in the tests marked as needing poppler/Tesseract.
Run: pytest tests/test_case_files_api.py -v
"""
import io
from urllib.parse import quote

import pytest
from cryptography.fernet import Fernet
from PIL import Image

from backend import config
from backend.case_files import extract, service
from backend.database.models import AuditLog, CaseFile, CaseFilePage
from tests.test_case_file_extract import needs_poppler, text_pdf


@pytest.fixture
def files(client, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(config, "FILE_ENCRYPTION_KEY", Fernet.generate_key().decode())
    client.upload_dir = tmp_path / "uploads"
    return client


@pytest.fixture
def fake_extract(monkeypatch):
    """Extraction without poppler/Tesseract: two pages, the second one OCR'd badly."""
    def fake(data, media_type, max_pages=None):
        if b"BROKEN" in data:
            raise extract.ExtractionError("unreadable")
        return [extract.PageText(1, "FIR No. 123/2026, P.S. Hazratganj", "text"),
                extract.PageText(2, "complainant Ramesh, 5 March 2026", "ocr", 55.0)]
    monkeypatch.setattr(extract, "extract", fake)


def new_case(client, who="associate", title="Ramesh v State"):
    return client.post("/api/cases", json={"title": title}, headers=client.headers_for(who)).json()["id"]


def upload(client, case_id, data, name="FIR.pdf", who="associate"):
    return client.post(f"/api/cases/{case_id}/files", content=data,
                       headers={**client.headers_for(who), "X-File-Name": quote(name),
                                "Content-Type": "application/octet-stream"})


PDF_BYTES = b"%PDF-1.4\n% fake pdf for mocked extraction\n"


class TestUpload:
    def test_upload_processes_and_lists(self, files, fake_extract):
        case_id = new_case(files)
        r = upload(files, case_id, PDF_BYTES, name="FIR Ramesh.pdf")
        assert r.status_code == 202, r.text
        body = r.json()
        assert body["name"] == "FIR Ramesh.pdf" and body["media_type"] == "application/pdf"
        h = files.headers_for("associate")
        [row] = files.get(f"/api/cases/{case_id}/files", headers=h).json()
        assert row["status"] == "ready" and row["page_count"] == 2 and row["ocr_pages"] == 1
        assert row["low_confidence_pages"] == [2]
        detail = files.get(f"/api/cases/{case_id}/files/{row['id']}", headers=h).json()
        assert [p["text"] for p in detail["pages"]] == ["FIR No. 123/2026, P.S. Hazratganj",
                                                       "complainant Ramesh, 5 March 2026"]
        assert detail["pages"][1]["method"] == "ocr" and detail["pages"][1]["low_confidence"] is True

    def test_nothing_readable_at_rest(self, files, fake_extract):
        case_id = new_case(files)
        upload(files, case_id, PDF_BYTES, name="FIR Ramesh.pdf")
        db = files.Session()
        f = db.query(CaseFile).one()
        assert "Ramesh" not in f.name_enc and f.storage_key.startswith(case_id + "/")
        assert all("Ramesh" not in p.text_enc and "Hazratganj" not in p.text_enc
                   for p in db.query(CaseFilePage).all())
        stored = (files.upload_dir / f.storage_key).read_bytes()
        assert b"fake pdf" not in stored
        actions = db.query(AuditLog).filter(AuditLog.action.like("case_file.%")).all()
        assert [a.action for a in actions] == ["case_file.upload"]
        assert "Ramesh" not in str(actions[0].details)
        db.close()

    def test_type_from_bytes(self, files, fake_extract):
        case_id = new_case(files)
        r = upload(files, case_id, b"PK\x03\x04 a word file", name="notice.pdf")
        assert r.status_code == 415
        assert upload(files, case_id, b"", name="x.pdf").status_code == 422

    def test_size_limit(self, files, fake_extract, monkeypatch):
        monkeypatch.setattr(config, "MAX_UPLOAD_MB", 0)
        assert upload(files, new_case(files), PDF_BYTES).status_code == 413
        assert not files.upload_dir.exists() or not any(files.upload_dir.rglob("*.bin"))

    def test_files_per_case_limit(self, files, fake_extract, monkeypatch):
        monkeypatch.setattr(config, "MAX_FILES_PER_CASE", 1)
        case_id = new_case(files)
        assert upload(files, case_id, PDF_BYTES).status_code == 202
        assert upload(files, case_id, PDF_BYTES).status_code == 409

    def test_closed_case_refuses_uploads(self, files, fake_extract):
        case_id = new_case(files)
        files.patch(f"/api/cases/{case_id}", json={"status": "closed"}, headers=files.headers_for("associate"))
        assert upload(files, case_id, PDF_BYTES).status_code == 409

    def test_photo_stored_without_metadata(self, files, fake_extract):
        img = Image.new("RGB", (300, 200), "white")
        exif = Image.Exif()
        exif[0x010F] = "PhoneMaker"
        gps = exif.get_ifd(0x8825)
        gps[1], gps[2] = "N", (26.0, 50.0, 30.0)
        raw = io.BytesIO()
        img.save(raw, "JPEG", exif=exif)
        case_id = new_case(files)
        fid = upload(files, case_id, raw.getvalue(), name="notice photo.jpg").json()["id"]
        r = files.get(f"/api/cases/{case_id}/files/{fid}/download", headers=files.headers_for("associate"))
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        assert b"PhoneMaker" not in r.content and b"Exif" not in r.content
        assert r.headers["cache-control"] == "no-store"


class TestAccess:
    def test_other_users_get_404(self, files, fake_extract):
        case_id = new_case(files)
        fid = upload(files, case_id, PDF_BYTES).json()["id"]
        for who in ("senior", "associate2", "other_senior"):
            h = files.headers_for(who)
            base = f"/api/cases/{case_id}/files"
            assert files.get(base, headers=h).status_code == 404
            assert files.get(f"{base}/{fid}", headers=h).status_code == 404
            assert files.get(f"{base}/{fid}/download", headers=h).status_code == 404
            assert files.get(f"{base}/{fid}/pages/1/image", headers=h).status_code == 404
            assert files.put(f"{base}/{fid}/pages/1", json={"text": "x"}, headers=h).status_code == 404
            assert files.delete(f"{base}/{fid}", headers=h).status_code == 404
            assert upload(files, case_id, PDF_BYTES, who=who).status_code == 404

    def test_file_of_another_case_is_404(self, files, fake_extract):
        a, b = new_case(files, title="A"), new_case(files, title="B")
        fid = upload(files, a, PDF_BYTES).json()["id"]
        assert files.get(f"/api/cases/{b}/files/{fid}", headers=files.headers_for("associate")).status_code == 404

    def test_requires_login(self, files):
        assert files.get("/api/cases/x/files").status_code == 401


class TestEditDeleteRetry:
    def test_edit_page(self, files, fake_extract):
        case_id = new_case(files)
        fid = upload(files, case_id, PDF_BYTES).json()["id"]
        h = files.headers_for("associate")
        r = files.put(f"/api/cases/{case_id}/files/{fid}/pages/2",
                      json={"text": "complainant Ramesh Kumar, 5 March 2026"}, headers=h)
        assert r.status_code == 200 and r.json()["edited"] is True and r.json()["low_confidence"] is False
        detail = files.get(f"/api/cases/{case_id}/files/{fid}", headers=h).json()
        assert detail["pages"][1]["text"] == "complainant Ramesh Kumar, 5 March 2026"
        assert detail["low_confidence_pages"] == []
        assert files.put(f"/api/cases/{case_id}/files/{fid}/pages/9", json={"text": "x"},
                         headers=h).status_code == 404

    def test_delete_removes_everything(self, files, fake_extract):
        case_id = new_case(files)
        fid = upload(files, case_id, PDF_BYTES).json()["id"]
        h = files.headers_for("associate")
        assert files.delete(f"/api/cases/{case_id}/files/{fid}", headers=h).status_code == 204
        assert files.get(f"/api/cases/{case_id}/files", headers=h).json() == []
        db = files.Session()
        assert db.query(CaseFile).count() == 0 and db.query(CaseFilePage).count() == 0
        db.close()
        assert not any(files.upload_dir.rglob("*.bin"))

    def test_failure_and_retry(self, files, fake_extract):
        case_id = new_case(files)
        h = files.headers_for("associate")
        fid = upload(files, case_id, PDF_BYTES + b"BROKEN").json()["id"]
        row = files.get(f"/api/cases/{case_id}/files/{fid}", headers=h).json()
        assert row["status"] == "failed" and row["error"] == "unreadable" and row["pages"] == []
        r = files.post(f"/api/cases/{case_id}/files/{fid}/retry", headers=h)
        assert r.status_code == 202
        ok = upload(files, case_id, PDF_BYTES).json()["id"]
        assert files.post(f"/api/cases/{case_id}/files/{ok}/retry", headers=h).status_code == 409

    def test_interrupted_files_marked_failed(self, files, fake_extract):
        case_id = new_case(files)
        fid = upload(files, case_id, PDF_BYTES).json()["id"]
        db = files.Session()
        db.get(CaseFile, fid).status = "processing"
        db.commit()
        assert service.mark_interrupted(db) == 1
        f = db.get(CaseFile, fid)
        assert (f.status, f.error) == ("failed", "interrupted")
        db.close()

    def test_hindi_file_name_download(self, files, fake_extract):
        case_id = new_case(files)
        fid = upload(files, case_id, PDF_BYTES, name="प्राथमिकी FIR.pdf").json()["id"]
        r = files.get(f"/api/cases/{case_id}/files/{fid}/download", headers=files.headers_for("associate"))
        cd = r.headers["content-disposition"]
        assert 'filename="FIR.pdf"' in cd and "filename*=UTF-8''" + quote("प्राथमिकी FIR.pdf", safe="") in cd


class TestNames:
    @pytest.mark.parametrize("raw,clean", [
        ("C:\\Users\\x\\FIR.pdf", "FIR.pdf"), ("../../etc/passwd", "passwd"), ("a\x00b\nc.pdf", "abc.pdf"),
        ("", "document"), ("नोटिस.jpg", "नोटिस.jpg"),
    ])
    def test_clean_name(self, raw, clean):
        assert service.clean_name(raw) == clean

    @pytest.mark.parametrize("name,ascii_", [("नोटिस.jpg", "document.jpg"), ("Rent deed (2).pdf", "Rent_deed_2.pdf"),
                                             ("noext", "noext")])
    def test_ascii_name(self, name, ascii_):
        assert service.ascii_name(name) == ascii_


class TestRetention:
    def _case_with_file(self, files, title, closed_days_ago=None, status="closed"):
        from datetime import datetime, timedelta
        from backend.database.models import Case
        case_id = new_case(files, title=title)
        fid = upload(files, case_id, PDF_BYTES).json()["id"]
        db = files.Session()
        c = db.get(Case, case_id)
        c.status = status
        c.closed_at = (datetime(2026, 12, 6) - timedelta(days=closed_days_ago)) if closed_days_ago is not None else None
        db.commit()
        db.close()
        return case_id, fid

    def test_files_deleted_after_case_closed_long_enough(self, files, fake_extract):
        from datetime import datetime
        from backend.database.models import CaseFileChunk
        from backend.maintenance import purge
        old, old_fid = self._case_with_file(files, "Closed long ago", closed_days_ago=91)
        recent, recent_fid = self._case_with_file(files, "Closed recently", closed_days_ago=10)
        reopened, reopened_fid = self._case_with_file(files, "Reopened", status="active")
        archived, archived_fid = self._case_with_file(files, "Archived", status="archived")
        now = datetime(2026, 12, 6)
        kwargs = dict(query_log_days=90, audit_days=365, case_files_days=90, now=now)
        dry = purge(files.Session, dry_run=True, **kwargs)
        assert dry["case_files"] == 1 and len(list(files.upload_dir.rglob("*.bin"))) == 4
        done = purge(files.Session, **kwargs)
        assert done["case_files"] == 1 and "case_files_not_removed_from_disk" not in done
        db = files.Session()
        remaining = {f.id for f in db.query(CaseFile).all()}
        assert remaining == {recent_fid, reopened_fid, archived_fid}
        assert db.query(CaseFilePage).filter(CaseFilePage.file_id == old_fid).count() == 0
        assert db.query(CaseFileChunk).filter(CaseFileChunk.file_id == old_fid).count() == 0
        db.close()
        assert len(list(files.upload_dir.rglob("*.bin"))) == 3
        assert not (files.upload_dir / old).exists()
        assert purge(files.Session, **kwargs)["case_files"] == 0          # idempotent


@needs_poppler
class TestRealPdf:
    def test_text_pdf_end_to_end(self, files):
        case_id = new_case(files)
        pdf = text_pdf(["Legal notice dated 1 March 2026 to the tenant", "Rent due for three months"])
        fid = upload(files, case_id, pdf, name="notice.pdf").json()["id"]
        h = files.headers_for("associate")
        detail = files.get(f"/api/cases/{case_id}/files/{fid}", headers=h).json()
        assert detail["status"] == "ready" and detail["page_count"] == 2
        assert "Legal notice dated 1 March 2026" in detail["pages"][0]["text"]
        img = files.get(f"/api/cases/{case_id}/files/{fid}/pages/2/image", headers=h)
        assert img.status_code == 200 and img.content.startswith(b"\x89PNG")
        assert files.get(f"/api/cases/{case_id}/files/{fid}/pages/3/image", headers=h).status_code == 404


from tests.test_approval_api import client  # noqa: E402,F401  (fixture)
