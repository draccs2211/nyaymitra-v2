"""
Encrypted storage for case files (documents/photos lawyers upload to a case).

- File bytes go to UPLOAD_DIR/<case_id>/<random id>.bin, encrypted with Fernet
  (AES-128-CBC + HMAC-SHA256, from `cryptography`).
- Page text and file names are stored in the database, encrypted with the same key
  (encrypt_text / decrypt_text).
- FILE_ENCRYPTION_KEY holds one or more Fernet keys, comma-separated, newest first:
  new data uses the first, every key can decrypt (key rotation).
- Production requires FILE_ENCRYPTION_KEY (require_key() at API start). Development and
  tests derive a fixed key from SECRET_KEY so uploads survive restarts without setup.
"""
import base64
import os
import re
import uuid
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from backend import config

GENERATE_HINT = ('python -c "from cryptography.fernet import Fernet; '
                 'print(Fernet.generate_key().decode())"')
_SAFE_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


class FileKeyError(RuntimeError):
    """FILE_ENCRYPTION_KEY is missing (production) or invalid."""


class FileStoreError(RuntimeError):
    """A stored file is missing, unreadable or was encrypted with an unknown key."""


def _dev_key() -> bytes:
    secret = config.require_secret_key()
    raw = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=b"nyaymitra case files (development key)").derive(secret.encode("utf-8"))
    return base64.urlsafe_b64encode(raw)


def _keys() -> list:
    keys = [k.strip() for k in (config.FILE_ENCRYPTION_KEY or "").split(",") if k.strip()]
    if not keys:
        if config.IS_PRODUCTION:
            raise FileKeyError(f"FILE_ENCRYPTION_KEY must be set in production. Generate one with: {GENERATE_HINT}")
        return [_dev_key()]
    out = []
    for k in keys:
        try:
            Fernet(k)
        except (ValueError, TypeError):
            raise FileKeyError(f"FILE_ENCRYPTION_KEY contains an invalid key. Generate one with: {GENERATE_HINT}")
        out.append(k.encode("ascii"))
    return out


def require_key() -> None:
    """Raise FileKeyError unless a usable key is configured (called at API start)."""
    _keys()


def _cipher() -> MultiFernet:
    return MultiFernet([Fernet(k) for k in _keys()])


def encrypt_bytes(data: bytes) -> bytes:
    return _cipher().encrypt(data)


def decrypt_bytes(token: bytes) -> bytes:
    try:
        return _cipher().decrypt(token)
    except InvalidToken:
        raise FileStoreError("cannot decrypt: data damaged or encrypted with a key no longer configured")


def encrypt_text(text: str) -> str:
    return encrypt_bytes((text or "").encode("utf-8")).decode("ascii")


def decrypt_text(token: str) -> str:
    return decrypt_bytes((token or "").encode("ascii")).decode("utf-8")


def _root() -> Path:
    return Path(config.UPLOAD_DIR).resolve()


def _path(storage_key: str) -> Path:
    """Absolute path of a storage key; refuses anything outside UPLOAD_DIR."""
    parts = (storage_key or "").split("/")
    if len(parts) != 2 or not _SAFE_ID.match(parts[0]) or not re.fullmatch(r"[A-Za-z0-9-]{1,64}\.bin", parts[1]):
        raise FileStoreError("invalid storage key")
    path = (_root() / parts[0] / parts[1]).resolve()
    if _root() not in path.parents:
        raise FileStoreError("invalid storage key")
    return path


def save_file(case_id: str, data: bytes) -> str:
    """Encrypt and write `data`; returns the storage key ("<case_id>/<id>.bin")."""
    if not _SAFE_ID.match(case_id or ""):
        raise FileStoreError("invalid case id")
    key = f"{case_id}/{uuid.uuid4()}.bin"
    path = _path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(encrypt_bytes(data))
    os.replace(tmp, path)                     # never leave a half-written file under the final name
    return key


def read_file(storage_key: str) -> bytes:
    path = _path(storage_key)
    if not path.is_file():
        raise FileStoreError("file not found")
    return decrypt_bytes(path.read_bytes())


def delete_file(storage_key: str) -> bool:
    """Delete the stored file (and its case folder once empty). False if it was already gone."""
    path = _path(storage_key)
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    try:
        path.parent.rmdir()
    except OSError:
        pass                                  # other files of the case remain
    return True
