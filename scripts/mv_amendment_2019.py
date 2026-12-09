"""Apply the Motor Vehicles (Amendment) Act, 2019 (32 of 2019) to the India Code print of the
Motor Vehicles Act, 1988 (amendments to 2015) and write the corpus file.

NOT an official consolidation: every change is listed below with the 2019 section that makes it,
and each changed section ends with a note saying so. A lawyer must check the result.

Usage (from the repo root):
  python scripts/pdf_to_md.py <a1988-59.pdf> base.md --act "The Motor Vehicles Act, 1988" --domain general \
      --source-url https://www.indiacode.nic.in/bitstream/123456789/9460/1/a1988-59.pdf --date 1988-10-14
  set POPPLER_BIN to a poppler bin folder (pdftotext with -x/-y/-W/-H)
  python scripts/mv_amendment_2019.py base.md <Motor Vehicles (Amendment) Act, 2019.pdf> data/legal_corpus/motor_vehicles_1988.md

Safety rules the script enforces (it stops on the first failure):
  * text replaced or used as an anchor must occur exactly once in the section (or in the given context);
  * inserted text is cut from the Gazette's own text (`gz`), and replacement words written here must
    occur in the Gazette text, except edits marked `editorial` (omission marks, punctuation, notes).
"""
import io, os, re, subprocess, sys

GAZETTE = "the Motor Vehicles (Amendment) Act, 2019 (32 of 2019)"

SOFT = os.environ.get("MV_SOFT") == "1"        # debugging: list every failure, write nothing
FAILS = []


class Skip(Exception):
    pass


def fail(msg):
    if not SOFT:
        sys.exit(msg)
    FAILS.append(msg)
    raise Skip(msg)


def soft(fn):
    def run(*args, **kw):
        try:
            return fn(*args, **kw)
        except Skip:
            return None
    return run

# ── Gazette text ──────────────────────────────────────────────────────────────

def gazette_text(pdf):
    """Body column only (x 110-484 pt: the margin notes sit outside it), page headers removed."""
    exe = os.path.join(os.environ.get("POPPLER_BIN", ""), "pdftotext")
    out = []
    for page in range(1, 46):
        y, h = (560, 282) if page == 1 else (0, 842)      # page 1: below the masthead
        raw = subprocess.run([exe, "-enc", "UTF-8", "-nopgbrk", "-f", str(page), "-l", str(page),
                              "-x", "110", "-y", str(y), "-W", "374", "-H", str(h), pdf, "-"],
                             capture_output=True, check=True).stdout.decode("utf-8")
        for ln in raw.splitlines():
            s = ln.strip()
            if not s or re.fullmatch(r"\d{1,2}|\[PART II—|SEC\. 1\]|THE GAZETTE OF INDIA EXTRAORDINARY", s):
                continue
            out.append(s)
    # paragraphs: a new one at clause / proviso / explanation / section starts
    para = re.compile(r"^[‘“'\"]?(\(\w{1,6}\)|Provided|Explanation|\d{1,3}[A-Z]?\. )")
    text = ""
    for s in out:
        text += ("\n" if text and para.match(s) else " " if text else "") + s
    return text.replace("AuditorGeneral", "Auditor-General")       # hyphen lost in the PDF text layer


def flex(s):
    """Regex for s with any run of whitespace matching any whitespace."""
    return r"\s+".join(re.escape(p) for p in s.split())


def norm(s):
    return " ".join(s.split())


class Gz:
    def __init__(self, text):
        self.text = text
        self.flat = norm(text)

    def has(self, s):
        return norm(s) in self.flat

    def cut(self, start, end):
        """Gazette text from `start` through `end` (both exact words of the Gazette)."""
        starts = [m for m in re.finditer(flex(start), self.text)]
        if len(starts) != 1:
            return soft(fail)(f"gz start found {len(starts)}x: {start!r}") or "?"
        m = starts[0]
        e = re.compile(flex(end)).search(self.text, m.start())
        if not e:
            return soft(fail)(f"gz end not found after start: {end!r}") or "?"
        return self.text[m.start():e.end()]

# ── Act text ─────────────────────────────────────────────────────────────────

class Act:
    def __init__(self, md):
        head, body = re.match(r"(?s)^(---\n.*?\n---\n)(.*)$", md).groups()
        self.head = head
        self.secs = []                                   # [number, title, body]
        for part in re.split(r"(?m)^(?=## Section )", body):
            m = re.match(r"## Section (\S+) — (.*)\n", part)
            if m:
                self.secs.append([m.group(1), m.group(2), part[m.end():].strip("\n")])
        self.notes = {}                                  # number -> {kind, sections, extra}

    def idx(self, n):
        for i, s in enumerate(self.secs):
            if s[0] == n:
                return i
        fail(f"no section {n}")

    def body(self, n):
        return self.secs[self.idx(n)][2]

    def set(self, n, body):
        self.secs[self.idx(n)][2] = body

    def mark(self, n, amd, kind="amended", extra=""):
        note = self.notes.setdefault(n, {"kind": kind, "amd": [], "extra": []})
        if kind != "amended":
            note["kind"] = kind
        if amd not in note["amd"]:
            note["amd"].append(amd)
        if extra:
            note["extra"].append(extra)


def find_once(text, s, where):
    found = list(re.finditer(flex(s), text))
    if len(found) != 1:
        fail(f"{where}: found {len(found)}x: {s!r}")
    return found[0]


