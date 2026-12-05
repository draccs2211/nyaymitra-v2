"""
Guardian Agent - NyayMitra 2.0
Urgency detector for the law firm tool.

LLM classifies whether the matter needs action within ~48 hours and which
emergency type it is (no keyword matching). The pipeline ALWAYS continues;
the alert is stored in `urgent_alert` and shown at the top of the final
response by the verification agent. If the LLM call fails, the guardian
fails open (no alert, guardian_status="unavailable").
"""
from backend.state import NyayMitraState, initial_state
from backend.llm import chat_json
from backend.agents.schemas import GuardianLLMOutput, GuardianOutput, to_state
from langsmith import traceable
import logging

logger = logging.getLogger("nyaymitra.guardian")
from openai import OpenAI

# ─── Urgency Levels ───────────────────────────────────────────────────────────

URGENCY_LEVELS = {
    "physical_threat": "CRITICAL",
    "domestic_violence": "CRITICAL",
    "sexual_assault": "CRITICAL",
    "custody_emergency": "HIGH",
    "illegal_detention": "HIGH",
    "anticipatory_bail_urgent": "HIGH",
    "property_emergency": "MEDIUM",
    "court_emergency": "MEDIUM"
}

# ─── Legal Remedies for Each Emergency Type ───────────────────────────────────
# Shown at the top of urgent answers, outside the citation guard, so every provision here
# is current law and, where the Act is in data/legal_corpus, checked against it by
# tests/test_guardian_alert.py. Old CrPC / IPC numbers appear only as "earlier ..." (the
# BNSS / BNS apply from 1 July 2024). Acts not in the corpus are marked NOT_IN_CORPUS.
NOT_IN_CORPUS = " (not in NyayMitra's corpus: verify)"

IMMEDIATE_LEGAL_REMEDIES = {
    "physical_threat": {
        "remedies": [
            "File FIR immediately (Section 173 BNSS) — cognizable offence",
            "Apply for Protection Order under PWDVA 2005 if domestic",
            "File for Anticipatory Bail if client accused",
            "Seek Police Protection Order from Magistrate"
        ],
        "sections": ["Section 173 BNSS (FIR; earlier s.154 CrPC)", "Section 18 PWDVA 2005 (Protection orders)",
                     "Section 482 BNSS (Anticipatory bail; earlier s.438 CrPC)"],
        "court": "Duty Magistrate / Sessions Court",
        "time_sensitivity": "File today — do not delay"
    },
    "domestic_violence": {
        "remedies": [
            "File DV complaint with Protection Officer",
            "Apply for Emergency Protection Order — can be same day",
            "File FIR under Section 85 BNS (s.498A IPC for acts before 1 July 2024)",
            "Apply for Residence Order to prevent eviction from shared household"
        ],
        "sections": ["Section 85 BNS (Cruelty by husband or relatives; earlier s.498A IPC)",
                     "Section 12 PWDVA 2005 (Application to Magistrate)", "Section 18 PWDVA 2005 (Protection orders)",
                     "Section 19 PWDVA 2005 (Residence orders)"],
        "court": "Judicial Magistrate First Class",
        "time_sensitivity": "Same day filing possible for emergency protection order"
    },
    "sexual_assault": {
        "remedies": [
            "File FIR immediately — police must register it under Section 173 BNSS",
            "Zero FIR can be filed at any police station",
            "Arrange the medical examination without delay — evidence is time-critical",
            "Apply for compensation under victim compensation scheme"
        ],
        "sections": ["Sections 63-64 BNS (Rape; earlier ss.375-376 IPC)",
                     "Section 74 BNS (Outraging modesty; earlier s.354 IPC)",
                     "Sections 4 and 6 POCSO 2012 (Penetrative sexual assault on a child; aggravated)",
                     "Section 19 POCSO 2012 (Reporting of offences against a child)"],
        "court": "Special Court / Sessions Court",
        "time_sensitivity": "File FIR without delay — evidence preservation critical"
    },
    "custody_emergency": {
        "remedies": [
            "File Habeas Corpus petition in High Court — emergency listing possible",
            "Apply for custody order from Family Court",
            "File complaint for kidnapping (Section 137 BNS) if child taken by non-custodial parent",
            "Contact police for missing child if minor"
        ],
        "sections": ["Article 226, Constitution of India (Habeas corpus)" + NOT_IN_CORPUS,
                     "Section 137 BNS (Kidnapping; earlier s.363 IPC)",
                     "Section 6 HMGA 1956 (Natural guardians of a Hindu minor)",
                     "Section 13 HMGA 1956 (Welfare of minor paramount)",
                     "Guardians and Wards Act, 1890" + NOT_IN_CORPUS],
        "court": "High Court (Habeas Corpus) / Family Court",
        "time_sensitivity": "Habeas Corpus — emergency listing same day possible"
    },
    "illegal_detention": {
        "remedies": [
            "File Habeas Corpus petition in High Court immediately",
            "Apply for bail before Sessions Court / High Court",
            "File complaint against police if unlawful detention",
            "Section 35 BNSS — grounds for arrest without warrant must be justified"
        ],
        "sections": ["Articles 21 and 226, Constitution of India (Liberty; Habeas corpus)" + NOT_IN_CORPUS,
                     "Sections 478, 480 and 483 BNSS (Bail; earlier ss.436, 437 and 439 CrPC)",
                     "Section 35 BNSS (Arrest without warrant; earlier s.41 CrPC)"],
        "court": "High Court / Sessions Court",
        "time_sensitivity": "Immediate — person in custody"
    },
    "anticipatory_bail_urgent": {
        "remedies": [
            "File anticipatory bail application in Sessions Court immediately",
            "If Sessions Court unavailable — file in High Court",
            "Prepare surety and documents in advance",
            "File interim anticipatory bail application for immediate relief"
        ],
        "sections": ["Section 482 BNSS (Anticipatory bail; earlier s.438 CrPC)",
                     "Section 483 BNSS (Bail powers of High Court / Sessions Court; earlier s.439 CrPC)"],
        "court": "Sessions Court / High Court",
        "time_sensitivity": "File before arrest — time critical"
    },
    "property_emergency": {
        "remedies": [
            "Apply for Stay Order / Injunction in Civil Court",
            "File for Status Quo Order",
            "Apply for Urgent Interim Relief in HC if municipal body involved",
            "Challenge demolition notice — file writ petition in HC"
        ],
        "sections": ["Order XXXIX Rules 1-2 CPC (Temporary injunction)",
                     "Order XXXIX Rule 3 CPC (Injunction without notice: reasons recorded)",
                     "Article 226, Constitution of India (Writ petition)" + NOT_IN_CORPUS],
        "court": "Civil Court / High Court",
        "time_sensitivity": "Same day injunction possible in urgent cases"
    },
    "court_emergency": {
        "remedies": [
            "File for adjournment application immediately",
            "Apply for Stay of proceedings",
            "File urgent application before same court",
            "Mention matter before court for urgent listing"
        ],
        "sections": ["Order XVII Rule 1 CPC (Adjournment; at most three times to a party)",
                     "Section 528 BNSS (Inherent powers of High Court; earlier s.482 CrPC)"],
        "court": "Same court where matter pending / High Court",
        "time_sensitivity": "Before next hearing date"
    }
}

