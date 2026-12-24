"""
Deployment files stay consistent with each other and with what the docs and privacy draft say:
docker-compose.yml, frontend/Caddyfile, the backup scripts and ignore files. No Docker needed.
Run: pytest tests/test_deploy_config.py -v
"""
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
CADDY = (ROOT / "frontend" / "Caddyfile").read_text(encoding="utf-8")


def _lines(path):
    return {ln.strip() for ln in (ROOT / path).read_text(encoding="utf-8").splitlines()}


def test_api_is_reachable_only_through_the_proxy():
    # FORWARDED_ALLOW_IPS="*" trusts X-Forwarded-For; safe only while the API port is not published
    api = SERVICES["api"]
    assert api["environment"]["FORWARDED_ALLOW_IPS"] == "*"
    assert "ports" not in api
    assert all("ports" not in s for name, s in SERVICES.items() if name != "web")
    assert set(SERVICES["web"]["ports"]) >= {"80:80", "443:443"}


def test_all_services_restart_and_rotate_logs():
    for name, s in SERVICES.items():
        assert s.get("restart") == "unless-stopped", name
        assert s["logging"]["options"]["max-size"], name


def test_api_image_contains_every_data_folder_the_backend_reads():
    # data/reference (the IPC -> BNS table) was once missing from the image: fine locally, broken on the server
    dockerfile = _lines("Dockerfile")
    for folder in ("legal_corpus", "reference", "referral", "templates"):
        assert (ROOT / "data" / folder).is_dir(), folder
        assert f"COPY data/{folder} ./data/{folder}" in dockerfile, folder


def test_scheduler_runs_the_daily_purge_without_migrating():
    s = SERVICES["scheduler"]
    assert s["environment"]["RUN_MIGRATIONS"] == "false"
    assert "backend.maintenance purge" in " ".join(s["command"]) and "sleep 86400" in " ".join(s["command"])
    assert any(v.startswith("uploads:") for v in s["volumes"])        # it deletes expired case files


def test_backup_retention_matches_privacy_policy():
    keep = re.search(r"\$\{BACKUP_KEEP_DAYS:-(\d+)\}", SERVICES["backup"]["environment"]["BACKUP_KEEP_DAYS"]).group(1)
    privacy = (ROOT / "frontend" / "src" / "lib" / "legal.ts").read_text(encoding="utf-8")
    assert f"kept for {keep} days" in privacy and f"at most {keep} days later" in privacy
    script = (ROOT / "docker" / "backup.sh").read_text(encoding="utf-8")
    assert f"KEEP=${{BACKUP_KEEP_DAYS:-{keep}}}" in script


def test_required_secrets_have_no_defaults():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "change-me" not in text
    assert "${POSTGRES_PASSWORD:?" in text and "${BACKUP_PASSPHRASE:?" in text


@pytest.mark.parametrize("needle", [
    "Strict-Transport-Security", "default-src 'self'", "frame-ancestors 'none'", "object-src 'none'",
    'X-Content-Type-Options "nosniff"', 'X-Frame-Options "DENY"', "-Server", "try_files {path} /index.html",
    # the "Speak" button needs the microphone on this site only; camera and others stay off
    "camera=()", "microphone=(self)", "geolocation=()",
])
def test_caddy_security_headers_and_spa(needle):
    assert needle in CADDY


def test_caddy_proxies_only_api_and_health():
    proxied = re.findall(r"handle (\S+) \{\s*reverse_proxy", CADDY)
    assert proxied == ["/api/*", "/health"]                       # /ready and /docs stay internal


def test_secrets_and_backups_stay_out_of_images_and_git():
    assert {".env", "backups/", "data/uploads/"} <= _lines(".dockerignore")
    assert {".env", "node_modules/"} <= _lines("frontend/.dockerignore")
    assert {".env", "backups/", "data/uploads/"} <= _lines(".gitignore")


def test_shell_scripts_use_lf_line_endings():
    for name in ("entrypoint.sh", "backup.sh", "restore.sh"):
        assert b"\r\n" not in (ROOT / "docker" / name).read_bytes(), name