class Amend:
    def __init__(self, act, gz):
        self.act, self.gz = act, gz

    def _check_new(self, new, editorial, where):
        if not editorial and new.strip() and not self.gz.has(new):
            fail(f"{where}: new text not in the Gazette: {new!r}")

    def sub(self, n, amd, old, new, within=None, editorial=False):
        """Replace `old` by `new` in section n (in the paragraph part from `within` on, when given)."""
        where = f"s.{n} (2019 s.{amd})"
        self._check_new(new, editorial, where)
        body = self.act.body(n)
        lo, hi = 0, len(body)
        if within:                                   # from that context to the end of its paragraph
            w = find_once(body, within, where + " within")
            lo = w.start()
            hi = body.find("\n\n", w.end())
            hi = len(body) if hi < 0 else hi
        m = find_once(body[lo:hi], old, where)
        self.act.set(n, body[:lo + m.start()] + new + body[lo + m.end():])
        self.act.mark(n, amd)

    def span(self, n, amd, start, end, new, editorial=False):
        """Replace the text from `start` through the first `end` after it."""
        where = f"s.{n} (2019 s.{amd})"
        self._check_new(new, editorial, where)
        body = self.act.body(n)
        m = find_once(body, start, where + " start")
        e = re.compile(flex(end)).search(body, m.start())
        if not e:
            fail(f"{where}: end not found: {end!r}")
        self.act.set(n, body[:m.start()] + new + body[e.end():])
        self.act.mark(n, amd)

    def after(self, n, amd, anchor, new, sep="\n", editorial=False):
        where = f"s.{n} (2019 s.{amd})"
        self._check_new(new, editorial, where)
        body = self.act.body(n)
        m = find_once(body, anchor, where + " anchor")
        self.act.set(n, body[:m.end()] + sep + new + body[m.end():])
        self.act.mark(n, amd)

    def append(self, n, amd, new):
        self._check_new(new, False, f"s.{n} (2019 s.{amd})")
        self.act.set(n, self.act.body(n).rstrip() + "\n" + new)
        self.act.mark(n, amd)

    def replace_section(self, n, amd, new_body, title=None):
        i = self.act.idx(n)
        if title:
            self._title(title, n)
            self.act.secs[i][1] = title
        self.act.secs[i][2] = new_body
        self.act.mark(n, amd, "substituted")

    def insert_section(self, after_n, n, amd, title, body, title_checked=True):
        if title_checked:
            self._title(title, n)
        i = self.act.idx(after_n)
        self.act.secs.insert(i + 1, [n, title, body])
        self.act.mark(n, amd, "inserted")

    def omit_section(self, n, amd, how):
        self.act.set(n, f"[{how}]")
        self.act.mark(n, amd, "omitted")

    def _title(self, title, n):
        if not RAW_HAS(title):
            fail(f"title of s.{n} not in the Gazette: {title!r}")


for _name in ("sub", "span", "after", "append", "replace_section", "insert_section", "omit_section"):
    setattr(Amend, _name, soft(getattr(Amend, _name)))

RAW = ""


def RAW_HAS(s):
    return norm(s).rstrip(".") in RAW


def strip_quotes(s):
    """Gazette quotes inserted text: ‘…’; / “…”. / '…'. — drop the outer quote marks."""
    s = s.strip()
    s = re.sub(r"^[‘“'\"]", "", s)
    s = re.sub(r"[’”'\"][.;]*$", "", s)
    return s


def section_body(gz_text, num):
    """`gz_text` starts with '<num>. ' (a new section quoted in the Gazette): return the body."""
    s = strip_quotes(gz_text)
    if not s.startswith(f"{num}. "):
        sys.exit(f"new s.{num} does not start with its number: {s[:40]!r}")
    return s[len(num) + 2:].strip()

# ── the amendments ────────────────────────────────────────────────────────────