# ─── Client safety helplines (CRITICAL alerts only) ───────────────────────────

CRITICAL_SAFETY_HELPLINES = [
    "112 — National emergency number (police / ambulance)",
    "181 — Women helpline",
    "1098 — Child helpline",
    "15100 — NALSA free legal aid",
]

# ─── LLM classification ───────────────────────────────────────────────────────

GUARDIAN_PROMPT = """You are the urgency screener for an Indian law firm's legal research tool.
Lawyers (not victims) type the queries, often about their clients.

Decide if the matter needs legal action within about 48 hours, and classify it.

Emergency types:
- physical_threat: ongoing or imminent threat to someone's life or body
- domestic_violence: ongoing abuse in a domestic relationship needing protection now
- sexual_assault: recent sexual assault where FIR / medical evidence is time-critical
- custody_emergency: child taken or held illegally right now
- illegal_detention: someone currently detained/arrested unlawfully
- anticipatory_bail_urgent: arrest is imminent
- property_emergency: eviction, sealing or demolition happening now or within days
- court_emergency: hearing, order execution or contempt within about 48 hours
- other: time-critical but none of the above

NOT an emergency: legal research or drafting ABOUT such offences without present
time pressure (e.g. "research case law on Section 376 for a trial next month"),
past events with no ongoing risk, or amounts/numbers that merely resemble section numbers.

Return ONLY JSON:
{"is_emergency": true/false, "emergency_type": "<type above, or empty if not an emergency>", "reasoning": "<one line>"}"""


def classify_urgency(query: str):
    """Returns (GuardianLLMOutput, Usage)."""
    data, usage = chat_json(OpenAI, GUARDIAN_PROMPT, f"Query: {query}", max_tokens=150, temperature=0)
    return GuardianLLMOutput.model_validate(data), usage


