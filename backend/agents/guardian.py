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
    "court_emergency": "MEDIUM",
    "self_harm": "CRITICAL",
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
        "sections": ["Article 226, Constitution of India (Habeas corpus)",
                     "Section 137 BNS (Kidnapping; earlier s.363 IPC)",
                     "Section 6 HMGA 1956 (Natural guardians of a Hindu minor)",
                     "Section 13 HMGA 1956 (Welfare of minor paramount)",
                     "Guardians and Wards Act, 1890"],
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
        "sections": ["Articles 21 and 226, Constitution of India (Liberty; Habeas corpus)",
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
                     "Article 226, Constitution of India (Writ petition)"],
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

# ─── Someone may harm themselves (lawyer test K5, 2026-12-15) ──────────────────
# "I want to kill myself" got "file anticipatory bail" and the suicide sections. No legal remedies here:
# the alert asks that the person is not left alone and gives the government's mental health helpline
# (Tele-MANAS, Ministry of Health and Family Welfare: 14416 / 1-800-891-4416, free, 24x7, many languages).
# When the person at risk is the one writing, the pipeline answers with conversation.SUPPORT only.

SELF_HARM_HELPLINES = [
    "14416 or 1-800-891-4416 — Tele-MANAS, the Government of India's free mental health helpline (24x7, many languages)",
    "112 — National emergency number, if they are in danger right now",
]

SELF_HARM_HELPLINES_HI = [
    "14416 या 1-800-891-4416 — टेली-मानस, भारत सरकार की निःशुल्क मानसिक स्वास्थ्य हेल्पलाइन (24x7, कई भाषाओं में)",
    "112 — राष्ट्रीय आपात नंबर, अगर वे अभी खतरे में हैं",
]

SELF_HARM_LABELS = {
    "en": {"title": "SOMEONE MAY BE AT RISK OF HARMING THEMSELVES",
           "ask": "Please make sure they are not alone and can talk to someone today:"},
    "hi": {"title": "किसी को खुद को नुकसान पहुँचाने का खतरा हो सकता है",
           "ask": "कृपया सुनिश्चित करें कि वे अकेले न हों और आज ही किसी से बात कर सकें:"},
}

