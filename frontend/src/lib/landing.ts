// Home page copy (signed-out visitors), English and Hindi.
// Every claim here must stay true to what the product does: no invented
// customers, statistics or contacts. Section/Act counts come from
// public/data/constellation.json (built from data/legal_corpus), never typed in.

export interface LandingCopy {
  nav: { product: string; how: string; safeguards: string; faq: string; signIn: string; join: string; menu: string };
  hero: {
    title: string;
    lead: (sections: string, acts: number) => string;
    hint: string;
    legend: string;
    sectionsOf: (n: string) => string;
  };
  demo: {
    label: string; question: string; stages: string[];
    lawLabel: string; found: string; flagged: string; missingLabel: string; missing: string[]; replay: string;
  };
  product: {
    title: string; lead: string; caption: string; imageAlt: string;
    callouts: { title: string; body: string }[];
  };
  statement: { line: string; imageAlt: string };
  how: { title: string; steps: { title: string; body: string }[] };
  safeguards: { title: string; lead: string; imageAlt: string; items: { title: string; body: string }[] };
  roles: { title: string; items: { title: string; body: string }[] };
  faq: { title: string; items: { q: string; a: string }[] };
  cta: { title: string; body: string; imageAlt: string };
  footer: { note: string; caseLaw: string };
}