def build_lawyer_alert(emergency_type: str, urgency_level: str, reasoning: str = "") -> str:
    """
    Alert for the lawyer: immediate legal remedies, plus client-safety
    helplines when the urgency is CRITICAL (danger to a person).
    """
    remedies = IMMEDIATE_LEGAL_REMEDIES.get(emergency_type, {})

    if not remedies:
        alert = f"⚠️ URGENT CASE — {urgency_level} PRIORITY\nTime-sensitive matter: act promptly."
        if reasoning:
            alert += f"\nScreening note: {reasoning}"
        return alert + "\n\nFull research and analysis follow below."

    urgency_emoji = "🚨" if urgency_level == "CRITICAL" else "⚡" if urgency_level == "HIGH" else "⚠️"

    alert = f"""{urgency_emoji} URGENT CASE — {urgency_level} PRIORITY

━━━━━━━━━━━━━━━━━━━━━━━━
IMMEDIATE LEGAL REMEDIES:
━━━━━━━━━━━━━━━━━━━━━━━━"""

    for i, remedy in enumerate(remedies.get("remedies", []), 1):
        alert += f"\n{i}. {remedy}"

    alert += f"""

📋 APPLICABLE SECTIONS:
{chr(10).join(f'• {s}' for s in remedies.get('sections', []))}

🏛️ COURT: {remedies.get('court', 'Appropriate Court')}

⏰ TIME SENSITIVITY: {remedies.get('time_sensitivity', 'Act immediately')}"""

    if urgency_level == "CRITICAL":
        alert += "\n\n📞 FOR THE CLIENT'S IMMEDIATE SAFETY:\n"
        alert += "\n".join(f"• {h}" for h in CRITICAL_SAFETY_HELPLINES)

    alert += """

━━━━━━━━━━━━━━━━━━━━━━━━
Full research and analysis follow below.
━━━━━━━━━━━━━━━━━━━━━━━━"""

    return alert


# ─── Guardian Agent ───────────────────────────────────────────────────────────

@traceable(name="Guardian Agent")
def guardian_agent(state: NyayMitraState) -> dict:
    """
    Flags urgency and builds an alert; never stops the pipeline.
    Fails open: if classification is unavailable, no alert is raised.
    """
    query = state.get("user_query", "")

    try:
        result, usage = classify_urgency(query)
    except Exception as e:
        logger.warning(f"Classification unavailable: {e}")
        return to_state(GuardianOutput(
            is_emergency=False, emergency_type="", urgency_level="",
            urgent_alert="", guardian_status="unavailable",
        ))

    if not result.is_emergency:
        return to_state(GuardianOutput(
            is_emergency=False, emergency_type="", urgency_level="",
            urgent_alert="", guardian_status="checked", tokens_used=usage.total,
        ))

    urgency_level = URGENCY_LEVELS.get(result.emergency_type, "MEDIUM")
    logger.warning("Emergency flagged: %s (%s)", result.emergency_type, urgency_level)
    logger.debug("Guardian reasoning: %s", result.reasoning)
    return to_state(GuardianOutput(
        is_emergency=True,
        emergency_type=result.emergency_type,
        urgency_level=urgency_level,
        urgent_alert=build_lawyer_alert(result.emergency_type, urgency_level, result.reasoning),
        guardian_status="checked",
        tokens_used=usage.total,
    ))


# ─── Test ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    test_queries = [
        # Normal queries
        "My client's landlord is not returning security deposit",
        "Need to file RTI for government scheme",
        "Consumer forum complaint for defective product",

        # Emergency queries
        "Client facing domestic violence from husband — needs immediate help",
        "My client will be arrested tomorrow — anticipatory bail urgent",
        "Habeas corpus — client illegally detained by police",
        "Demolition notice received today — court order needed",
        "Custody — child abducted by father illegally",
        "Ex parte order passed — urgent stay required",
        "Client threatened to be killed — protection needed",

        # Should NOT be emergencies (old keyword false positives)
        "Research Supreme Court case law on Section 376 IPC for a trial next month",
        "Client paid Rs 3760 advance to the builder, wants refund",
    ]

    print("=" * 60)
    print("GUARDIAN AGENT TEST")
    print("=" * 60)

    base_state = initial_state()

    for query in test_queries:
        base_state["user_query"] = query
        result = guardian_agent(base_state)

        print(f"\nQuery: {query[:60]}")
        print(f"Emergency: {result['is_emergency']}", end="")

        if result["is_emergency"]:
            print(f" | Type: {result['emergency_type']} | Urgency: {result['urgency_level']}")
            print("Alert preview:")
            print(result["urgent_alert"][:200])
        else:
            print(" — Normal case, proceed to full pipeline")
        print("-" * 60)