from fastmcp import FastMCP
from backend.config import INDIAN_KANOON_API_KEY, INDIAN_KANOON_BASE_URL, KANOON_CACHE_TTL
from backend.utils.cache import cache_get_json, cache_set_json, make_key
import html
import re
import httpx

mcp = FastMCP("IndianKanoon MCP Server")

_BREAK = re.compile(r"(?i)<\s*(?:br|/?p|/?div)\b[^>]*>")
_TAG = re.compile(r"<[^>]+>")


def _plain(text) -> str:
    """Search titles/headlines come as HTML fragments (<b> around matched words, entities):
    keep the text only, so nothing from the API is ever rendered as markup."""
    return " ".join(html.unescape(_TAG.sub("", _BREAK.sub(" ", str(text or "")))).split())


@mcp.tool()
async def search_case_laws(
    query: str,
    court: str = None,
    year_from: int = None,
    year_to: int = None,
    max_results: int = 5
) -> dict:
    """
    Search Indian case laws from Indian Kanoon.
    Returns discovery results only — verify from official sources before citing in court.

    Args:
        query: Legal query or keywords
        court: Optional Indian Kanoon doctypes filter, comma-separated
               (e.g. "supremecourt", "allahabad", "highcourts")
        year_from: Optional start year filter
        year_to: Optional end year filter
        max_results: Number of results to return (max 10)
    """
    cache_key = make_key("kanoon_search", query, court, year_from, year_to, max_results)

    cached = cache_get_json(cache_key)
    if cached:
        return cached

    if not INDIAN_KANOON_API_KEY:
        return {
            "status": "error",
            "code": "not_configured",
            "message": "Indian Kanoon API key not configured",
            "results": [],
            "disclaimer": "Configure INDIAN_KANOON_API_KEY in .env file"
        }

    try:
        params = {"formInput": query, "pagenum": 0}
        if court:
            params["formInput"] += f" doctypes:{court}"      # documented filter operator
        if year_from:
            params["formInput"] += f" fromdate:01-01-{year_from}"
        if year_to:
            params["formInput"] += f" todate:31-12-{year_to}"

        headers = {"Authorization": f"Token {INDIAN_KANOON_API_KEY}", "Accept": "application/json"}

        # API docs show POST with the query in the URL; billed per result page returned.
        # Below the MCP client's timeout (8 s) so a slow search ends here with a clear error.
        async with httpx.AsyncClient(timeout=7.0) as client:
            response = await client.post(
                f"{INDIAN_KANOON_BASE_URL}/search/",
                params=params,
                headers=headers
            )

            if response.status_code == 200:
                data = response.json()
                docs = data.get("docs", [])[:max_results]

                results = []
                for doc in docs:
                    results.append({
                        "title": _plain(doc.get("title")) or "Unknown",
                        "citation": doc.get("citation", ""),
                        "court": doc.get("docsource", ""),
                        "date": doc.get("publishdate", ""),
                        "snippet": _plain(doc.get("headline")),
                        "url": f"https://indiankanoon.org/doc/{doc.get('tid', '')}",
                        "tid": doc.get("tid", ""),
                        "author": doc.get("author", "")
                    })

                output = {
                    "status": "success",
                    "query": query,
                    "total_found": data.get("found", ""),      # e.g. "1 - 10 of 2345" (API docs)
                    "results": results,
                    "disclaimer": "⚠️ Indian Kanoon is for discovery only. Verify from official court websites before citing in court."
                }

                cache_set_json(cache_key, output, KANOON_CACHE_TTL)
                return output

            # 403 = token/signature verification failed (API docs)
            return {
                "status": "error",
                "code": "auth_failed" if response.status_code == 403 else "upstream_error",
                "message": f"API returned {response.status_code}",
                "results": []
            }

    except Exception as e:
        return {
            "status": "error",
            "code": "upstream_error",
            "message": str(e),
            "results": [],
            "disclaimer": "Failed to fetch from Indian Kanoon. Please try Indian Kanoon website directly."
        }


@mcp.tool()
async def get_case_details(tid: str) -> dict:
    """
    Get full details of a specific case from Indian Kanoon.

    Args:
        tid: The document ID from Indian Kanoon
    """
    cache_key = make_key("kanoon_case", tid)

    cached = cache_get_json(cache_key)
    if cached:
        return cached

    if not INDIAN_KANOON_API_KEY:
        return {"status": "error", "code": "not_configured", "message": "API key not configured"}

    try:
        headers = {"Authorization": f"Token {INDIAN_KANOON_API_KEY}", "Accept": "application/json"}
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{INDIAN_KANOON_BASE_URL}/doc/{tid}/",
                headers=headers
            )
            if response.status_code == 200:
                data = response.json()
                output = {
                    "status": "success",
                    "tid": tid,
                    "title": _plain(data.get("title")),
                    "court": data.get("docsource", ""),
                    "date": data.get("publishdate", ""),
                    "citation": data.get("citation", ""),
                    "doc": data.get("doc", "")[:3000],
                    "url": f"https://indiankanoon.org/doc/{tid}/",
                    "disclaimer": "⚠️ Verify from official source before citing in court."
                }
                cache_set_json(cache_key, output, KANOON_CACHE_TTL * 7)
                return output

            return {"status": "error", "message": f"Case not found: {tid}"}

    except Exception as e:
        return {"status": "error", "message": str(e)}


# No "is this case still good law" tool: Indian Kanoon search cannot tell whether a judgment was
# overruled, and a tool named check_case_validity (removed 2026-12-07, never called) suggested it could.


if __name__ == "__main__":
    mcp.run(transport="stdio")
