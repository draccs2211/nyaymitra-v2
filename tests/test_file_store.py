"""
Case files, step 1: encrypted storage (backend/utils/file_store.py), cases.closed_at
(retention clock) and migration 0005. No paid APIs.
Run: pytest tests/test_file_store.py -v
"""
from datetime import datetime

import pytest
from alembic import command
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text

from backend import config
from backend.utils import file_store
from backend.utils.file_store import FileKeyError, FileStoreError

CASE = "0b6f2f9e-2d1c-4c39-9b8e-2f1a7c3d4e5f"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(config, "FILE_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(config, "IS_PRODUCTION", False)
    return tmp_path / "uploads"


class TestEncryption:
    def test_file_round_trip_and_no_plaintext_on_disk(self, store):
        data = "FIR No. 123/2026, थाना हज़रतगंज, complainant Ramesh".encode("utf-8")
        key = file_store.save_file(CASE, data)
        assert key.startswith(CASE + "/") and key.endswith(".bin")
        raw = (store / key).read_bytes()
        assert b"Ramesh" not in raw and data not in raw
        assert file_store.read_file(key) == data

    def test_text_round_trip(self, store):
        token = file_store.encrypt_text("किरायेदार ने 3 महीने का किराया नहीं दिया")
        assert "किराया" not in token
        assert file_store.decrypt_text(token) == "किरायेदार ने 3 महीने का किराया नहीं दिया"
        assert file_store.decrypt_text(file_store.encrypt_text("")) == ""

    def test_key_rotation(self, store, monkeypatch):
        old = config.FILE_ENCRYPTION_KEY
        token = file_store.encrypt_text("old secret")
        new = Fernet.generate_key().decode()
        monkeypatch.setattr(config, "FILE_ENCRYPTION_KEY", f"{new},{old}")
        assert file_store.decrypt_text(token) == "old secret"        # old key still decrypts
        fresh = file_store.encrypt_text("new secret")
        monkeypatch.setattr(config, "FILE_ENCRYPTION_KEY", new)
        assert file_store.decrypt_text(fresh) == "new secret"        # new data uses the new key
        with pytest.raises(FileStoreError):
            file_store.decrypt_text(token)                           # old key removed

    def test_tampered_file_is_rejected(self, store):
        key = file_store.save_file(CASE, b"agreement")
        path = store / key
        raw = bytearray(path.read_bytes())
        raw[-5] ^= 1
        path.write_bytes(bytes(raw))
        with pytest.raises(FileStoreError):
            file_store.read_file(key)


class TestKeys:
    def test_production_requires_key(self, store, monkeypatch):
        monkeypatch.setattr(config, "FILE_ENCRYPTION_KEY", "")
        monkeypatch.setattr(config, "IS_PRODUCTION", True)
        with pytest.raises(FileKeyError, match="FILE_ENCRYPTION_KEY must be set"):
            file_store.require_key()

    def test_invalid_key(self, store, monkeypatch):
        monkeypatch.setattr(config, "FILE_ENCRYPTION_KEY", "not-a-fernet-key")
        with pytest.raises(FileKeyError, match="invalid key"):
            file_store.require_key()

    def test_development_key_is_stable(self, store, monkeypatch):
        monkeypatch.setattr(config, "FILE_ENCRYPTION_KEY", "")
        token = file_store.encrypt_text("dev")
        assert file_store.decrypt_text(token) == "dev"               # derived the same way each time
        monkeypatch.setattr(config, "IS_PRODUCTION", True)
        with pytest.raises(FileKeyError):
            file_store.decrypt_text(token)                           # never in production


class TestPaths:
    @pytest.mark.parametrize("bad", ["../x/y.bin", f"{CASE}/../../etc.bin", "abc", f"{CASE}/a/b.bin",
                                     f"{CASE}/x.txt", "/abs/x.bin", "", f"..\\x/{CASE}.bin"])
    def test_rejects_keys_outside_upload_dir(self, store, bad):
        with pytest.raises(FileStoreError):
            file_store.read_file(bad)

    @pytest.mark.parametrize("bad", ["..", "a/b", "", "x" * 65])
    def test_rejects_bad_case_id(self, store, bad):
        with pytest.raises(FileStoreError):
            file_store.save_file(bad, b"x")

    def test_delete(self, store):
        a = file_store.save_file(CASE, b"a")
        b = file_store.save_file(CASE, b"b")
        assert file_store.delete_file(a) is True
        assert (store / CASE).is_dir()                               # b still there
        assert file_store.delete_file(b) is True
        assert not (store / CASE).exists()                           # empty case folder removed
        assert file_store.delete_file(b) is False
        with pytest.raises(FileStoreError, match="not found"):
            file_store.read_file(a)


class TestClosedAt:
    def test_closing_starts_and_reopening_stops_the_clock(self, client):
        h = client.headers_for("associate")
        case_id = client.post("/api/cases", json={"title": "Ramesh v Factory"}, headers=h).json()["id"]
        assert client.get(f"/api/cases/{case_id}", headers=h).json()["closed_at"] is None
        closed = client.patch(f"/api/cases/{case_id}", json={"status": "closed"}, headers=h).json()
        assert closed["closed_at"]
        again = client.patch(f"/api/cases/{case_id}", json={"status": "closed", "notes": "x"}, headers=h).json()
        assert again["closed_at"] == closed["closed_at"]              # unchanged status keeps the date
        assert client.patch(f"/api/cases/{case_id}", json={"status": "active"}, headers=h).json()["closed_at"] is None
        client.patch(f"/api/cases/{case_id}", json={"status": "closed"}, headers=h)
        assert client.patch(f"/api/cases/{case_id}", json={"status": "archived"}, headers=h).json()["closed_at"] is None


class TestMigration:
    def test_backfills_closed_at_for_already_closed_cases(self, tmp_path):
        from tests.test_migrations import _alembic
        url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
        cfg = _alembic(url)
        command.upgrade(cfg, "0004")
        engine = create_engine(url)
        when = datetime(2026, 10, 1, 12, 0, 0)
        with engine.begin() as conn:
            for cid, st in (("c1", "closed"), ("c2", "active")):
                conn.execute(text("INSERT INTO cases (id, user_id, title, status, created_at, updated_at) "
                                  "VALUES (:id, 'u', 't', :st, :w, :w)"), {"id": cid, "st": st, "w": when})
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            rows = dict(conn.execute(text("SELECT id, closed_at FROM cases")).all())
        assert rows["c2"] is None
        assert str(rows["c1"]).startswith("2026-10-01 12:00:00")
        command.downgrade(cfg, "0004")


from tests.test_approval_api import client  # noqa: E402,F401  (fixture)