export const LANDING: Record<"en" | "hi", LandingCopy> = {
  en: {
    nav: { product: "Product", how: "How it works", safeguards: "Safeguards", faq: "Questions",
      signIn: "Sign in", join: "Join with invite", menu: "Main" },
    hero: {
      title: "Behind every answer, a section of law.",
      lead: (sections, acts) => `NyayMitra searches ${sections} provisions across ${acts} Acts, answers in English, Hindi or Hinglish, and shows which section each point comes from, what it could not verify and what it still needs to know.`,
      hint: "Each point is one provision (a section, article or rule) of an Act that NyayMitra searches. Drag to turn it; point at one to read its title.",
      legend: "Acts in the library",
      sectionsOf: (n) => `${n} provisions`,
    },
    demo: {
      label: "Example research",
      question: "Client ko 2 saal baad bina notice ke nikaal diya, Kanpur ki factory. Kya remedy hai?",
      stages: ["Reading the question", "Searching the Acts", "Checking citations"],
      lawLabel: "Applicable law",
      found: "Found in source",
      flagged: "Not in the sources, verify before citing",
      missingLabel: "Missing facts",
      missing: ["Date of dismissal", "Number of workers", "Monthly wages"],
      replay: "Replay",
    },
    product: {
      title: "One screen for the whole matter",
      lead: "The answer comes first. Beside it sit the facts of the matter, the sources it used and the draft, so nothing has to be pieced together later.",
      caption: "Example matter with sample data.",
      imageAlt: "The NyayMitra research screen: an answer about a dismissal, with the facts sheet, named sources and a draft legal notice beside it.",
      callouts: [
        { title: "Facts that keep up", body: "Each message updates the facts sheet. A correction replaces the old fact, and facts you have given stop appearing as missing." },
        { title: "Sources by name", body: "Every answer lists the Acts and sections it used. A provision or Act that is not in the sources is flagged in red." },
        { title: "Drafts with honest blanks", body: "Unknown details stay as highlighted blanks. Fill them in, send the draft for review, and download the approved version as Word or PDF." },
      ],
    },
    statement: {
      line: "If NyayMitra cannot find a section for something, it says so instead of guessing.",
      imageAlt: "Old leather-bound books behind the glass door of a library cabinet.",
    },
    how: {
      title: "How a matter moves through NyayMitra",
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
      imageAlt: "An open book and a gavel on a desk.",
      items: [
        { title: "Citation check", body: "Sections, Acts and time limits not found in the sources are flagged before anyone relies on them." },
        { title: "Repealed law marked", body: "Sources that have been repealed, such as the IPC or the Industrial Disputes Act, are labelled as no longer current." },
        { title: "No verdicts", body: "It never calls a case strong or weak. It lists missing facts, uncertainties and questions for the lawyer." },
        { title: "Senior approval", body: "Drafts wait in a review queue. Associates cannot approve their own work." },
        { title: "Minimal client data", body: "Question text is not stored by default, access is by invitation, and logs are deleted on a schedule." },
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
        { q: "Which laws does it cover?", a: "Central law including BNS, BNSS and BSA, the Limitation Act, the four Labour Codes, consumer protection, RTI, RERA, POSH, domestic violence, dowry prohibition, Hindu marriage and guardianship, legal services and Lok Adalats, and transfer of property. Anything outside its sources is flagged." },
        { q: "Does it cite case law?", a: "Answers are grounded in statute text today. Case-law search is planned as a discovery aid, and a judgment will always need to be read before it is cited." },
        { q: "Can I work in Hindi?", a: "Yes. Ask in Hindi, English or Hinglish. Answers follow your language, and drafts come in both English and Hindi." },
        { q: "What happens to client information?", a: "Access is by firm invitation only. Question text is not stored unless your firm turns that on, logs are deleted after a set period, and access to cases and documents is audited." },
      ],
    },
    cta: {
      title: "Ready when your firm is.",
      body: "Access is by invitation. If your firm already uses NyayMitra, sign in or join with the code your admin sent you. New firms are set up by the NyayMitra team, who send the first admin invite.",
      imageAlt: "A gavel on a wooden desk while a judge writes in the background.",
    },
    footer: { note: "For advocates and law firms. NyayMitra assists legal research; it does not replace a lawyer's judgment.",
      caseLaw: "Related judgments are found with Indian Kanoon's case-law search, for discovery only." },
  },

  hi: {
    nav: { product: "उत्पाद", how: "कैसे काम करता है", safeguards: "सुरक्षा उपाय", faq: "प्रश्न",
      signIn: "साइन इन", join: "आमंत्रण से जुड़ें", menu: "मुख्य" },
    hero: {
      title: "हर जवाब के पीछे क़ानून की एक धारा।",
      lead: (sections, acts) => `NyayMitra ${acts} अधिनियमों के ${sections} प्रावधानों में खोजता है, हिंदी, English या Hinglish में उत्तर देता है, और बताता है कि हर बात किस धारा से आई, क्या सत्यापित नहीं हो सका और अभी कौन-से तथ्य चाहिए।`,
      hint: "हर बिंदु किसी अधिनियम का एक प्रावधान (धारा, अनुच्छेद या नियम) है जिसमें NyayMitra खोजता है। घुमाने के लिए खींचें; शीर्षक पढ़ने के लिए किसी बिंदु पर ले जाएँ।",
      legend: "पुस्तकालय के अधिनियम",
      sectionsOf: (n) => `${n} प्रावधान`,
    },
    demo: {
      label: "शोध का उदाहरण",
      question: "Client ko 2 saal baad bina notice ke nikaal diya, Kanpur ki factory. Kya remedy hai?",
      stages: ["प्रश्न समझना", "अधिनियमों में खोज", "उद्धरणों की जाँच"],
      lawLabel: "लागू क़ानून",
      found: "स्रोत में मिला",
      flagged: "स्रोतों में नहीं, उद्धृत करने से पहले जाँचें",
      missingLabel: "अनुपलब्ध तथ्य",
      missing: ["निकाले जाने की तिथि", "कर्मकारों की संख्या", "मासिक वेतन"],
      replay: "फिर से चलाएँ",
    },
    product: {
      title: "पूरा मामला एक स्क्रीन पर",
      lead: "उत्तर सबसे पहले आता है। उसके साथ मामले के तथ्य, उपयोग किए गए स्रोत और मसौदा रहते हैं, ताकि बाद में कुछ जोड़ना न पड़े।",
      caption: "नमूना डेटा वाला उदाहरण मामला।",
      imageAlt: "NyayMitra की शोध स्क्रीन: बर्खास्तगी पर एक उत्तर, साथ में तथ्य-पत्र, नामित स्रोत और कानूनी नोटिस का मसौदा।",
      callouts: [
        { title: "तथ्य जो साथ चलते हैं", body: "हर संदेश तथ्य-पत्र को अपडेट करता है। सुधार पुराने तथ्य की जगह लेता है, और जो तथ्य आप बता चुके हैं वे अनुपलब्ध नहीं दिखते।" },
        { title: "नाम सहित स्रोत", body: "हर उत्तर उन अधिनियमों और धाराओं की सूची देता है जिनका उपयोग हुआ। जो प्रावधान या अधिनियम स्रोतों में नहीं है, वह लाल रंग में चिह्नित होता है।" },
        { title: "ईमानदार रिक्त स्थानों वाले मसौदे", body: "अज्ञात बातें रिक्त स्थान के रूप में रहती हैं। उन्हें भरें, समीक्षा के लिए भेजें, और स्वीकृत मसौदा Word या PDF में डाउनलोड करें।" },
      ],
    },
    statement: {
      line: "अगर NyayMitra को किसी बात के लिए धारा नहीं मिलती, तो वह अनुमान लगाने के बजाय यही बताता है।",
      imageAlt: "पुस्तकालय की अलमारी के शीशे के पीछे चमड़े की जिल्द वाली पुरानी किताबें।",
    },
    how: {
      title: "NyayMitra में एक मामला कैसे आगे बढ़ता है",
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
      imageAlt: "मेज़ पर खुली किताब और हथौड़ा।",
      items: [
        { title: "उद्धरण जाँच", body: "जो धाराएँ, अधिनियम और समय-सीमाएँ स्रोतों में नहीं मिलतीं, उन पर भरोसा करने से पहले उन्हें चिह्नित किया जाता है।" },
        { title: "निरस्त क़ानून चिह्नित", body: "निरस्त हो चुके स्रोत, जैसे IPC या औद्योगिक विवाद अधिनियम, अब लागू नहीं के रूप में चिह्नित होते हैं।" },
        { title: "कोई निर्णय नहीं", body: "यह किसी केस को मज़बूत या कमज़ोर नहीं कहता। यह अनुपलब्ध तथ्य, अनिश्चितताएँ और वकील के लिए प्रश्न बताता है।" },
        { title: "वरिष्ठ की स्वीकृति", body: "मसौदे समीक्षा कतार में रहते हैं। एसोसिएट अपना काम स्वयं स्वीकृत नहीं कर सकते।" },
        { title: "न्यूनतम मुवक्किल डेटा", body: "प्रश्न का पाठ सामान्यतः सहेजा नहीं जाता, प्रवेश केवल आमंत्रण से है, और लॉग तय समय पर हटाए जाते हैं।" },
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
        { q: "कौन-से क़ानून शामिल हैं?", a: "केंद्रीय क़ानून, जिनमें BNS, BNSS और BSA, परिसीमा अधिनियम, चारों श्रम संहिताएँ, उपभोक्ता संरक्षण, RTI, RERA, POSH, घरेलू हिंसा, दहेज प्रतिषेध, हिंदू विवाह और संरक्षकता, विधिक सेवाएँ व लोक अदालत, और संपत्ति अंतरण शामिल हैं। स्रोतों से बाहर की बात चिह्नित की जाती है।" },
        { q: "क्या यह केस लॉ उद्धृत करता है?", a: "अभी उत्तर क़ानून के मूल पाठ पर आधारित हैं। केस लॉ खोज को खोज-सहायक के रूप में जोड़ने की योजना है, और किसी निर्णय को उद्धृत करने से पहले उसे पढ़ना हमेशा ज़रूरी रहेगा।" },
        { q: "क्या मैं हिंदी में काम कर सकता हूँ?", a: "हाँ। हिंदी, English या Hinglish में पूछें। उत्तर आपकी भाषा में आते हैं, और मसौदे अंग्रेज़ी और हिंदी दोनों में मिलते हैं।" },
        { q: "मुवक्किल की जानकारी का क्या होता है?", a: "प्रवेश केवल फ़र्म के आमंत्रण से है। प्रश्न का पाठ तब तक सहेजा नहीं जाता जब तक आपकी फ़र्म इसे चालू न करे, लॉग तय अवधि के बाद हटते हैं, और मामलों व दस्तावेज़ों तक पहुँच का ऑडिट होता है।" },
      ],
    },
    cta: {
      title: "आपकी फ़र्म के लिए तैयार।",
      body: "प्रवेश आमंत्रण से होता है। अगर आपकी फ़र्म पहले से NyayMitra का उपयोग करती है, तो साइन इन करें या एडमिन से मिले कोड से जुड़ें। नई फ़र्मों को NyayMitra टीम जोड़ती है, जो पहला एडमिन आमंत्रण भेजती है।",
      imageAlt: "लकड़ी की मेज़ पर रखा हथौड़ा, पीछे लिखते हुए न्यायाधीश।",
    },
    footer: { note: "अधिवक्ताओं और विधि फ़र्मों के लिए। NyayMitra कानूनी शोध में सहायता करता है; यह वकील के विवेक का स्थान नहीं लेता।",
      caseLaw: "संबंधित निर्णय Indian Kanoon की केस-लॉ खोज से, केवल खोज के लिए, मिलते हैं।" },
  },
};

/** Image slots on the home page. Put the files in frontend/public/images/landing/ (see its README). */
export const LANDING_IMAGES = {
  product: "/images/landing/product-workspace.png",
  statement: "/images/landing/law-library.jpg",
  safeguards: "/images/landing/law-gavel-book.jpg",
  cta: "/images/landing/law-books.jpg",
};