def apply(a: Amend, g: Gz):
    q = lambda start, end: strip_quotes(g.cut(start, end))

    # s.2 Definitions
    a.sub("2", 2, "(1) “area”, in relation to any provision of this Act, means such area as the State Government may, "
          "having regard to the requirements of that provision, specify by notification in the Official Gazette;",
          q("(1) “adapted vehicle” means", "specify by notification in the Official Gazette;"))
    a.after("2", 2, "in accordance with the provisions of Chapter IV;",
            q("(4A) “community service” means", "for an offence committed under this Act;"), sep="\n\n")
    a.after("2", 2, "acts as a steersman of the drawn vehicle;",
            q("(9A) “driver refresher training course”", "sub-section (2A) of section 19;"), sep="\n\n")
    a.after("2", 2, "in respect of the hire of a contract carriage;",
            q("(12A) “golden hour” means", "providing prompt medical care;"), sep="\n\n")
    a.span("2", 2, "(18) “invalid carriage” means", "used solely by or for such a person;", "(18) * * * * *",
           editorial=True)
    a.sub("2", 2, "invalid carriage", "adapted vehicle", within="other than a motor cycle, invalid carriage, light motor vehicle")
    a.sub("2", 2, "invalid carriage", "adapted vehicle", within="road-roller, tractor, motor cycle or invalid carriage")
    a.after("2", 2, "between one terminus and another;",
            q("(38A) “scheme” means", "framed under this Act;"), sep="\n\n")
    a.sub("2", 2, "rests.", "rests or moves.", within="(49) “weight” means", editorial=True)  # 2019 s.2(x): after "rests" insert "or moves"
    # (42A) goes after clause (42) (State transport undertaking), which ends with its Explanation
    a.after("2", 2, "carrying passengers or goods or both by road for hire or reward;",
            q("(42A) “testing agency” means", "under section 110B;"), sep="\n\n")

    # s.2B new
    a.insert_section("2A", "2B", 3, "Promotion of innovation",
                     q("Notwithstanding anything contained in this Act and subject to such conditions as may be "
                       "prescribed by the Central Government, in order to promote", "the provisions of this Act."))

    # s.8 learner's licence
    a.sub("8", 4, "the licensing authority having jurisdiction in the area", "any of the licensing authority in the State")
    a.sub("8", 4, "and with such fee", "with such fee and submit in such manner, including electronic means")
    a.sub("8", 4, "(3) Every application under", "(3) Every application to drive a transport vehicle made under",
          editorial=True)   # 2019 s.4(iii)(a): after “application” insert “to drive a transport vehicle made”
    a.span("8", 4, "appoint for this purpose:", "vehicle other than a transport vehicle.]", "appoint for this purpose.",
           editorial=True)   # s.4(iii)(b): the proviso omitted
    a.sub("8", 4, "invalid carriage", "adapted vehicle", within="Provided that a learner’s licence limited to driving")
    a.sub("8", 4, "passes to the satisfaction of the licensing authority such test", "satisfies such conditions")
    a.after("8", 4, "inability to apply to the appropriate licensing authority.",
            q("Provided further that a licencing authority may issue a learner’s licence in electronic form",
              "verify the identity of the applicant in such manner as may be prescribed by the Central Government."))

    # s.9 driving licence
    a.sub("9", 5, "the licensing authority having jurisdiction in the area", "any licensing authority in the State")
    a.span("9", 5, "Provided further that where the application is for a driving licence to drive a motor vehicle",
           "recognised in this behalf bythe State Government.]",
           q("Provided further that a driving licence for driving an adapted vehicle", "fit to drive such motor vehicle."))
    a.sub("9", 5, "such minimum educational qualification as may be prescribed by the Central Government and ", "",
          editorial=True)
    a.sub("9", 5, "last such test.]", "last such test and such applicant shall be required to complete a remedial "
          "driver training course from any school or establishment under section 12.]", editorial=True)

    a.sub("10", 6, "(c) invalid carriage;", "(c) adapted vehicle;", editorial=True)

    a.sub("11", 7, "the licensing authority having jurisdiction in the area", "any licensing authority in the State")
    a.after("11", 7, "desires to be added to his licence.",
            q("Provided that the licensing authority may, before issuing the license\nverify", "prescribed by the\nCentral Government."))

    a.after("12", 8, "till the disposal of such application by the licensing authority.",
            q("(5) Notwithstanding anything contained in any other provision, where any school",
              "for the regulation of such schools or establishments."))

    # s.14 currency of licences
    a.sub("14", 9, "be effective for a period of three years:", "be effective for a period of five years:",
          editorial=True)
    a.span("14", 9, "be effective for a period of one year and renewal thereof", "prescribed syllabus; and;]",
           "be effective for a period of three years and renewal thereof shall be subject to such conditions as "
           "the Central Government may prescribe; and", editorial=True)
    a.span("14", 9, "(b) in the case of any other licence,", "for a period of five years from the date of such issue or renewal:]",
           q("(b) in the case of any other licence, subject to such conditions as the\nCentral Government may prescribe",
             "be effective for a period of five years\nfrom the date of such issue or renewal."))
    a.span("14", 9, "Provided that every driving licence shall, notwithstanding its expiry",
           "for a period of thirty days from such expiry.", "", editorial=True)

    # s.15 renewal
    a.sub("15", 10, "more than thirty days", "either one year prior to date of its expiry or within one year",
          within="Provided that in any case where the application for the renewal")
    a.sub("15", 10, "thirty days", "one year", within="(3) Where an application for the renewal")
    a.sub("15", 10, "thirty days", "one year", within="(4) Where an application for the renewal")
    a.sub("15", 10, "five years after the driving licence has ceased to be effective, the licensing authority may",
          "one year after the driving licence has ceased to be effective, the licensing authority shall")

    # s.19 disqualification
    a.after("19", 11, "(ii) revoke any such licence.",
            q("(1A) Where a licence has been forwarded to the licensing authority",
              "in such manner as may be prescribed by the Central Government.”;").rstrip("”;"))
    a.span("19", 11, "Provided that where the driving licence of a person authorises him",
           "return the same to the holder.",
           q("Provided that the driving licence shall be returned to the holder at", "the driver refresher training course."))
    a.sub("19", 11, "Where an order under sub-section (1) is made",
          "Where an order under sub-section (1) or sub-section (1A) is made", editorial=True)
    a.after("19", 11, "the driver refresher training course.",
            q("(2A) The licence holder whose licence has been suspended", "prescribed by the Central Government.”;").rstrip("”;"))
    a.sub("19", 11, "aggrieved by an order made by a licensing authority under sub-section (1) may",
          "aggrieved by an order made by a licensing authority under sub-section (1) or sub-section (1A) may",
          editorial=True)

    a.insert_section("25", "25A", 12, "National Register of Driving Licences",
                     section_body(g.cut("25A. (1) The Central Government shall maintain a National Register",
                                        "update their records in such manner as may be prescribed by the Central Government."), "25A"))
    a.replace_section("26", 13, section_body(g.cut("26. Each State Government shall maintain, in such form",
                                                   "(f) such other particulars as the Central Government may prescribe."), "26"),
                      title="Maintenance of State Registers of Driving Licences")

    # s.27 Central rules
    a.after("27", 14, "(d) providing for the particulars for the test referred to in sub-section (5) of section 8;",
            q("(da) the form and manner in which a licensing authority may issue", "(6) of section 8;\n(db)").rsplit("\n", 1)[0]
            + "\n" + q("(db) the manner in which a licensing authority may verify the identity", "sub-section (6) of section 8;”;").rstrip("”;"))
    a.after("27", 14, "(j) providing for the conditions subject to which section 9 shall apply to an application made under section 11;",
            q("(ja) the curriculum of training modules", "the third proviso to sub-section (2) of section 11;”;").rstrip("”;"))
    a.after("27", 14, "(n) specifying the acts for the purposes of clause (f) of sub-section (1) of section 19;",
            q("(na) the manner of placing in the public domain", "as referred to in sub-section (2B) of section 19;”;").rstrip("”;"))
    a.after("27", 14, "(o) specifying the offences under this Act for the purposes of sub-section (2) of section 24;",
            q("(oa) all or any of the matters referred to in section 25A;", "(oa) all or any of the matters referred to in section 25A;"))
    a.sub("27", 14, "referred to in sub-section (1) of section 26;", "referred to in section 26;", editorial=True)

    a.span("28", 15, "(j) the manner in which the State Register of Driving Licences", "26;", "(j) * * * * *",
           editorial=True)

    a.sub("40", 16, "a registering authority", "any registering authority in the State")

    # s.41 registration
    a.after("41", 17, "deemed to be the owner of the motor vehicle for the purposes of this Act.",
            q("Provided further that in the case of a new motor vehicle, the application\nfor registration in the State",
              "the same State in which the dealer is\nsituated."))
    a.sub("41", 17, "to the owner of a motor vehicle registered by it a certificate of registration",
          "a certificate of registration in the name of the owner")
    a.after("41", 17, "in such manner as may be prescribed by the Central Government.",
            q("Provided that in case of a new motor vehicle, the application for the\nregistration of which",
              "in such form and manner as may prescribed by\nthe Central Government."),
            ) if False else None
    a.after("41", 17, "in such form and in such manner as may be prescribed by the Central Government.",
            q("Provided that in case of a new motor vehicle, the application for the\nregistration of which",
              "in such form and manner as may prescribed by\nthe Central Government."))
    a.sub("41", 17, "in respect of a motor vehicle, other than a transport vehicle, shall",
          "in respect of a motor vehicle, shall", editorial=True)
    a.sub("41", 17, "date of issue of such certificate", "date of issue of such certificate or for such period as may "
          "be prescribed by the Central Government", editorial=True)
    a.sub("41", 17, "owner of a motor vehicle, other than a transport vehicle, for the renewal",
          "owner of a motor vehicle, for the renewal", editorial=True)
    a.sub("41", 17, "for a period of five years", "for such period, as may be prescribed by the Central Government")
    a.after("41", 17, "if it is not the original registering authority.",
            q("Provided that the Central Government may prescribe different period\nof renewal",
              "for different types of motor vehicles."))
    a.span("41", 17, "(11) If the owner fails to make an application under sub-section (1)",
           "making an application under sub-section (1) or sub-section (8).",
           "(11) * * * * *\n(12) * * * * *\n(13) * * * * *", editorial=True)

    a.replace_section("43", 18, section_body(g.cut("43. Notwithstanding anything contained in section 40, the owner",
                                                   "in such manner as may be prescribed by the State\nGovernment."), "43"),
                      title="Temporary Registration")
    a.replace_section("44", 19, section_body(g.cut("44. (1) Subject to such terms and conditions as may be prescribed by the\nCentral Government in this behalf",
                                                   "before a registering\nauthority."), "44"),
                      title="Production of vehicle at the time of registration")

    a.sub("49", 20, "registering authority, to that other registering authority",
          "State, to any registering authority in that State")
    a.after("49", 20, "in order that the new address may be entered therein.",
            q("(1A) The intimation under sub-section (1) may be sent", "in such manner as may be\nprescribed by the Central Government."))
    a.sub("49", 20, "one hundred rupees", "five hundred rupees")

    # s.52 alteration
    a.sub("52", 21, "Provided further that the Central Government may prescribe specifications, conditions for approval, "
          "retrofitment and other related matters for such conversion kits:",
          q("Provided further that the Central Government may prescribe\nspecifications, conditions for approval, retrofitment and other related matters\nfor the alteration",
            "for the purposes of such\nalteration or retrofitment."))
    a.after("52", 21, "for any specific purpose.",
            q("(1A) A manufacturer of a motor vehicle shall on the direction issued by", "specified by\nthe Central Government."))
    a.span("52", 21, "(2) Notwithstanding anything contained in sub-section (1), a State Government",
           "without the approval of registering authority.",
           q("(2) Notwithstanding anything contained in sub-section (1), any person\nmay",
             "as may be\nprescribed by the Central Government."))
    a.sub("52", 21, " or by reason of replacement of its engine without such approval under sub-section (2)", "",
          editorial=True)

    a.after("55", 22, "and for reasons to be recorded in writing cancel the registration.",
            q("(5A) If any registering authority or other prescribed authority has reason", "section 40 and section 41."))

    # s.56 fitness
    a.after("56", 23, "its reasons in writing for such refusal.",
            q("Provided further that no certificate of fitness shall be granted to a vehicle", "tested at an automated testing station."))
    a.span("56", 23, "(2) The “authorised testing station” referred to in sub-section (1) means a vehicle service",
           "regulation and control of such stations or garages.",
           q("(2) The “authorised testing station” referred to in sub-section (1) means\nany facility",
             "recognition, regulation and control of\nsuch stations."))
    a.span("56", 23, "1[Provided that no such cancellation shall be made by the prescribed authority unless such prescribed",
           "having such qualifications.]",
           q("Provided that no such cancellation shall be made by the prescribed\nauthority unless,—",
             "in the alternative by the prescribed authority."))
    a.after("56", 23, "valid throughout India.",
            q("(6) All transport vehicles with a valid certificate of fitness", "may be extended to non-transport vehicles."))

    a.after("59", 24, "issued under sub-section (1).",
            q("(4) The Central Government may, having regard to the public safety,\nconvenience, protection of the environment",
              "exceeded their life."))

    a.insert_section("62", "62A", 25, "Prohibition of registration and issuance of certificate of fitness to oversized vehicles",
                     section_body(g.cut("62A. (1) No registering authority shall register any motor vehicle",
                                        "any rule made under\nsection 110."), "62A"))
    a.insert_section("62A", "62B", 25, "National Register of Motor Vehicles",
                     section_body(g.cut("62B. (1) The Central Government shall maintain a National Register of Motor",
                                        "the\nrules made by the Central Government thereunder."), "62B"))
    a.replace_section("63", 26, section_body(g.cut("63. Each State Government shall maintain in such form as may be prescribed by",
                                                   "(e) such other particulars as may be prescribed by the Central Government."), "63"),
                      title="Maintenance of State Registers of motor vehicles")

    # s.64 Central rules
    for anchor, start, end in [
            ("in which the registration mark, the letters and figures and other particulars referred to in sub-section (6) of section 41 shall be displayed and shown;",
             "(da) providing for the period of validity", "under sub-section (7) of section 41;"),
            ("it shall contain under sub-section (8) of section 41;", "(ea) the period of renewal of certificate of registration",
             "under sub-section (10) of section 41;"),
            ("the particulars and information it shall contain and the fee to be charged;", "(fa) the issue of temporary certificate of registration",
             "under sub-section (1) of section 44;"),
            ("and the documents to be submitted along with the application;", "(ja) the form and manner for the electronic submission",
             "under sub-section (1A) of section 49;"),
            ("the form in which the application under sub-section (2) or sub-section (3) of section 51 shall be made;",
             "(la) specifications, conditions for approval, retrofitment and other related\nmatters",
             "into an adapted\nvehicle under sub-section (2) of section 52;"),
            ("the period for which the certificate of fitness granted or renewed under section 56 shall be effective;",
             "(na) the distinguishing mark to be carried on the body of transport vehicles",
             "their life under sub-section (4) of section 59;"),
            ("and the refund of such fees.", "(oa) all or any of the matters under sub-section (1) of section 62B;",
             "sub-section (1) and sub-section (2) of\nsection 63;")]:
        a.after("64", 27, anchor, q(start, end))

    a.sub("65", 28, "certificate of registration and marks;",
          "certificate of registration and marks under the proviso to section 43;", editorial=True)
    a.sub("65", 28, "(o) the manner in which the State Register of Motor Vehicles shall be maintained under section 63;",
          "(o) * * * * *", editorial=True)

    a.after("66", 29, "in connection with a trade or business carried on by him.",
            q("Provided also that where a transport vehicle has been issued any permit", "at the discretion\nof the vehicle owner."))
    a.after("66", 29, "(p) to any transport vehicle while proceeding empty to any place for purpose of repair.",
            q("(q) to any transport vehicle having been issued a licence under a scheme", "or by the State\nGovernment."))

    a.insert_section("66", "66A", 30, "National Transportation Policy",
                     section_body(g.cut("66A. The Central Government may develop a National Transportation Policy",
                                        "(xi) address any other matter deemed relevant by the Central Government."), "66A"))
    a.insert_section("66A", "66B", 30, "No bar against permit holders to apply and hold licences under schemes",
                     section_body(g.cut("66B. No person who holds the permit issued under this Act shall—",
                                        "under any scheme made under this Act."), "66B"))

    # s.67
    a.span("67", 31, "(1) A State Government, having regard to", "an opportunity of being heard.",
           q("(1) A State Government, having regard to—", "prevention of\novercrowding and road safety."))
    a.append("67", 31, q("Provided that the State Government may subject to such conditions as\nit may deem fit",
                         "relax all or any of the provisions made under this\nChapter."))
    a.append("67", 31, q("(3) Notwithstanding anything contained in this Act, the State Government\nmay, by notification",
                         "suspension, cancellation or modification of such licence."))

    a.after("72", 32, "(xxiv) any other conditions which may be prescribed.",
            q("Provided that the Regional Transport Authority may waive any such condition\nfor a stage carriage permit",
              "operating in a rural area, as it deems fit."))
    a.after("74", 33, "(xiii) any other conditions which may be prescribed.",
            q("Provided that the Regional Transport Authority may in the interests of\nlast mile connectivity",
              "as may be specified by the Central Government."))
    a.after("74", 33, "(vi) ex-servicemen.", "(vii) self-help groups.", sep=" ")

    a.insert_section("88", "88A", 34, "Power of Central Government to make schemes for national, multimodal and inter-State transport of passengers and goods",
                     section_body(g.cut("88A. (1) Notwithstanding anything contained in this Act, the Central\nGovernment may",
                                        "under this sub-section, the schemes made under sub-section (1) shall prevail."), "88A"))

    a.sub("92", 35, "stage carriage or contract carriage, in respect of which a permit",
          "transport vehicle, in respect of which a permit or licence")

    a.act.secs[a.act.idx("93")][1] = "Agent or canvasser or aggregator to obtain licence"
    a.act.mark("93", 36)
    a.after("93", 36, "carried by goods carriages,\nunless", "", sep="") if False else None
    a.sub("93", 36, "distributing goods carried by goods carriages,\nunless",
          "distributing goods carried by goods carriages,\n(iii) as an aggregator,\nunless", editorial=True)
    a.after("93", 36, "subject to such conditions as may be prescribed by the State Government.",
            q("Provided that while issuing the licence to an aggregator the State\nGovernment",
              "and the rules and\nregulations made thereunder."))

    a.sub("94", 37, "grant of a permit under this Act", "grant of a permit or licence issued under any scheme under this Act",
          editorial=True)
    a.sub("94", 37, "with regard to the grant of a permit,", "with regard to the grant of a permit or licence issued under any scheme,",
          editorial=True)

    a.after("96", 38, "returns to be furnished by the owners of transport vehicles; and",
            q("(xxxiia) framing of schemes under sub-section (3) of section 67;",
              "competitive fares and prevention of overcrowding;"))

    a.sub("110", 39, "standards of the components", "standards of the components, including software,", editorial=True)
    a.sub("110", 39, "in particular circumstances.", "in particular circumstances and such rules may lay down the procedure "
          "for investigation, the officers empowered to conduct such investigations, the procedure for hearing of such "
          "matters and the penalties to be levied thereunder.", editorial=True)
    a.after("110", 39, "and such rules may lay down the procedure for investigation, the officers empowered to conduct "
            "such investigations, the procedure for hearing of such matters and the penalties to be levied thereunder.",
            q("(2A) Persons empowered under sub-section (2) to conduct investigations",
              "(c) receiving evidence on affidavit; and\n(d) any other matter as may be prescribed.”.\n40.").split("”.")[0])

    a.insert_section("110", "110A", 40, "Recall of motor vehicles",
                     section_body(g.cut("110A. (1) The Central Government may, by order, direct a manufacturer to recall",
                                        "driver or occupants\nof such motor vehicle or to other road users."), "110A"))
    a.insert_section("110A", "110B", 40, "Type-approval certificate and testing agencies",
                     section_body(g.cut("110B. (1) No motor vehicle, including a trailer or semi-trailer",
                                        "accreditation and registration to be cancelled."), "110B"),
                     title_checked=False)       # margin note reads 'Typeapproval' (hyphen lost at the line break)

    a.sub("114", 41, "authorized in this behalf by the State Government",
          "or any other person authorised in this behalf by the State Government")

    a.after("116", 42, "designate certain roads as main roads for the purposes of the driving regulations made by the Central Government.",
            q("(1A) Notwithstanding anything contained in sub-section (1), the National\nHighways",
              "the said\nState Government shall provide such assistance."))
    a.sub("116", 42, "(3) Except as provided by sub-section (1),", "(3) Except as provided by sub-section (1) or sub-section (1A),",
          editorial=True)

    a.append("117", 43, q("Provided that the State Government or the authorised authority shall, give",
                          "may also determine\nsuch places."))

    a.replace_section("129", 44, section_body(g.cut("129. Every person, above four years of age",
                                                    "other fastenings provided on the headgear."), "129"))

    a.insert_section("134", "134A", 45, "Protection of Good Samaritans",
                     section_body(g.cut("134A. (1) A Good Samaritan shall not be liable",
                                        "transports such\nvictim to the hospital."), "134A"))

    a.sub("135", 46, "(c) traffic aid posts on highways; and", "(c) traffic aid posts on highways;", editorial=True)
    a.sub("135", 46, "(d) truck parking complexes along highways.", "(d) truck parking complexes along highways; and\n"
          + q("(e) any other amenities in the interests of the safety", "the convenience\nof the public."), editorial=True)
    a.append("135", 46, q("(3) The Central Government may, by notification in the Official Gazette,\nmake one or more schemes",
                          "analysis of road accidents."))

    a.insert_section("136", "136A", 47, "Electronic monitoring and enforcement of road safety",
                     section_body(g.cut("136A. (1) The State Government shall ensure electronic monitoring",
                                        "of a person authorised by the State Government."), "136A"))

    a.after("137", 48, "such signals under section 121;",
            q("(aa) providing for the standards of protective headgear", "riding under section 129;"))
    a.after("137", 48, "may be produced to the police officer under section 130.",
            q("(c) providing for limits of urban city by the State Governments", "sub-section (2) of section 136A."))

    a.after("138", 49, "other than the matters specified in section 137.",
            q("(1A) The State Government may, in the interest of road safety, make rules for",
              "consultation with the National Highways Authority of India."))

    # Chapter X omitted (ss.140-144)
    for n in ["140", "141", "142", "143", "144"]:
        a.omit_section(n, 50, f"Omitted: Chapter X (sections 140 to 144) was omitted by {GAZETTE}, s. 50.")

    # Chapter XI substituted (new ss.145-164D)
    chap = g.cut("145. In this Chapter,—", "which provision is to be made by rules.”.\n52.")
    chap = chap.rsplit("\n52.", 1)[0]
    chap = re.sub(r"”\.$", "", chap.strip())
    new11 = {}
    starts = list(re.finditer(r"(?m)^(1[4-6]\d[A-D]?)\. ", chap))
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(chap)
        new11[m.group(1)] = chap[m.end():end].strip()
    titles11 = {
        "145": "Definitions", "146": "Necessity for insurance against third party risks",
        "147": "Requirement of policies and limits of liability",
        "148": "Validity of policies of insurance issued in reciprocating countries",
        "149": "Settlement by insurance company and procedure therefor",
        "150": "Duty of insurers to satisfy judgments and awards against persons insured in respect of third party risks",
        "151": "Rights of third party against insurers on insolvency of insured",
        "152": "Duty to give information as to insurance", "153": "Settlement between insurers and insured persons",
        "154": "Saving in respect of sections 151, 152 and 153", "155": "Effect of death on certain causes of action",
        "156": "Effect of certificate of insurance", "157": "Transfer of certificate of insurance",
        "158": "Production of certain certificates, licence and permit in certain cases",
        "159": "Information to be given regarding accident",
        "160": "Duty to furnish particulars of vehicle involved in accident",
        "161": "Special provisions as to compensation in case of hit and run motor accident",
        "162": "Scheme for golden hour", "163": "Refund in certain cases of compensation paid under section 161",
        "164": "Payment of compensation in case of death or grevious hurt, etc",
        "164A": "Scheme for interim relief for claimants", "164B": "Motor Vehicle Accident Fund",
        "164C": "Power of Central Government to make rules", "164D": "Power of State Government to make rules"}
    if sorted(new11) != sorted(titles11):
        sys.exit(f"new Chapter XI sections: {sorted(new11)}")
    prev = "144"
    for n in ["145", "146", "147", "148", "149", "150", "151", "152", "153", "154", "155", "156", "157", "158",
              "159", "160", "161", "162", "163", "164", "164A", "164B", "164C", "164D"]:
        if n in [s[0] for s in a.act.secs]:
            a.replace_section(n, 51, new11[n], title=titles11[n])
        else:
            a.insert_section(prev, n, 51, titles11[n], new11[n])
        prev = n
    for n in ["163A", "163B"]:
        a.omit_section(n, 51, f"Not in force: Chapter XI was substituted by {GAZETTE}, s. 51, and the new "
                              f"Chapter has no section {n}.")

    # Claims Tribunals
    a.sub("165", 52, "section 1401[and section 163A]", "section 164", editorial=True)
    a.after("166", 53, "shall be impleaded as respondents to the application.",
            q("Provided further that where a person accepts compensation under\nsection 164",
              "his\nclaims petition before the Claims Tribunal shall lapse."))
    a.span("166", 53, "Provided that where no claim for compensation under section 140 is made",
           "immediately before the signature of the applicant.]", "", editorial=True)
    a.span("166", 53, "2*  *  *", "*  *", q("(3) No application for compensation shall be entertained unless it is\nmade",
                                           "within six months of the occurrence of the accident."))
    a.sub("166", 53, "sub-section (6) of section 158", "section 159")
    a.append("166", 53, q("(5) Notwithstanding anything in this Act or any other law for the time\nbeing in force, the right",
                          "any nexus with the injury or not."))

    a.sub("168", 54, "subject to the provisions of section 162", "subject to the provisions of section 163", editorial=True)
    a.span("168", 54, "as the case may be:\nProvided that where such application makes a claim", "the provisions of Chapter X.",
           "as the case may be.", editorial=True)
    a.append("169", 55, q("(4) For the purpose of enforcement of its award, the Claims Tribunal shall also",
                          "such court in a civil suit."))
    a.sub("170", 56, "sub-section (2) of section 149", "sub-section (2) of section 150", editorial=True)
    a.sub("173", 57, "less than ten thousand rupees", "less than one lakh rupees", editorial=True)

    # Offences and penalties
    a.sub("177", 58, "one hundred rupees", "five hundred rupees")
    a.sub("177", 58, "three hundred rupees", "one thousand and five hundred rupees")
    a.insert_section("177", "177A", 59, "Penalty for contravention of regulations under section 118",
                     section_body(g.cut("177A. Whoever contravenes the regulations made under section 118",
                                        "may extend\nto one thousand rupees."), "177A"))
    a.sub("178", 60, "two hundred rupees", "five hundred rupees", within="(b) in any other case")
    a.sub("179", 61, "five hundred rupees", "two thousand rupees", within="(1) Whoever wilfully disobeys")
    a.sub("179", 61, "five hundred rupees", "two thousand rupees", within="(2) Whoever, being required")
    a.sub("180", 62, "which may extend to one thousand rupees", "of five thousand rupees")
    a.sub("181", 63, "which may extend to five hundred rupees", "of five thousand rupees")
    a.sub("182", 64, "which may extend to five hundred rupees", "of ten thousand rupees")
    a.sub("182", 64, "one hundred rupees", "ten thousand rupees")
    a.replace_section("182A", 65, section_body(g.cut("182A. (1) Whoever, being a manufacturer, importer or dealer",
                                                     "five thousand rupees per\nsuch alteration or with both."), "182A"),
                      title="Punishment for offences relating to construction, maintenance, sale and alteration of motor vehicles and components")
    a.insert_section("182A", "182B", 65, "Punishment for contravention of section 62A",
                     section_body(g.cut("182B.Whoever contravenes the provisions of section 62A",
                                        "but may extend to ten\nthousand rupees."), "182B").lstrip("B.").strip()
                     if False else strip_quotes(g.cut("Whoever contravenes the provisions of section 62A",
                                                      "but may extend to ten\nthousand rupees.")))

    a.sub("183", 66, "Whoever, drives a motor vehicle in contravention of the speed limits referred to in section 112 shall",
          "Whoever drives or causes any person who is employed by him or subjects someone under his control to drive "
          "a motor vehicle in contravention of the speed limits referred to in section 112 shall", editorial=True)
    a.span("183", 66, "with fine which may extend to four hundred rupees", "with fine which may extend to one thousand rupees.",
           q("in the following manner, namely:—\n(i) where such motor vehicle is a light motor vehicle",
             "as per the provisions of the sub-section (4) of section 206."))
    a.span("183", 66, "(2) Whoever, causes any person who is employed by him", "with fine which may extend to five hundred rupees.",
           "(2) * * * * *", editorial=True)
    a.sub("183", 66, "mechanical device", "mechanical or electronic device", editorial=True)
    a.sub("183", 66, "punishable under sub- section (2).", "punishable under sub-section (1).", editorial=True)

    a.sub("184", 67, "dangerous to the public,", "dangerous to the public or which causes a sense of alarm or distress "
          "to the occupants of the vehicle, other road users, and persons near roads,", editorial=True)
    a.sub("184", 67, "which may extend to six months, or with fine which may extend to one thousand rupees",
          "which may extend to one year but shall not be less than six months or with fine which shall not be less "
          "than one thousand rupees but may extend to five thousand rupees, or with both")
    a.sub("184", 67, "which may extend to two thousand rupees", "of ten thousand rupees")
    a.append("184", 67, q("Explanation.—For the purpose of this section,—\n(a) jumping a red light;",
                          "shall amount to driving in such manner which is dangerous to the public."))

    a.sub("185", 68, "breath analyser, or]", "breath analyser, or in any other test including a laboratory test, or]",
          editorial=True)
    a.sub("185", 68, "which may extend to two thousand rupees", "of ten thousand rupees")
    a.sub("185", 68, "if committed within three years of the commission of the previous similar offence, ", "",
          editorial=True)
    a.sub("185", 68, "which may extend to three thousand rupees", "of fifteen thousand rupees")
    a.span("185", 68, "Explanation.—For the purposes of this section, the drug or drugs specified",
           "incapable of exercising proper control over a motor vehicle.",
           q("Explanation.—For the purposes of this section, the expression “drug”\nmeans",
             "section 2 of the Narcotic Drugs and Psychotropic Substances Act, 1985."))

    a.sub("186", 69, "two hundred rupees", "one thousand rupees")
    a.sub("186", 69, "five hundred rupees", "two thousand rupees")

    a.sub("187", 70, "clause (c) of sub-section (1) of section 132", "clause (a) of sub-section (1) of section 132",
          editorial=True)
    a.sub("187", 70, "which may extend to six months, or with fine which may extend to one thousand rupees",
          "which may extend to one year, or with fine of ten thousand rupees", editorial=True)
    a.sub("187", 70, "which may extend to three months, or with fine which may extend to five hundred rupees",
          "which may extend to six months, or with fine of five thousand rupees", editorial=True)

    a.sub("189", 71, "which may extend to six months, or with fine which may extend to five hundred rupees, or with both.",
          "which may extend to three months, or with fine of five thousand rupees, or with both, and for a subsequent "
          "offence shall be punishable with imprisonment for a term which may extend to one year, or with fine of "
          "ten thousand rupees; or with both.", editorial=True)
    a.act.mark("189", 71, extra="The 2015 print reads “six months” where the 2019 Act replaces the words “one month” "
               "by “three months”; the 2019 wording is used here, so check the term against the official text.")

    a.sub("190", 72, "which may extend to two hundred and fifty rupees", "of one thousand five hundred rupees")
    a.sub("190", 72, "with fine which may extend to one thousand rupees, or with both.",
          "with fine of five thousand rupees, or with both and for a subsequent offence shall be punishable with "
          "imprisonment for a term which may extend to six months, or with a fine of ten thousand rupees for bodily "
          "injury or damage to property.", editorial=True)
    a.sub("190", 72, "a fine of one thousand rupees", "imprisonment for a term which may extend to three months, or with "
          "fine which may extend to ten thousand rupees or with both and he shall be disqualified for holding licence "
          "for a period of three months")
    a.sub("190", 72, "a fine of two thousand rupees", "imprisonment for a term which may extend to six months, or with fine "
          "which may extend to ten thousand rupees or with both")
    a.sub("190", 72, "which may extend to three thousand rupees", "with a fine of ten thousand rupees and he shall be "
          "disqualified for holding licence for a period of three months")
    a.sub("190", 72, "which may extend to five thousand rupees", "of twenty thousand rupees")

    a.omit_section("191", 73, f"Omitted by {GAZETTE}, s. 73.")
    a.append("192", 74, q("Explanation.—Use of a motor vehicle in contravention of the provisions of\nsection 56",
                          "in the same manner as provided in sub-section (1)."))

    a.sub("192A", 75, "for the first offence with a fine which may extend to five thousand rupees but shall not be less than two thousand rupees",
          "for the first offence with imprisonment for a term which may extend to six months and a fine of ten thousand rupees",
          editorial=True)
    a.sub("192A", 75, "but shall not be less than three months or with fine which may extend to ten thousand rupees but shall not be less than five thousand rupees",
          "but shall not be less than six months or with fine of ten thousand rupees", editorial=True)
    a.insert_section("192A", "192B", 76, "Offences relating to registration",
                     section_body(g.cut("192B. (1) Whoever, being the owner of a motor vehicle, fails to make",
                                        "or two-third the lifetime tax of the motor vehicle, whichever is higher.”."), "192B"))

    a.act.secs[a.act.idx("193")][1] = "Punishment of agents, canvassers and aggregators without proper authority"
    a.sub("193", 77, "Whoever engages himself as an agent or canvasser", "(1) Whoever engages himself as an agent or canvasser",
          editorial=True)
    a.sub("193", 77, "which may extend to one thousand rupees", "of one thousand rupees")
    a.sub("193", 77, "which may extend to two thousand rupees", "of two thousand rupees")
    a.append("193", 77, q("(2) Whoever engages himself as an aggregator in contravention of",
                          "punishable with fine of five thousand rupees."))

    a.sub("194", 78, "with minimum fine of two thousand rupees and an additional amount of one thousand rupees per tonne of excess load",
          "with fine of twenty thousand rupees and an additional amount of two thousand rupees per tonne of excess load",
          editorial=True)
    a.after("194", 78, "charges for off-loading of the excess load.]",
            q("Provided that such motor vehicle shall not be allowed to move\nbefore such excess load is removed",
              "by the person in control of such motor vehicle."))
    a.after("194", 78, "by the person in control of such motor vehicle.",
            q("(1A) Whoever drives a motor vehicle or causes or allows a motor vehicle\nto be driven when",
              "allowing the\ncarriage of a particular load."))
    a.sub("194", 78, "which may extend to three thousand rupees", "of forty thousand rupees")

    new194 = strip_quotes(g.cut("194A. Whoever drives a transport vehicle or causes", "offence with a fine of two thousand rupees."))
    parts = list(re.finditer(r"(?m)^(194[A-F])\.\s?", new194))
    titles194 = {"194A": "Carriage of excess passengers", "194B": "Use of safety belts and the seating of children",
                 "194C": "Penalty for violation of safety measures for motor cycle drivers and pillion riders",
                 "194D": "Penalty for not wearing protective headgear",
                 "194E": "Failure to allow free passage to emergency vehicles", "194F": "Use of horns and silence zones"}
    prev = "194"
    for i, m in enumerate(parts):
        end = parts[i + 1].start() if i + 1 < len(parts) else len(new194)
        a.insert_section(prev, m.group(1), 79, titles194[m.group(1)], new194[m.end():end].strip())
        prev = m.group(1)
    if prev != "194F":
        sys.exit("ss.194A-194F not all found")

    a.omit_section("195", 80, f"Omitted by {GAZETTE}, s. 80.")

    a.sub("196", 81, "shall be punishable with imprisonment which may extend to three months, or with fine which may extend to one thousand rupees, or with both.",
          "shall be punishable for the first offence with imprisonment which may extend to three months, or with fine "
          "of two thousand rupees, or with both, and for a subsequent offence shall be punishable with imprisonment "
          "for a term which may extend to three months, or with fine of four thousand rupees, or with both.",
          editorial=True)
    a.sub("197", 82, "which may extend to five hundred rupees", "of five thousand rupees", within="(1) Whoever takes and drives away")
    a.sub("197", 82, "which may extend to five hundred rupees", "of five thousand rupees", within="(2) Whoever, unlawfully by force")
    a.sub("198", 83, "with fine which may extend to one hundred rupees", "with fine of one thousand rupees")
    a.insert_section("198", "198A", 84, "Failure to comply with standards for road design, construction and maintenance",
                     section_body(g.cut("198A. (1) Any designated authority, contractor, consultant",
                                        "design, construction and maintenance of a stretch of road."), "198A"))
    a.insert_section("199", "199A", 85, "Offences by juveniles",
                     section_body(g.cut("199A. (1) Where an offence under this Act has been committed by a juvenile,\nthe guardian",
                                        "custodial sentence may be modified as per the provisions of the Juvenile Justice\nAct, 2000."), "199A"))
    a.insert_section("199A", "199B", 85, "Revision of fines",
                     section_body(g.cut("199B. The fines as provided in this Act shall be increased",
                                        "as may be notified by the Central Government."), "199B"))

    a.span("200", 86, "punishable under section 177, section 178, section 179, section 180, section",
           "section 196 or section 198",
           strip_quotes(g.cut("punishable under section 177,\nsection 178, section 179, section 180, section 181, section 182, sub-section (1) or\nsub-section (3)",
                              "section 196, section 198,")))
    a.after("200", 86, "specify in this behalf.",
            q("Provided that the State Government may, in addition to such\namount", "a period of community service."))
    a.append("200", 86, q("Provided that notwithstanding compounding under this section, such\noffence",
                          "community service, if applicable."))

    a.sub("201", 87, "keeps a disabled vehicle", "keeps a vehicle", editorial=True)
    a.sub("201", 87, "fifty rupees per hour", "five hundred rupees")
    a.sub("201", 87, "a Government agency, towing charges", "an agency authorised by the Central Government or State Government, removal charges")
    a.sub("201", 87, "Penalties or towing charges", "Penalties or removal charges", editorial=True)
    a.append("201", 87, q("(3) sub-section (1) shall not apply where the motor vehicle has suffered",
                          "and is in the process of being removed."))
    a.append("201", 87, q("Explanation.—For the purposes of this section, “removal charges”\nincludes",
                          "related to storage of such motor vehicle."))

    a.append("206", 88, q("(4) A police officer or other person authorised in this behalf by the State\nGovernment shall",
                          "until the licence has been returned to him."))

    new210 = g.cut("210A. Subject to conditions made by the Central Government", "matter which is, or may be, prescribed by the State Government.")
    parts = list(re.finditer(r"(?m)^[“]?(210[A-D])\. ", new210))
    titles210 = {"210A": "Power of State Government to increase penalties",
                 "210B": "Penalty for offence committed by an enforcing authority",
                 "210C": "Power of Central Government to make rules", "210D": "Power of State Government to make rules"}
    prev = "210"
    for i, m in enumerate(parts):
        end = parts[i + 1].start() if i + 1 < len(parts) else len(new210)
        a.insert_section(prev, m.group(1), 89, titles210[m.group(1)], new210[m.end():end].strip())
        prev = m.group(1)
    if prev != "210D":
        sys.exit("ss.210A-210D not all found")

    a.insert_section("211", "211A", 90, "Use of electronic forms and documents",
                     section_body(g.cut("211A. (1) Where any provision of this Act or the rules and regulations made",
                                        "issue of any electronic document under clause (a)."), "211A"))

    a.sub("212", 91, "the proviso to sub-section (1) of section 112,", "the proviso to sub-section (1) of section 112, section 118,",
          editorial=True)
    a.sub("212", 91, "1[sub-section (4) of section 163A]", "sub-section (4) of section 163A, section 164, section 177A",
          editorial=True)
    a.append("212", 91, q("(5) Every notification issued by the State Government under\nsection 210A",
                          "previously done under that notification."))

    new215 = g.cut("215A. Notwithstanding anything contained in this Act,—", "provision is to be made by rules by the State Government.")
    parts = list(re.finditer(r"(?m)^[“]?(215[A-D])\. ?", new215))
    titles215 = {"215A": "Power of Central Government and State Government to delegate",
                 "215B": "National Road Safety Board", "215C": "Power of Central Government to make rules",
                 "215D": "Power of State Government to make rules"}
    prev = "215"
    for i, m in enumerate(parts):
        end = parts[i + 1].start() if i + 1 < len(parts) else len(new215)
        a.insert_section(prev, m.group(1), 92, titles215[m.group(1)], new215[m.end():end].strip(),
                         title_checked=m.group(1) != "215B")     # margin note misspells 'Baord'
        prev = m.group(1)
    if prev != "215D":
        sys.exit("ss.215A-215D not all found")