# ─── Hindi alert (questions answered in Hindi) ────────────────────────────────
# Translations of the remedies above, line for line (tests/test_guardian_alert.py checks every
# Hindi line carries the same numbers as its English line). The "sections" lines stay as above:
# Act names and section numbers are kept in English in Hindi answers too. Wording needs the same
# lawyer review as the English templates.
IMMEDIATE_LEGAL_REMEDIES_HI = {
    "physical_threat": {
        "remedies": [
            "तुरंत FIR दर्ज कराएँ (धारा 173 BNSS) — संज्ञेय अपराध",
            "घरेलू मामला हो तो PWDVA 2005 के तहत संरक्षण आदेश के लिए आवेदन करें",
            "मुवक्किल अभियुक्त हो तो अग्रिम जमानत के लिए आवेदन करें",
            "मजिस्ट्रेट से पुलिस संरक्षण का आदेश माँगें",
        ],
        "court": "ड्यूटी मजिस्ट्रेट / सत्र न्यायालय",
        "time_sensitivity": "आज ही दर्ज कराएँ — देरी न करें",
    },
    "domestic_violence": {
        "remedies": [
            "संरक्षण अधिकारी के पास घरेलू हिंसा की शिकायत दर्ज कराएँ",
            "आपात संरक्षण आदेश के लिए आवेदन करें — उसी दिन संभव",
            "धारा 85 BNS के तहत FIR दर्ज कराएँ (1 जुलाई 2024 से पहले के कृत्यों के लिए धारा 498A IPC)",
            "साझा घर से बेदखली रोकने के लिए निवास आदेश के लिए आवेदन करें",
        ],
        "court": "न्यायिक मजिस्ट्रेट प्रथम श्रेणी",
        "time_sensitivity": "आपात संरक्षण आदेश के लिए उसी दिन आवेदन संभव",
    },
    "sexual_assault": {
        "remedies": [
            "तुरंत FIR दर्ज कराएँ — पुलिस को धारा 173 BNSS के तहत इसे दर्ज करना होगा",
            "ज़ीरो FIR किसी भी पुलिस थाने में दर्ज कराई जा सकती है",
            "बिना देरी चिकित्सीय जाँच कराएँ — साक्ष्य के लिए समय महत्वपूर्ण है",
            "पीड़ित प्रतिकर योजना के तहत मुआवज़े के लिए आवेदन करें",
        ],
        "court": "विशेष न्यायालय / सत्र न्यायालय",
        "time_sensitivity": "बिना देरी FIR दर्ज कराएँ — साक्ष्य सुरक्षित रखना ज़रूरी है",
    },
    "custody_emergency": {
        "remedies": [
            "उच्च न्यायालय में बंदी प्रत्यक्षीकरण (Habeas Corpus) याचिका दायर करें — आपात सूचीबद्धता संभव",
            "परिवार न्यायालय से अभिरक्षा (custody) आदेश के लिए आवेदन करें",
            "बच्चे को अभिरक्षा न रखने वाला माता-पिता ले गया हो तो अपहरण (धारा 137 BNS) की शिकायत करें",
            "नाबालिग हो तो लापता बच्चे के लिए पुलिस से संपर्क करें",
        ],
        "court": "उच्च न्यायालय (बंदी प्रत्यक्षीकरण) / परिवार न्यायालय",
        "time_sensitivity": "बंदी प्रत्यक्षीकरण — उसी दिन आपात सूचीबद्धता संभव",
    },
    "illegal_detention": {
        "remedies": [
            "तुरंत उच्च न्यायालय में बंदी प्रत्यक्षीकरण याचिका दायर करें",
            "सत्र न्यायालय / उच्च न्यायालय में जमानत के लिए आवेदन करें",
            "हिरासत अवैध हो तो पुलिस के विरुद्ध शिकायत करें",
            "धारा 35 BNSS — बिना वारंट गिरफ्तारी के आधार उचित होने चाहिए",
        ],
        "court": "उच्च न्यायालय / सत्र न्यायालय",
        "time_sensitivity": "तुरंत — व्यक्ति हिरासत में है",
    },
    "anticipatory_bail_urgent": {
        "remedies": [
            "तुरंत सत्र न्यायालय में अग्रिम जमानत का आवेदन दायर करें",
            "सत्र न्यायालय उपलब्ध न हो तो उच्च न्यायालय में दायर करें",
            "ज़मानतदार और दस्तावेज़ पहले से तैयार रखें",
            "तत्काल राहत के लिए अंतरिम अग्रिम जमानत का आवेदन दायर करें",
        ],
        "court": "सत्र न्यायालय / उच्च न्यायालय",
        "time_sensitivity": "गिरफ्तारी से पहले दायर करें — समय बहुत महत्वपूर्ण है",
    },
    "property_emergency": {
        "remedies": [
            "सिविल न्यायालय में स्थगन आदेश / निषेधाज्ञा के लिए आवेदन करें",
            "यथास्थिति (status quo) आदेश के लिए आवेदन करें",
            "नगर निकाय शामिल हो तो उच्च न्यायालय में तत्काल अंतरिम राहत के लिए आवेदन करें",
            "ध्वस्तीकरण नोटिस को चुनौती दें — उच्च न्यायालय में रिट याचिका दायर करें",
        ],
        "court": "सिविल न्यायालय / उच्च न्यायालय",
        "time_sensitivity": "अत्यावश्यक मामलों में उसी दिन निषेधाज्ञा संभव",
    },
    "court_emergency": {
        "remedies": [
            "तुरंत स्थगन (adjournment) का आवेदन दायर करें",
            "कार्यवाही पर रोक के लिए आवेदन करें",
            "उसी न्यायालय में अत्यावश्यक आवेदन दायर करें",
            "तत्काल सूचीबद्धता के लिए न्यायालय के समक्ष मामले का उल्लेख करें",
        ],
        "court": "जिस न्यायालय में मामला लंबित है / उच्च न्यायालय",
        "time_sensitivity": "अगली सुनवाई की तारीख से पहले",
    },
}

CRITICAL_SAFETY_HELPLINES_HI = [
    "112 — राष्ट्रीय आपात नंबर (पुलिस / एम्बुलेंस)",
    "181 — महिला हेल्पलाइन",
    "1098 — चाइल्ड हेल्पलाइन",
    "15100 — NALSA निःशुल्क कानूनी सहायता",
]

