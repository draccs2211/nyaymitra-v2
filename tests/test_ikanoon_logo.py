"""Indian Kanoon's API terms: their 'powered by IKanoon' logo on top of their results, never altered
or resized. The official files (api.indiankanoon.org/terms/) must stay as downloaded, and the UI
must show them at that size."""
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGOS = {"ikanoon6_powered_transparent.png": (150, 61), "ikanoon_mobile_powered_transparent.png": (28, 42)}


def _png_size(path: Path):
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", head[16:24])


def test_official_logo_files_unchanged_size():
    for name, size in LOGOS.items():
        assert _png_size(ROOT / "frontend/public/images/ikanoon" / name) == size


def test_ui_shows_logos_at_their_own_size():
    src = (ROOT / "frontend/src/components/AnswerView.tsx").read_text(encoding="utf-8")
    for name, (w, h) in LOGOS.items():
        assert f"/images/ikanoon/{name}" in src
        assert f"width={{{w}}}" in src and f"height={{{h}}}" in src
