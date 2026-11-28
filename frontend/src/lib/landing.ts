// Home page copy (signed-out visitors), English and Hindi.
// Every claim here must stay true to what the product does: no invented
// customers, statistics or contact details. Acts listed = data/legal_corpus.

export interface LandingCopy {
  nav: { product: string; how: string; safeguards: string; faq: string; signIn: string; join: string; menu: string };
  hero: { eyebrow: string; titleA: string; titleEm: string; titleB: string; lead: string; langs: string };
  demo: {
    label: string; question: string; stages: string[]; summaryLabel: string; summary: string;
    lawLabel: string; found: string; flagged: string; missingLabel: string; missing: string[]; replay: string;
  };
  acts: { label: string };
  features: {
    title: string;
    items: { kicker: string; title: string; body: string }[];
    sources: { title: string; rows: string[] };
    facts: { title: string; corrected: string; old: string; now: string; rows: string[] };
    draft: { title: string; approved: string; blanks: string; word: string; pdf: string };
  };
  how: { title: string; lead: string; steps: { title: string; body: string }[] };
  safeguards: { title: string; lead: string; items: { title: string; body: string }[] };
  roles: { title: string; items: { title: string; body: string }[] };
  faq: { title: string; items: { q: string; a: string }[] };
  cta: { title: string; body: string };
  footer: { note: string };
}

/** Acts whose text the answers come from (data/legal_corpus). Names stay in English, as cited in court. */
export const ACTS = [
  "Bharatiya Nyaya Sanhita, 2023",
  "Bharatiya Nagarik Suraksha Sanhita, 2023",
  "Industrial Relations Code, 2020",
  "Code on Wages, 2019",
  "Code on Social Security, 2020",
  "Occupational Safety, Health and Working Conditions Code, 2020",
  "Consumer Protection Act, 2019",
  "Right to Information Act, 2005",
  "Real Estate (Regulation and Development) Act, 2016",
  "Sexual Harassment of Women at Workplace Act, 2013",
  "Protection of Women from Domestic Violence Act, 2005",
  "Hindu Marriage Act, 1955",
  "Transfer of Property Act, 1882",
];

