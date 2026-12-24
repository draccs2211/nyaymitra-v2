// Privacy Policy and Terms of Use: DRAFTS for lawyer review, not yet in effect.
// Every factual statement here must match the product (backend/config.py, database/models.py,
// maintenance.py, agents/research.py). Square brackets = details the owner or the lawyer must fill.
// "note" blocks are questions for the reviewing lawyer and are shown as such on the page.

export type Block = string | { list: string[] } | { note: string } | { table: Array<[string, string]> };
export type LegalSection = { id: string; heading: string; body: Block[] };
export type LegalDoc = { title: string; status: string; intro: string[]; sections: LegalSection[] };

const DRAFT_STATUS = "Draft prepared 2 December 2026 for lawyer review. Not yet in effect.";

export const PRIVACY: LegalDoc = {
  title: "Privacy Policy",
  status: DRAFT_STATUS,
  intro: [
    "NyayMitra is a legal research and drafting assistant for advocates and law firms in India. This policy explains what personal data the service handles, why, who else receives it, how long it is kept and how to exercise your rights under the Digital Personal Data Protection Act, 2023 (\"DPDP Act\").",
    "NyayMitra is provided by [Provider legal name], [registered address] (\"we\", \"us\").",
  ],
  sections: [
    {
      id: "roles",
      heading: "1. Who is responsible for which data",
      body: [
        "Matter data. When a law firm's advocates enter a client's matter (questions, facts, names, dates, notes, drafts), the firm decides why and how that data is processed. The firm is the Data Fiduciary for it, and we process it on the firm's behalf as its Data Processor, under our agreement with the firm. Clients of a firm should send requests about their data to the firm first; we help the firm answer them.",
        "Account data. For the accounts of people who use NyayMitra (name, email, role, activity), we decide how the data is processed to run and secure the service, and we are the Data Fiduciary for it.",
        { note: "Lawyer to confirm the lawful basis for the firm's processing of client data: consent (s.6), a legitimate use (s.7), or the exemption for processing necessary to enforce a legal right or claim (s.17(1)(a)). Also confirm the processor wording in the firm agreement (s.8(2))." },
      ],
    },
    {
      id: "collect",
      heading: "2. What we collect",
      body: [
        { list: [
          "Account data: name, email address, firm, role (associate, senior, admin), a password stored only as a bcrypt hash, whether the account is active, and invites sent to an email address.",
          "Matter data: questions asked, the \"Facts so far\" sheet built from those questions, case titles, notes and status, drafts and approved documents, and review decisions (who reviewed, when, approved or rejected).",
          "Case files: documents and photos an advocate uploads to a case (for example an FIR, a notice or an agreement), the text read from them, the advocate's corrections to that text, and a search index of it. Photos are stored without their metadata (such as the location where they were taken).",
          "Usage records for each question: date and time, language, legal area, response time, AI usage (tokens), whether it was flagged urgent, and a keyed hash (HMAC) of the question that lets repeated questions be counted without storing them. The question text itself is stored only if the firm switches on the setting that keeps it (off by default).",
          "Security (audit) records: sign-ins, invites, role changes, deactivations, review decisions and opening of cases and documents, with the account and IP address involved.",
          "In your browser: the sign-in token and the matter open on the research screen (last question, answer, draft and facts) are kept in session storage and are removed when you sign out or close the tab; your language choice (English or Hindi) is kept in local storage. We do not use advertising or analytics cookies.",
        ] },
      ],
    },
    {
      id: "use",
      heading: "3. How we use it",
      body: [
        { list: [
          "To answer research questions, keep the facts of a matter together, prepare drafts and run the firm's review and approval step.",
          "To keep the service secure: sign-in, firm-level access control, rate limits, the firm's daily AI usage limit, and investigation of misuse.",
          "To keep the service working and improve it, using usage records that do not contain question text unless the firm keeps it.",
        ] },
        "We do not sell personal data, show advertising, or use matter data to train AI models.",
      ],
    },
    {
      id: "providers",
      heading: "4. Service providers that receive data",
      body: [
        "To produce an answer, some data has to be sent to the services below. Each receives only what its task needs. Text is read from uploaded files on our own servers: the files and photos themselves are never sent to a provider.",
        { table: [
          ["OpenAI (AI language model)", "The question, the facts sheet and the legal text found for it, to write the answer, the facts sheet and any draft. When the question is asked in a case that has uploaded files: the passages of those files that relate to the question. When an advocate asks for facts or the sections listed in a file: the text of the pages they choose. When an advocate builds a case timeline: the case's facts sheet and the text of its uploaded files. When an advocate asks which Limitation Act Articles may apply: the proceeding they describe and the case's facts sheet and timeline. When an advocate checks a case for points where its sources differ: the case's facts sheet, the text of its uploaded files and the points already saved. When an advocate asks for an agreement review: the text of that file, then a summary of its terms with the legal text found for it. Servers outside India."],
          ["Cohere (search ranking), if enabled", "The question and passages of legal text, to rank the most relevant law. Servers outside India."],
          ["Indian Kanoon (case-law search), when enabled", "Legal search terms derived from the question (for example \"retrenchment compensation\"), or if there are none a short English restatement of the legal issue; never the question as typed. Used to find related judgments. Under its API terms Indian Kanoon keeps a record of each search (the search terms and our server's IP address) and shows it to us for the last 30 days."],
          ["LangSmith (diagnostics), off by default", "If switched on in production, only timings, errors and the order of steps; question and answer contents are hidden."],
          ["Your browser's speech service, only when an advocate presses \"Speak\"", "The audio of what is said, sent by the browser itself to turn it into text (Google in Chrome, Microsoft in Edge). NyayMitra receives only the text, which appears in the question box to be read and corrected; NyayMitra does not record or store the audio."],
          ["Google Fonts", "Your browser downloads the page fonts from Google, which sees your IP address."],
          ["[Hosting provider]", "All stored data, on servers in [location]."],
        ] },
        { note: "Speech input uses the browser's own speech recognition: check what Google (Chrome) and Microsoft (Edge) keep of the audio under their current terms, and whether the firm should tell advocates not to dictate client names." },
        { note: "Confirm the current API terms of OpenAI and Cohere (retention period, use for training, data location) and list them here. Under OpenAI's API terms at the time of writing, API data is not used for training by default and may be kept for up to 30 days for abuse monitoring; check before publishing." },
      ],
    },
    {
      id: "transfers",
      heading: "5. Transfers outside India",
      body: [
        "Some providers above process data outside India. The DPDP Act allows this except to countries the Central Government restricts by notification. We will stop or change any transfer that becomes restricted.",
      ],
    },
    {
      id: "retention",
      heading: "6. How long we keep data",
      body: [
        { table: [
          ["Working session (recent messages, the facts sheet and the latest drafts of the current matter)", "1 hour after the last question; facts saved to a case stay with the case"],
          ["Cached answers", "24 hours"],
          ["Usage records", "90 days"],
          ["Answers sent for review (the question, facts sheet, answer and draft of that run)", "90 days after the review was requested or decided; answers that need no review are not kept once they are shown"],
          ["Security (audit) records", "365 days"],
          ["Uploaded case files (the file, the text read from it, its search index and any saved agreement review)", "Until the advocate deletes them, and at most 90 days after the case is closed (reopening the case stops this clock). Facts, timeline events and quoted points where sources differ that the advocate added from a file stay with the case"],
          ["Cases, facts sheets, timelines, limitation deadlines, saved points where sources differ, documents and review records", "While the firm's account is active; deleted within [30] days after the firm asks or the account closes"],
          ["Accounts", "Until deactivated and removed at the firm's request; audit records about them follow the 365-day period"],
        ] },
        "Usage and audit records, and the files of cases closed longer than the period above, are removed by a daily deletion job. Encrypted backups of the database and the uploaded files are made daily and kept for 14 days, so data deleted from the service is gone from the backups at most 14 days later. [Confirm where the backup copies are stored.]",
      ],
    },
    {
      id: "security",
      heading: "7. How we protect it",
      body: [
        { list: [
          "Accounts are by invitation from the firm's administrator only.",
          "Passwords are stored as bcrypt hashes, never in plain text.",
          "Sign-ins expire after 8 hours. Signing out ends that sign-in at once; a role change or deactivation by the administrator ends all of that person's sign-ins.",
          "A case is visible only to the advocate who created it; reviews are visible only to reviewers in the same firm.",
          "Connections to the service use HTTPS only, and backups are encrypted. [Confirm at deployment whether the server's disk is encrypted.]",
          "Uploaded case files, their names and the text read from them are stored encrypted, with a key kept apart from the service's other secrets. Only the advocate who created the case can see them.",
          "Access to cases, documents and review decisions, and every upload, view, correction, download and deletion of a case file, is recorded in the audit log.",
        ] },
        "If a personal data breach happens, we will inform the affected firm without delay and help it notify the Data Protection Board of India and the people affected, as the DPDP Act and its Rules require.",
      ],
    },
    {
      id: "rights",
      heading: "8. Your rights",
      body: [
        "Under the DPDP Act you may ask for a summary of your personal data and how it is processed, ask for it to be corrected, completed, updated or erased, have a grievance addressed, and nominate a person to exercise these rights on your behalf in case of death or incapacity.",
        "Users of NyayMitra can contact us directly. Clients of a law firm should contact the firm; we will support it. We will respond within [period]. If you are not satisfied with the response, you may complain to the Data Protection Board of India.",
      ],
    },
    {
      id: "children",
      heading: "9. Children",
      body: [
        "NyayMitra is a professional tool for advocates and is not meant for use by children. A firm that enters a child's information in a matter is responsible for the consent or exemption the DPDP Act requires for that processing.",
      ],
    },
    {
      id: "changes",
      heading: "10. Changes to this policy",
      body: [
        "We will tell firm administrators about material changes at least [15] days before they take effect and show the date of the current version at the top of this page.",
      ],
    },
    {
      id: "contact",
      heading: "11. Contact and Grievance Officer",
      body: [
        "Grievance Officer: [name], [email], [postal address]. [Data Protection Officer, if required.]",
      ],
    },
  ],
};

