from fastmcp import FastMCP
from backend.utils.cache import cache_get_json, cache_set_json, make_key
from backend.utils.ipc_bns import lookup_ipc

mcp = FastMCP("Legal Reference MCP Server")

# Only exact lookups here. The old keyword-routed tools (get_legal_provision, search_up_laws)
# were removed 2026-12-03: unused, keyword classification, unverified claims about the
# repealed UP Rent Act 1972. Cited provisions go through backend/rag/provisions.py.


@mcp.tool()
async def get_ipc_section(section_number: str) -> dict:
    """
    Get details of an IPC section and its equivalent BNS section.

    Args:
        section_number: IPC section number e.g. "302", "420", "498A"
    """
    section_number = section_number.strip().upper()
    cache_key = make_key("ipc", section_number)
    cached = cache_get_json(cache_key)
    if cached:
        return cached

    found = lookup_ipc(section_number)
    if found and found["carried_into_bns"]:
        bns = found["bns"]
        result = {
            "status": "found",
            "ipc_section": f"Section {section_number} IPC",
            "bns_equivalent": "; ".join(f"Section {b['section']} BNS 2023" for b in bns),
            "description": "; ".join(f"BNS {b['section']}: {b['title']}" for b in bns if b["title"]),
            "punishment": " || ".join(f"BNS {b['section']}: {b['punishment_text']}" for b in bns if b["punishment_text"]),
            "note": "Mapping from data/reference/ipc_bns_mapping.json; BNS text from the corpus (Gazette of India, as enacted). "
                    "Offences committed before 1 July 2024 are still governed by the IPC.",
            "official_source": "https://www.indiacode.nic.in/handle/123456789/20062",
        }
    elif found:
        result = {
            "status": "not_found",
            "ipc_section": f"Section {section_number} IPC",
            "message": "This IPC section was not carried into the Bharatiya Nyaya Sanhita, 2023 (per the corresponding-section table).",
            "official_source": "https://www.indiacode.nic.in",
        }
    else:
        result = {
            "status": "not_found",
            "ipc_section": f"Section {section_number} IPC",
            "message": "IPC section not found in the IPC-BNS table. Please check India Code website.",
            "official_source": "https://www.indiacode.nic.in",
        }

    cache_set_json(cache_key, result, 604800)
    return result


if __name__ == "__main__":
    mcp.run(transport="stdio")