export const LANDING: Record<"en" | "hi", LandingCopy> = {
  en: {
    nav: { product: "Product", how: "How it works", safeguards: "Safeguards", faq: "FAQ",
      signIn: "Sign in", join: "Join with invite", menu: "Menu" },
    hero: {
      eyebrow: "Legal research for Indian law firms",
      titleA: "Legal research that ", titleEm: "shows its work", titleB: ".",
      lead: "NyayMitra reads the statute text, answers in English, Hindi or Hinglish, and tells you what it found, what it could not verify and what it still needs to know. Drafts go to a senior lawyer before anyone uses them.",
      langs: "English · हिंदी · Hinglish",
    },
    demo: {
      label: "Example",
      question: "Client ko 2 saal baad bina notice ke nikaal diya, Kanpur ki factory. Kya remedy hai?",
      stages: ["Reading the question", "Searching 13 Acts", "Checking citations"],
      summaryLabel: "Summary",
      summary: "Retrenching a worker with a year or more of continuous service needs one month's notice, or wages in lieu, and retrenchment compensation.",
      lawLabel: "Applicable law",
      found: "Found in source",
      flagged: "Not in the sources · verify before citing",
      missingLabel: "Missing facts",
      missing: ["Date of dismissal", "Number of workers", "Monthly wages"],
      replay: "Replay",
    },
    acts: { label: "Answers come from the text of" },
    features: {
      title: "One matter, from the first question to an approved notice.",
      items: [
        { kicker: "Research", title: "Every answer comes with its sources",
          body: "Answers name the Acts and sections they rely on. Sections you cite are looked up word for word. Anything the system cannot find in its sources is flagged instead of being presented as settled law." },
        { kicker: "Facts", title: "It keeps the facts straight as they change",
          body: "Clients rarely tell the whole story at once. Each message updates a facts sheet for the matter. A correction replaces the old fact, and facts you have already given stop appearing as missing." },
        { kicker: "Drafting", title: "Drafts in English and Hindi, approved before use",
          body: "Legal notices, complaints and RTI applications arrive with the unknowns left as blanks, never guessed. Fill them in, send the draft for review, and download the approved version as Word or PDF." },
      ],
      sources: { title: "Sources", rows: ["Industrial Relations Code, 2020 · s.70", "Industrial Relations Code, 2020 · s.2(zh)", "Code on Wages, 2019 · s.17"] },
      facts: { title: "Facts so far", corrected: "Corrected by your last message", old: "Worked 3 years", now: "Worked 2 years",
        rows: ["Client: Ramesh Kumar, machine operator", "Place: Kanpur, Uttar Pradesh", "Wants: reinstatement or compensation"] },
      draft: { title: "Legal notice", approved: "Approved", blanks: "2 blanks filled", word: "Word", pdf: "PDF" },
    },
    how: {
      title: "How a matter moves through NyayMitra",
      lead: "Four steps, the same every time.",
      steps: [
        { title: "Ask", body: "Describe the matter in your own words, in English, Hindi or Hinglish. Pick the state and the case." },
        { title: "Research", body: "NyayMitra searches the Acts, looks up the sections you cited and screens the matter for urgency." },
        { title: "Review", body: "Read the answer with its sources, the missing facts, the uncertainties and the questions to resolve." },
        { title: "Approve", body: "A senior lawyer approves the draft. It is saved to the case and ready to download." },
      ],
    },
    safeguards: {
      title: "Built for how law firms are held accountable",
      lead: "The system is designed to make its limits visible.",
      items: [
        { title: "Citation check", body: "Provisions not found in the research sources are flagged before anyone relies on them." },
        { title: "No verdicts", body: "It never calls a case strong or weak. It lists missing facts, uncertainties and questions for the lawyer." },
        { title: "Senior approval", body: "Drafts wait in a review queue. Associates cannot approve their own work." },
        { title: "Minimal client data", body: "Question text is not stored by default, and logs are deleted on a schedule." },
        { title: "Invite-only access", body: "Firm admins invite colleagues and set roles. Deactivating someone signs them out everywhere." },
        { title: "Audit trail", body: "Every view of a case, every approval and every download is recorded." },
      ],
    },
    roles: {
      title: "Made for the whole firm",
      items: [
        { title: "Associates", body: "Research matters, keep the facts of each case, and prepare drafts in English and Hindi." },
        { title: "Seniors", body: "Review answers and drafts, fill any remaining blanks, then approve or return with notes." },
        { title: "Admins", body: "Invite colleagues, set roles and see the firm's AI usage for the day." },
      ],
    },
    faq: {
      title: "Questions firms ask",
      items: [
        { q: "Is this legal advice?", a: "No. NyayMitra assists advocates with research and drafting. A lawyer reviews everything before it reaches a client or a court." },
        { q: "Which laws does it cover?", a: "Central law including BNS and BNSS, the four Labour Codes, consumer protection, RTI, RERA, POSH, domestic violence, Hindu marriage and transfer of property. Anything outside its sources is flagged." },
        { q: "Does it cite case law?", a: "Answers are grounded in statute text today. Case-law search is planned as a discovery aid, and a judgment will always need to be read before it is cited." },
        { q: "Can I work in Hindi?", a: "Yes. Ask in Hindi, English or Hinglish. Answers follow your language, and drafts come in both English and Hindi." },
        { q: "What happens to client information?", a: "Access is by firm invitation only. Question text is not stored unless your firm turns that on, logs are deleted after a set period, and access to cases and documents is audited." },
      ],
    },
    cta: {
      title: "Ready when your firm is.",
      body: "Access is by invitation. If your firm already uses NyayMitra, sign in or join with the code your admin sent you. New firms are set up by the NyayMitra team, who send the first admin invite.",
    },
    footer: { note: "For advocates and law firms. NyayMitra assists legal research; it does not replace a lawyer's judgment." },
  },

  hi: {
    nav: { product: "उत्पाद", how: "कैसे काम करता है", safeguards: "सुरक्षा उपाय", faq: "प्रश्नोत्तर",
      signIn: "साइन इन", join: "आमंत्रण से जुड़ें", menu: "मेनू" },
    hero: {
      eyebrow: "भारतीय विधि फ़र्मों के लिए कानूनी शोध",
      titleA: "कानूनी शोध, जो ", titleEm: "अपना आधार दिखाता है", titleB: "।",
      lead: "NyayMitra क़ानून का मूल पाठ पढ़ता है, हिंदी, English या Hinglish में उत्तर देता है, और बताता है कि उसे क्या मिला, क्या सत्यापित नहीं हो सका और अभी कौन-से तथ्य चाहिए। मसौदे उपयोग से पहले वरिष्ठ वकील के पास जाते हैं।",
      langs: "English · हिंदी · Hinglish",
    },
    demo: {
      label: "उदाहरण",
      question: "Client ko 2 saal baad bina notice ke nikaal diya, Kanpur ki factory. Kya remedy hai?",
      stages: ["प्रश्न समझना", "13 अधिनियमों में खोज", "उद्धरणों की जाँच"],
      summaryLabel: "सारांश",
      summary: "एक वर्ष या अधिक निरंतर सेवा वाले कर्मकार की छंटनी के लिए एक माह का नोटिस या उसके बदले वेतन, और छंटनी प्रतिकर ज़रूरी है।",
      lawLabel: "लागू क़ानून",
      found: "स्रोत में मिला",
      flagged: "स्रोतों में नहीं · उद्धृत करने से पहले जाँचें",
      missingLabel: "अनुपलब्ध तथ्य",
      missing: ["निकाले जाने की तिथि", "कर्मकारों की संख्या", "मासिक वेतन"],
      replay: "फिर से चलाएँ",
    },
    acts: { label: "उत्तर इनके मूल पाठ से आते हैं" },
    features: {
      title: "एक मामला, पहले प्रश्न से स्वीकृत नोटिस तक।",
      items: [
        { kicker: "शोध", title: "हर उत्तर के साथ उसके स्रोत",
          body: "उत्तर उन अधिनियमों और धाराओं के नाम देते हैं जिन पर वे आधारित हैं। आपकी बताई धाराएँ शब्दशः देखी जाती हैं। जो बात स्रोतों में नहीं मिलती, उसे तय क़ानून की तरह पेश करने के बजाय चिह्नित किया जाता है।" },
        { kicker: "तथ्य", title: "तथ्य बदलें, तब भी सब सही क्रम में",
          body: "मुवक्किल पूरी बात एक बार में कम ही बताते हैं। हर संदेश मामले के तथ्य-पत्र को अपडेट करता है। सुधार पुराने तथ्य की जगह लेता है, और जो तथ्य आप बता चुके हैं वे अनुपलब्ध के रूप में नहीं दिखते।" },
        { kicker: "मसौदा", title: "अंग्रेज़ी और हिंदी में मसौदे, उपयोग से पहले स्वीकृत",
          body: "कानूनी नोटिस, शिकायतें और RTI आवेदन, जिनमें अज्ञात बातें रिक्त स्थान के रूप में छोड़ी जाती हैं, अनुमान से नहीं भरी जातीं। उन्हें भरें, समीक्षा के लिए भेजें, और स्वीकृत मसौदा Word या PDF में डाउनलोड करें।" },
      ],
      sources: { title: "स्रोत", rows: ["Industrial Relations Code, 2020 · s.70", "Industrial Relations Code, 2020 · s.2(zh)", "Code on Wages, 2019 · s.17"] },
      facts: { title: "अब तक के तथ्य", corrected: "आपके पिछले संदेश से सुधारा गया", old: "3 साल काम किया", now: "2 साल काम किया",
        rows: ["मुवक्किल: रमेश कुमार, मशीन ऑपरेटर", "स्थान: कानपुर, उत्तर प्रदेश", "चाहते हैं: बहाली या प्रतिकर"] },
      draft: { title: "कानूनी नोटिस", approved: "स्वीकृत", blanks: "2 रिक्त स्थान भरे गए", word: "Word", pdf: "PDF" },
    },
    how: {
      title: "NyayMitra में एक मामला कैसे आगे बढ़ता है",
      lead: "चार चरण, हर बार एक जैसे।",
      steps: [
        { title: "पूछें", body: "मामला अपने शब्दों में हिंदी, English या Hinglish में लिखें। राज्य और मामला चुनें।" },
        { title: "शोध", body: "NyayMitra अधिनियमों में खोजता है, आपकी बताई धाराएँ देखता है और तात्कालिकता की जाँच करता है।" },
        { title: "समीक्षा", body: "स्रोतों के साथ उत्तर, अनुपलब्ध तथ्य, अनिश्चितताएँ और हल करने योग्य प्रश्न पढ़ें।" },
        { title: "स्वीकृति", body: "वरिष्ठ वकील मसौदा स्वीकृत करते हैं। वह मामले में सहेजा जाता है और डाउनलोड के लिए तैयार रहता है।" },
      ],
    },
    safeguards: {
      title: "विधि फ़र्मों की जवाबदेही के अनुसार बनाया गया",
      lead: "यह प्रणाली अपनी सीमाएँ साफ़ दिखाने के लिए बनाई गई है।",
      items: [
        { title: "उद्धरण जाँच", body: "जो प्रावधान शोध स्रोतों में नहीं मिलते, उन पर भरोसा करने से पहले उन्हें चिह्नित किया जाता है।" },
        { title: "कोई निर्णय नहीं", body: "यह किसी केस को मज़बूत या कमज़ोर नहीं कहता। यह अनुपलब्ध तथ्य, अनिश्चितताएँ और वकील के लिए प्रश्न बताता है।" },
        { title: "वरिष्ठ की स्वीकृति", body: "मसौदे समीक्षा कतार में रहते हैं। एसोसिएट अपना काम स्वयं स्वीकृत नहीं कर सकते।" },
        { title: "न्यूनतम मुवक्किल डेटा", body: "प्रश्न का पाठ सामान्यतः सहेजा नहीं जाता, और लॉग तय समय पर हटा दिए जाते हैं।" },
        { title: "केवल आमंत्रण से प्रवेश", body: "फ़र्म एडमिन सहकर्मियों को आमंत्रित करते हैं और भूमिकाएँ तय करते हैं। निष्क्रिय करने पर व्यक्ति हर जगह से साइन आउट हो जाता है।" },
        { title: "ऑडिट रिकॉर्ड", body: "मामले का हर अवलोकन, हर स्वीकृति और हर डाउनलोड दर्ज होता है।" },
      ],
    },
    roles: {
      title: "पूरी फ़र्म के लिए",
      items: [
        { title: "एसोसिएट", body: "मामलों पर शोध करें, हर केस के तथ्य रखें, और अंग्रेज़ी व हिंदी में मसौदे तैयार करें।" },
        { title: "वरिष्ठ", body: "उत्तर और मसौदे जाँचें, बचे रिक्त स्थान भरें, फिर स्वीकृत करें या टिप्पणी के साथ लौटाएँ।" },
        { title: "एडमिन", body: "सहकर्मियों को आमंत्रित करें, भूमिकाएँ तय करें और फ़र्म का आज का AI उपयोग देखें।" },
      ],
    },
    faq: {
      title: "फ़र्मों के सामान्य प्रश्न",
      items: [
        { q: "क्या यह कानूनी सलाह है?", a: "नहीं। NyayMitra अधिवक्ताओं को शोध और मसौदा तैयार करने में सहायता करता है। मुवक्किल या अदालत तक पहुँचने से पहले वकील सब कुछ जाँचते हैं।" },
        { q: "कौन-से क़ानून शामिल हैं?", a: "केंद्रीय क़ानून, जिनमें BNS और BNSS, चारों श्रम संहिताएँ, उपभोक्ता संरक्षण, RTI, RERA, POSH, घरेलू हिंसा, हिंदू विवाह और संपत्ति अंतरण शामिल हैं। स्रोतों से बाहर की बात चिह्नित की जाती है।" },
        { q: "क्या यह केस लॉ उद्धृत करता है?", a: "अभी उत्तर क़ानून के मूल पाठ पर आधारित हैं। केस लॉ खोज को खोज-सहायक के रूप में जोड़ने की योजना है, और किसी निर्णय को उद्धृत करने से पहले उसे पढ़ना हमेशा ज़रूरी रहेगा।" },
        { q: "क्या मैं हिंदी में काम कर सकता हूँ?", a: "हाँ। हिंदी, English या Hinglish में पूछें। उत्तर आपकी भाषा में आते हैं, और मसौदे अंग्रेज़ी और हिंदी दोनों में मिलते हैं।" },
        { q: "मुवक्किल की जानकारी का क्या होता है?", a: "प्रवेश केवल फ़र्म के आमंत्रण से है। प्रश्न का पाठ तब तक सहेजा नहीं जाता जब तक आपकी फ़र्म इसे चालू न करे, लॉग तय अवधि के बाद हटते हैं, और मामलों व दस्तावेज़ों तक पहुँच का ऑडिट होता है।" },
      ],
    },
    cta: {
      title: "आपकी फ़र्म के लिए तैयार।",
      body: "प्रवेश आमंत्रण से होता है। अगर आपकी फ़र्म पहले से NyayMitra का उपयोग करती है, तो साइन इन करें या एडमिन से मिले कोड से जुड़ें। नई फ़र्मों को NyayMitra टीम जोड़ती है, जो पहला एडमिन आमंत्रण भेजती है।",
    },
    footer: { note: "अधिवक्ताओं और विधि फ़र्मों के लिए। NyayMitra कानूनी शोध में सहायता करता है; यह वकील के विवेक का स्थान नहीं लेता।" },
  },
};
