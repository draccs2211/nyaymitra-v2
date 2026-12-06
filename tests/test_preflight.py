"""
Pre-launch configuration check (python -m backend.maintenance preflight). No network, no paid APIs.
Run: pytest tests/test_preflight.py -v
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import config, preflight


def _by_name(checks):
    return {c["name"]: c for c in checks}


@pytest.fixture
def production(monkeypatch):
    """Settings of a correctly configured production server."""
    from cryptography.fernet import Fernet
    for name, value in {
        "IS_PRODUCTION": True, "APP_ENV": "production", "OPENAI_API_KEY": "sk-test",
        "FILE_ENCRYPTION_KEY": Fernet.generate_key().decode(), "ALLOW_OPEN_SIGNUP": False,
        "STORE_QUERY_TEXT": False, "TRACING": {"enabled": False, "hide_payloads": False},
        "CORS_ORIGINS": ["https://app.example.in"], "DAILY_TOKEN_BUDGET": 2_000_000,
        "CHECKPOINTER": "postgres", "COHERE_API_KEY": "c", "INDIAN_KANOON_API_KEY": "k",
    }.items():
        monkeypatch.setattr(config, name, value)


class TestSettings:
    def test_good_production_config_has_no_problems(self, production):
        checks = preflight.settings_checks()
        assert all(c["level"] == "ok" for c in checks), [c for c in checks if c["level"] != "ok"]

    def test_secret_values_never_printed(self, production, capsys):
        preflight.report(preflight.settings_checks())
        out = capsys.readouterr().out
        assert "sk-test" not in out and config.FILE_ENCRYPTION_KEY not in out

    @pytest.mark.parametrize("name,value,check", [
        ("OPENAI_API_KEY", "", "OPENAI_API_KEY"),
        ("ALLOW_OPEN_SIGNUP", True, "ALLOW_OPEN_SIGNUP"),
        ("FILE_ENCRYPTION_KEY", "", "FILE_ENCRYPTION_KEY"),
        ("FILE_ENCRYPTION_KEY", "not-a-fernet-key", "FILE_ENCRYPTION_KEY"),
    ])
    def test_blockers(self, production, monkeypatch, name, value, check):
        monkeypatch.setattr(config, name, value)
        assert _by_name(preflight.settings_checks())[check]["level"] == "error"

    @pytest.mark.parametrize("name,value,check", [
        ("STORE_QUERY_TEXT", True, "STORE_QUERY_TEXT"),
        ("TRACING", {"enabled": True, "hide_payloads": False}, "LangSmith tracing"),
        ("CORS_ORIGINS", ["http://app.example.in"], "CORS_ORIGINS"),
        ("DAILY_TOKEN_BUDGET", 0, "DAILY_TOKEN_BUDGET"),
        ("CHECKPOINTER", "memory", "CHECKPOINTER"),
        ("COHERE_API_KEY", "", "COHERE_API_KEY"),
    ])
    def test_warnings(self, production, monkeypatch, name, value, check):
        monkeypatch.setattr(config, name, value)
        assert _by_name(preflight.settings_checks())[check]["level"] == "warn"

    def test_hidden_traces_are_fine(self, production, monkeypatch):
        monkeypatch.setattr(config, "TRACING", {"enabled": True, "hide_payloads": True})
        assert _by_name(preflight.settings_checks())["LangSmith tracing"]["level"] == "ok"

    def test_development_is_flagged(self, production, monkeypatch):
        monkeypatch.setattr(config, "IS_PRODUCTION", False)
        monkeypatch.setattr(config, "APP_ENV", "development")
        monkeypatch.setattr(config, "ALLOW_OPEN_SIGNUP", True)
        checks = _by_name(preflight.settings_checks())
        assert checks["APP_ENV"]["level"] == "warn"
        assert checks["ALLOW_OPEN_SIGNUP"]["level"] == "ok"     # open signup is the dev default


class TestDatabase:
    def _factory(self, url="sqlite://"):
        engine = create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
        return sessionmaker(bind=engine)

    def test_unmigrated_database_is_an_error(self, production):
        checks = _by_name(preflight.database_checks(self._factory()))
        assert checks["database"]["level"] == "ok"
        assert checks["migrations"]["level"] == "error" and "alembic upgrade head" in checks["migrations"]["detail"]

    def test_unmigrated_development_database_is_a_warning(self, monkeypatch):
        monkeypatch.setattr(config, "IS_PRODUCTION", False)
        assert _by_name(preflight.database_checks(self._factory()))["migrations"]["level"] == "warn"

    def test_unreachable_database(self):
        def broken():
            class S:
                def execute(self, *_):
                    raise ConnectionError("down")

                def close(self):
                    pass
            return S()
        checks = preflight.database_checks(broken)
        assert checks == [{"name": "database", "level": "error", "detail": "cannot connect (ConnectionError)"}]


class TestServices:
    def test_upload_folder(self, tmp_path):
        assert preflight._upload_dir_check(str(tmp_path / "uploads"))["level"] == "ok"

    def test_upload_folder_not_writable(self, tmp_path):
        blocker = tmp_path / "file"
        blocker.write_text("x")
        assert preflight._upload_dir_check(str(blocker / "uploads"))["level"] == "error"

    def test_missing_ocr_tools(self, monkeypatch, tmp_path):
        import backend.case_files.extract as extract
        from backend.rag.hybrid_search import hybrid_rag
        monkeypatch.setattr(config, "CHECKPOINTER", "memory")
        monkeypatch.setattr(config, "UPLOAD_DIR", str(tmp_path))
        monkeypatch.setattr(extract, "tools_status",
                            lambda: {"pdfinfo": True, "pdftotext": False, "pdftoppm": True, "ocr_langs": "eng"})
        monkeypatch.setattr(type(hybrid_rag.collection), "count", lambda self: 42, raising=False)
        checks = _by_name(preflight.service_checks())
        assert checks["poppler"]["level"] == "error" and "pdftotext" in checks["poppler"]["detail"]
        assert checks["tesseract"]["level"] == "warn"            # eng only, hin wanted
        assert checks["legal corpus"] == {"name": "legal corpus", "level": "ok", "detail": "42 chunks"}


def test_report_exit_code(capsys):
    assert preflight.report([{"name": "a", "level": "ok", "detail": ""},
                             {"name": "b", "level": "warn", "detail": "x"}]) == 0
    assert preflight.report([{"name": "c", "level": "error", "detail": "y"}]) == 1
    assert "1 error(s)" in capsys.readouterr().out