export const TERMS: LegalDoc = {
  title: "Terms of Use",
  status: DRAFT_STATUS,
  intro: [
    "These terms apply to the use of NyayMitra, provided by [Provider legal name] (\"we\", \"us\"), by a subscribing law firm (\"the firm\") and the people the firm invites (\"users\"). By using NyayMitra, users accept these terms for themselves and on behalf of their firm. If the firm has signed a separate agreement with us, that agreement prevails where it differs.",
  ],
  sections: [
    {
      id: "service",
      heading: "1. The service",
      body: [
        "NyayMitra helps advocates research Indian law and prepare drafts. It answers questions in English, Hindi or Hinglish using a selected collection of statutes and notes, names the sources it was given, flags provisions and time periods it could not find in those sources, keeps the facts of a matter together, prepares drafts such as legal notices, and routes drafts to a senior colleague for approval.",
        "The collection covers a selected set of central Acts and some Uttar Pradesh materials. It is not a complete or official statement of Indian law, and it may not reflect the latest amendments.",
      ],
    },
    {
      id: "not-advice",
      heading: "2. Not legal advice; professional responsibility stays with the firm",
      body: [
        "Answers and drafts are research aids. They can be incomplete, out of date or wrong, even when sources are shown.",
        { list: [
          "Before relying on, filing or sending anything produced with NyayMitra, an advocate must check every provision, citation, time limit and fact against authoritative sources.",
          "NyayMitra does not say whether a case is strong or weak. It lists missing facts, uncertainties and questions for the advocate to decide.",
          "\"Approved\" means a reviewer in the firm approved the draft in NyayMitra. It is the firm's review, not ours.",
          "The firm and its advocates remain solely responsible for advice to clients and for their professional obligations, including those under the Advocates Act, 1961 and the Bar Council of India Rules.",
        ] },
      ],
    },
    {
      id: "accounts",
      heading: "3. Accounts",
      body: [
        { list: [
          "Accounts are created only from an invite sent by the firm's administrator. The administrator decides roles and deactivates accounts that should no longer have access.",
          "Each account is for one person. Keep your password confidential and tell your administrator and us at once about any unauthorised use.",
          "The firm is responsible for what happens under its users' accounts.",
        ] },
      ],
    },
    {
      id: "data",
      heading: "4. The firm's data and confidentiality",
      body: [
        "The firm owns the matter data it enters and the documents it produces. It gives us permission to process that data only to provide NyayMitra to the firm, as described in the Privacy Policy.",
        "The firm confirms it is allowed to enter its clients' information and should enter only what a question needs. The same applies to files it uploads: only documents it is entitled to use for the matter, and only those the matter needs. We keep matter data confidential, do not use it to train AI models, and share it only with the service providers named in the Privacy Policy.",
        "Text read from scans and photos can contain reading errors. The advocate checks it against the file before relying on it.",
        { note: "Lawyer to settle the confidentiality and professional-privilege wording, and whether a separate data processing agreement with each firm is needed." },
      ],
    },
    {
      id: "use",
      heading: "5. Acceptable use",
      body: [
        "Users must not:",
        { list: [
          "use NyayMitra for anything unlawful or to harass, defraud or mislead anyone;",
          "try to reach another firm's or another user's data, or test, bypass or attack the service's security;",
          "get around usage limits, share accounts, or access the service by automated scraping;",
          "present NyayMitra's output as an order, notice or statement of a court or public authority.",
        ] },
      ],
    },
    {
      id: "limits",
      heading: "6. Usage limits and availability",
      body: [
        "Each firm has a daily AI usage limit. When it is reached, new questions stop for the whole firm until it resets at 00:00 UTC (5:30 am IST).",
        "We work to keep NyayMitra available but do not promise uninterrupted service. Maintenance or provider outages can interrupt it; in rare cases a draft waiting for review may need to be generated again.",
        "[If offered as a pilot: features, limits and these terms may change during the pilot, with notice to firm administrators.]",
      ],
    },
    {
      id: "fees",
      heading: "7. Fees",
      body: ["[Fees, billing and taxes as set out in the firm's order form or agreement.]"],
    },
    {
      id: "ip",
      heading: "8. Intellectual property",
      body: [
        "We own the NyayMitra software and its design. Statutes and other public legal texts belong to the public domain or their owners. Document templates are starting points that the firm may adapt for its own work.",
      ],
    },
    {
      id: "third-party",
      heading: "9. Third-party sources",
      body: [
        "NyayMitra may show links to judgments or other material on third-party websites such as Indian Kanoon. We do not control those websites and are not responsible for their content.",
      ],
    },
    {
      id: "liability",
      heading: "10. Disclaimer and limitation of liability",
      body: [
        "NyayMitra is provided \"as is\". To the extent the law allows, we are not liable for indirect or consequential loss, for loss arising from reliance on output that was not verified as section 2 requires, or for more than [the fees the firm paid in the 12 months before the claim]. Nothing in these terms limits liability that cannot be limited by law.",
        { note: "Lawyer to set the liability cap and confirm enforceability." },
      ],
    },
    {
      id: "termination",
      heading: "11. Suspension and termination",
      body: [
        "We may suspend access to protect the service or other firms, or for a serious breach of these terms, and will tell the firm's administrator why. Either side may end the service as the firm's agreement provides. After termination the firm may ask for an export of its cases and documents within [30] days; the data is then deleted as the Privacy Policy describes.",
      ],
    },
    {
      id: "law",
      heading: "12. Governing law and disputes",
      body: [
        "These terms are governed by the laws of India. Courts at [city] have exclusive jurisdiction. [Optional: disputes go first to arbitration under the Arbitration and Conciliation Act, 1996, seated at [city].]",
      ],
    },
    {
      id: "changes",
      heading: "13. Changes",
      body: [
        "We will tell firm administrators about material changes at least [15] days before they take effect. Continuing to use NyayMitra after that date means accepting the new terms.",
      ],
    },
    {
      id: "contact",
      heading: "14. Contact",
      body: ["[Provider legal name], [email], [postal address]."],
    },
  ],
};

export const LEGAL_DOCS = { privacy: PRIVACY, terms: TERMS } as const;
