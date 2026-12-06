"""
Smoke check of a deployed NyayMitra, from any computer (Python standard library only):

    python -m scripts.smoke_check https://app.example.in
    python -m scripts.smoke_check https://localhost --insecure     # local test, Caddy's own CA

Checks HTTPS redirect and certificate, security headers, the app and its client-side routes,
/health, that the API answers and requires login, and that the internal endpoints (/ready,
API docs) are not public. Sends no login and no client data; costs nothing. Exit 1 on a failure.
"""
import argparse
import json
import ssl
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional
from urllib.parse import urlsplit, urlunsplit


@dataclass
class Response:
    status: int
    headers: Dict[str, str] = field(default_factory=dict)    # lower-case names
    body: str = ""


Fetch = Callable[[str], Response]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def make_fetch(insecure: bool = False, timeout: float = 15) -> Fetch:
    ctx = ssl.create_default_context()
    if insecure:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ctx))

    def fetch(url: str) -> Response:
        req = urllib.request.Request(url, headers={"User-Agent": "nyaymitra-smoke-check"})
        try:
            with opener.open(req, timeout=timeout) as r:
                return Response(r.status, {k.lower(): v for k, v in r.headers.items()},
                                r.read(200_000).decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            return Response(e.code, {k.lower(): v for k, v in e.headers.items()},
                            e.read(200_000).decode("utf-8", "replace"))
    return fetch


def _result(name: str, ok: bool, detail: str = "") -> dict:
    return {"name": name, "ok": ok, "detail": detail}


def _is_app_page(r: Response) -> bool:
    return r.status == 200 and "text/html" in r.headers.get("content-type", "") and 'id="root"' in r.body


def _json(r: Response) -> Optional[dict]:
    try:
        return json.loads(r.body)
    except ValueError:
        return None


def run_checks(base: str, fetch: Fetch) -> List[dict]:
    base = base.rstrip("/")
    parts = urlsplit(base)
    out = []

    # 1. Plain HTTP goes to HTTPS
    if parts.scheme == "https":
        http_url = urlunsplit(("http", parts.hostname or "", "/", "", ""))
        try:
            r = fetch(http_url)
            loc = r.headers.get("location", "")
            out.append(_result("http redirects to https", r.status in (301, 302, 307, 308) and loc.startswith("https://"),
                               f"{r.status} -> {loc or '(no Location)'}"))
        except Exception as e:
            out.append(_result("http redirects to https", False, f"{type(e).__name__}: {e}"))
    else:
        out.append(_result("https", False, "the address is not https://"))

    # 2. The app itself (also proves the certificate is valid unless --insecure)
    try:
        home = fetch(base + "/")
    except Exception as e:
        out.append(_result("app page", False, f"{type(e).__name__}: {e}"))
        return out
    out.append(_result("app page", _is_app_page(home), f"status {home.status}"))
    h = home.headers
    csp = h.get("content-security-policy", "")
    for name, ok in (
        ("Strict-Transport-Security", "max-age=" in h.get("strict-transport-security", "")),
        ("Content-Security-Policy", "default-src 'self'" in csp and "frame-ancestors 'none'" in csp),
        ("X-Content-Type-Options", h.get("x-content-type-options", "").lower() == "nosniff"),
        ("X-Frame-Options", h.get("x-frame-options", "").upper() == "DENY"),
    ):
        out.append(_result(f"header {name}", ok, "" if ok else "missing or different"))
    out.append(_result("no Server header", "server" not in h, h.get("server", "")))

    # 3. Client-side routes are served by the app (deep links work)
    r = fetch(base + "/cases")
    out.append(_result("app route /cases", _is_app_page(r), f"status {r.status}"))

    # 4. Liveness through the proxy
    r = fetch(base + "/health")
    out.append(_result("/health", r.status == 200 and (_json(r) or {}).get("status") == "ok", f"status {r.status}"))

    # 5. The API answers and requires login
    r = fetch(base + "/api/auth/me")
    out.append(_result("API requires login", r.status == 401, f"status {r.status}"))

    # 6. Internal endpoints are not public
    r = fetch(base + "/ready")
    out.append(_result("/ready not public", "checks" not in (_json(r) or {}), f"status {r.status}"))
    r = fetch(base + "/openapi.json")
    out.append(_result("OpenAPI schema not public", "openapi" not in (_json(r) or {}), f"status {r.status}"))
    r = fetch(base + "/docs")
    out.append(_result("API docs not public", "swagger-ui" not in r.body.lower(), f"status {r.status}"))
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("url", help="the app's public address, e.g. https://app.example.in")
    p.add_argument("--insecure", action="store_true", help="skip certificate checks (local tests only)")
    args = p.parse_args(argv)
    results = run_checks(args.url, make_fetch(args.insecure))
    for r in results:
        print(f"{'OK  ' if r['ok'] else 'FAIL'} {r['name']}" + (f" ({r['detail']})" if r["detail"] else ""))
    failed = sum(not r["ok"] for r in results)
    print(f"\n{len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
