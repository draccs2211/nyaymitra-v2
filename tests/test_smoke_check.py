"""
Deployment smoke check (scripts/smoke_check.py) against fake responses. No network.
Run: pytest tests/test_smoke_check.py -v
"""
from scripts.smoke_check import Response, run_checks

APP = '<!doctype html><html><body><div id="root"></div></body></html>'
HEADERS = {
    "content-type": "text/html; charset=utf-8",
    "strict-transport-security": "max-age=31536000",
    "content-security-policy": "default-src 'self'; script-src 'self'; frame-ancestors 'none'",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
}


def good_site(url: str) -> Response:
    path = url.split("://", 1)[1].split("/", 1)[1] if "/" in url.split("://", 1)[1] else ""
    if url.startswith("http://"):
        return Response(308, {"location": "https://app.example.in/"})
    if path == "health":
        return Response(200, {"content-type": "application/json"}, '{"status":"ok","version":"2.0.0"}')
    if path.startswith("api/"):
        return Response(401, {"content-type": "application/json"}, '{"detail":"Not authenticated"}')
    return Response(200, dict(HEADERS), APP)        # every other path: the single-page app


def _failed(results):
    return {r["name"] for r in results if not r["ok"]}


def test_good_deployment_passes():
    results = run_checks("https://app.example.in", good_site)
    assert _failed(results) == set()
    assert len(results) == 13


def test_exposed_internals_and_missing_headers_fail():
    def bad_site(url):
        if url.startswith("http://"):
            return Response(200, {"content-type": "text/html"}, APP)          # no redirect
        if url.endswith("/ready"):
            return Response(200, {"content-type": "application/json"}, '{"status":"ready","checks":{}}')
        if url.endswith("/openapi.json"):
            return Response(200, {"content-type": "application/json"}, '{"openapi":"3.1.0"}')
        if url.endswith("/docs"):
            return Response(200, {"content-type": "text/html"}, "<div id='swagger-ui'></div>")
        r = good_site(url)
        if r.status == 200 and 'id="root"' in r.body:
            r.headers.pop("content-security-policy")
            r.headers["server"] = "uvicorn"
        return r

    assert _failed(run_checks("https://app.example.in", bad_site)) == {
        "http redirects to https", "/ready not public", "OpenAPI schema not public", "API docs not public",
        "header Content-Security-Policy", "no Server header"}


def test_api_without_auth_fails():
    def open_api(url):
        if url.endswith("/api/auth/me"):
            return Response(200, {"content-type": "application/json"}, "{}")
        return good_site(url)
    assert _failed(run_checks("https://app.example.in", open_api)) == {"API requires login"}


def test_unreachable_site_stops_early():
    def down(url):
        raise ConnectionRefusedError("refused")
    results = run_checks("https://app.example.in", down)
    assert [r["name"] for r in results] == ["http redirects to https", "app page"]
    assert not any(r["ok"] for r in results)


def test_plain_http_address_fails():
    assert "https" in _failed(run_checks("http://app.example.in", good_site))
