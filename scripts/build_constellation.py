"""
Data for the home page's 3D "law constellation": every official-text section in
the corpus, grouped by Act. Each point on the page is one real section.

    python -m scripts.build_constellation          # writes frontend/public/data/constellation.json

Re-run after changing data/legal_corpus (tests/test_constellation_data.py fails
when the file is out of date).
"""
import json
from collections import OrderedDict
from pathlib import Path

from backend.data_loader import build_documents

OUT = Path("frontend/public/data/constellation.json")

# Names lawyers use for each Act in the legend (titles stay official in the data)
SHORT = {
    "The Bharatiya Nyaya Sanhita, 2023": "BNS 2023",
    "The Bharatiya Nagarik Suraksha Sanhita, 2023": "BNSS 2023",
    "The Code on Social Security, 2020": "Social Security Code 2020",
    "The Code on Wages, 2019": "Code on Wages 2019",
    "The Consumer Protection Act, 2019": "Consumer Protection Act 2019",
    "The Protection of Women from Domestic Violence Act, 2005": "Domestic Violence Act 2005",
    "The Hindu Marriage Act, 1955": "Hindu Marriage Act 1955",
    "The Industrial Relations Code, 2020": "Industrial Relations Code 2020",
    "The Occupational Safety, Health and Working Conditions Code, 2020": "OSH Code 2020",
    "The Sexual Harassment of Women at Workplace (Prevention, Prohibition and Redressal) Act, 2013": "POSH Act 2013",
    "The Real Estate (Regulation and Development) Act, 2016": "RERA 2016",
    "The Right to Information Act, 2005": "RTI Act 2005",
    "The Transfer of Property Act, 1882": "Transfer of Property Act 1882",
    "The Bharatiya Sakshya Adhiniyam, 2023": "BSA 2023",
    "The Legal Services Authorities Act, 1987": "Legal Services Authorities Act 1987",
    "The Hindu Minority and Guardianship Act, 1956": "Hindu Minority and Guardianship Act 1956",
    "The Dowry Prohibition Act, 1961": "Dowry Prohibition Act 1961",
    "The Limitation Act, 1963": "Limitation Act 1963",
    "The Uttar Pradesh Regulation of Urban Premises Tenancy Act, 2021": "UP Tenancy Act 2021",
    "The Protection of Children from Sexual Offences Act, 2012": "POCSO Act 2012",
    "The Code of Civil Procedure, 1908": "CPC 1908",
    "The Special Marriage Act, 1954": "Special Marriage Act 1954",
    "The Maintenance and Welfare of Parents and Senior Citizens Act, 2007": "Senior Citizens Act 2007",
    "The Negotiable Instruments Act, 1881": "NI Act 1881",
    "The Information Technology Act, 2000": "IT Act 2000",
    "The Motor Vehicles Act, 1988": "MV Act 1988",
    "The Guardians and Wards Act, 1890": "Guardians and Wards Act 1890",
    "The Scheduled Castes and the Scheduled Tribes (Prevention of Atrocities) Act, 1989": "SC/ST Atrocities Act 1989",
    "The Hindu Adoptions and Maintenance Act, 1956": "HAMA 1956",
    "The Hindu Succession Act, 1956": "Hindu Succession Act 1956",
    "The Indian Contract Act, 1872": "Contract Act 1872",
    "The Specific Relief Act, 1963": "Specific Relief Act 1963",
    "The Constitution of India": "Constitution of India",
}


def build() -> dict:
    acts: "OrderedDict[str, dict]" = OrderedDict()
    for doc in build_documents():
        m = doc["metadata"]
        if m["doc_type"] != "statute_section":
            continue
        act = acts.setdefault(m["act"], {"title": m["act"], "short": SHORT.get(m["act"], m["act"]),
                                         "domain": m["domain"], "sections": OrderedDict()})
        act["sections"].setdefault(m["section"], (m.get("topic") or "")[:80])
    return {
        "acts": [{**a, "sections": [[num, title] for num, title in a["sections"].items()]}
                 for a in acts.values()],
    }


def main():
    data = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    total = sum(len(a["sections"]) for a in data["acts"])
    print(f"Wrote {OUT}: {len(data['acts'])} Acts, {total} sections, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