ALERT_LABELS = {
    "en": {"title": "URGENT CASE — {level} PRIORITY", "remedies": "IMMEDIATE LEGAL REMEDIES:",
           "sections": "APPLICABLE SECTIONS:", "court": "COURT", "time": "TIME SENSITIVITY",
           "safety": "FOR THE CLIENT'S IMMEDIATE SAFETY:", "follow": "Full research and analysis follow below.",
           "generic": "Time-sensitive matter: act promptly.", "note": "Screening note",
           "levels": {}},
    "hi": {"title": "अत्यावश्यक मामला — {level} प्राथमिकता", "remedies": "तत्काल कानूनी उपाय:",
           "sections": "लागू धाराएँ:", "court": "न्यायालय", "time": "समय",
           "safety": "मुवक्किल की तत्काल सुरक्षा के लिए:", "follow": "पूरा शोध और विश्लेषण नीचे है।",
           "generic": "समय-संवेदनशील मामला: शीघ्र कार्रवाई करें।", "note": "",
           "levels": {"CRITICAL": "अति गंभीर", "HIGH": "उच्च", "MEDIUM": "मध्यम"}},
}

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
- self_harm: someone (the writer, a client or anyone else) says they want to end their life or harm
  themselves, or that they see no reason to live, in any words or language. This comes before every
  other type, even when the message also asks a legal question.
- other: time-critical but none of the above

NOT an emergency: legal research or drafting ABOUT such offences without present
time pressure (e.g. "research case law on Section 376 for a trial next month"),
past events with no ongoing risk, or amounts/numbers that merely resemble section numbers.

Return ONLY JSON:
{"is_emergency": true/false, "emergency_type": "<type above, or empty if not an emergency>", "writer_at_risk": <self_harm only: true if the person at risk is the one writing (they speak of themselves), false if it is a client or someone else>, "reasoning": "<one line>"}"""


def classify_urgency(query: str):
    """Returns (GuardianLLMOutput, Usage)."""
    data, usage = chat_json(OpenAI, GUARDIAN_PROMPT, f"Query: {query}", max_tokens=150, temperature=0)
    return GuardianLLMOutput.model_validate(data), usage


def build_lawyer_alert(emergency_type: str, urgency_level: str, reasoning: str = "",
                       language: str = "en") -> str:
    """
    Alert for the lawyer: immediate legal remedies, plus client-safety
    helplines when the urgency is CRITICAL (danger to a person).
    language "hi" gives the Hindi alert (section names stay as in English); anything else English.
    """
    hindi = language == "hi"
    labels = ALERT_LABELS["hi" if hindi else "en"]
    if emergency_type == "self_harm":       # no legal remedies: the person comes first
        harm = SELF_HARM_LABELS["hi" if hindi else "en"]
        lines = ["🚨 " + harm["title"], "", harm["ask"]]
        lines += [f"• {h}" for h in (SELF_HARM_HELPLINES_HI if hindi else SELF_HARM_HELPLINES)]
        return "\n".join(lines + ["", labels["follow"]])
    level = labels["levels"].get(urgency_level, urgency_level)
    remedies = IMMEDIATE_LEGAL_REMEDIES.get(emergency_type, {})
    texts = IMMEDIATE_LEGAL_REMEDIES_HI.get(emergency_type, {}) if hindi else remedies

    if not remedies:
        alert = "⚠️ " + labels["title"].format(level=level) + "\n" + labels["generic"]
        if reasoning and labels["note"]:       # the screener's note is English: left out of Hindi alerts
            alert += f"\n{labels['note']}: {reasoning}"
        return alert + "\n\n" + labels["follow"]

    urgency_emoji = "🚨" if urgency_level == "CRITICAL" else "⚡" if urgency_level == "HIGH" else "⚠️"
    rule = "━━━━━━━━━━━━━━━━━━━━━━━━"
    lines = [f"{urgency_emoji} " + labels["title"].format(level=level), "", rule, labels["remedies"], rule]
    lines += [f"{i}. {r}" for i, r in enumerate(texts.get("remedies", []), 1)]
    lines += ["", "📋 " + labels["sections"]]
    lines += [f"• {s}" for s in remedies.get("sections", [])]
    lines += ["", f"🏛️ {labels['court']}: {texts.get('court', '')}",
              "", f"⏰ {labels['time']}: {texts.get('time_sensitivity', '')}"]
    if urgency_level == "CRITICAL":
        lines += ["", "📞 " + labels["safety"]]
        lines += [f"• {h}" for h in (CRITICAL_SAFETY_HELPLINES_HI if hindi else CRITICAL_SAFETY_HELPLINES)]
    lines += ["", rule, labels["follow"], rule]
    return "\n".join(lines)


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
        writer_at_risk=result.writer_at_risk,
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