def main(base_md, gazette_pdf, out):
    global RAW
    gz = Gz(gazette_text(gazette_pdf))
    exe = os.path.join(os.environ.get("POPPLER_BIN", ""), "pdftotext")
    RAW = norm(subprocess.run([exe, "-enc", "UTF-8", gazette_pdf, "-"], capture_output=True, check=True)
               .stdout.decode("utf-8"))
    act = Act(io.open(base_md, encoding="utf-8").read())
    # the print's schedules: the First (traffic-sign pictures) is left out; the Second was omitted
    # by the 2019 Act, s.93
    i = act.idx("217A")
    act.secs[i][2] = re.split(r"\n1\[THE FIRST SCHEDULE\]", act.secs[i][2])[0].strip()
    apply(Amend(act, gz), gz)
    if SOFT:
        print("\n".join(FAILS) or "no failures")
        return

    for n, note in act.notes.items():
        i = act.idx(n)
        verb = {"amended": "Amended", "substituted": "Substituted", "inserted": "Inserted",
                "omitted": "Omitted"}[note["kind"]]
        secs = ", ".join(f"s. {x}" for x in sorted(note["amd"]))
        text = (f"[{verb} by {GAZETTE}, {secs} (Gazette of India, 9 August 2019); applied by NyayMitra, not an "
                f"official consolidated text; the date this change came into force is not shown.")
        text += "".join(" " + e for e in note["extra"]) + "]"
        if note["kind"] == "omitted":
            continue                              # the stub already says it
        act.secs[i][2] = act.secs[i][2].rstrip() + "\n\n" + text

    head = act.head.replace(
        "source_name: India Code (official text)",
        "source_name: India Code print of the Motor Vehicles Act, 1988 (amendments to 2015) with "
        f"{GAZETTE} applied by NyayMitra from the Gazette of India of 9 August 2019 "
        "(scripts/mv_amendment_2019.py); not an official consolidated text; commencement of each 2019 change and "
        "later amendments not checked; First Schedule (traffic sign pictures) left out")
    head = head.replace("date: 1988-10-14", "date: 2019-08-09")
    body = "\n\n".join(f"## Section {n} — {t}\n{b}" for n, t, b in act.secs)
    io.open(out, "w", encoding="utf-8", newline="\n").write(head + "\n" + body + "\n")
    print(f"{len(act.secs)} sections, {len(act.notes)} touched by the 2019 Act -> {out}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
