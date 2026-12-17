"""Reads inspection CERTIFICATES inside a PDF (Wellserve ERP vendor portal).

For every page that is a certificate it reads, by itself (the vendor types nothing):
    Date of inspection | Due date | Description of Tool | Identification/Serial Number | Description of Inspection | Result
(+ Report No, for reference).  One page = one tool.  Anything it cannot read is left empty and the row is marked "needs review";
nothing is ever guessed.

Dates inside the certificates are DD-MM-YYYY (checked on OGTC report 2405007: 06-10-2026 -> due 05-04-2027, and calibration 10-06-2026 -> due 09-12-2026).

It also reads the tool CONDITION from the "Comments & Summary" box (e.g. "FOUND OK AT THE TIME OF INSPECTION", "SAFE TO USE", or "CRACK FOUND ON BODY"):
tool_status = OK | DAMAGED | empty (could not be understood -> needs review).  A FAIL in the Result column also makes the tool DAMAGED.  When in doubt it never says OK.

Pure Python + pypdf. Used by vendor_server.py; the Delivery Ticket will call latest_for_serials().
"""
import calendar, datetime, re

# ------------------------------------------------------------------ table (created automatically by vendor_server.init_db)
DDL_ITEMS = [
 """CREATE TABLE IF NOT EXISTS inspection_items (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, file_id BIGINT NOT NULL REFERENCES inspection_files(id),
    page_no INTEGER NOT NULL, report_no TEXT, inspection_date DATE, due_date DATE, tool_description TEXT, serial_number TEXT, serial_key TEXT,
    matched_asset TEXT, inspection_description TEXT, result TEXT, result_raw TEXT, review_notes TEXT NOT NULL DEFAULT '', tool_status TEXT, comments TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
 "ALTER TABLE inspection_items ADD COLUMN IF NOT EXISTS tool_status TEXT",      # for the table created by the previous version
 "ALTER TABLE inspection_items ADD COLUMN IF NOT EXISTS comments TEXT",            # NULL = row was read before comments were supported -> 'reparse' fills it
 "CREATE INDEX IF NOT EXISTS idx_inspection_items_file ON inspection_items (file_id)",
 "CREATE INDEX IF NOT EXISTS idx_inspection_items_serial ON inspection_items (serial_key)",
 "CREATE INDEX IF NOT EXISTS idx_inspection_items_asset ON inspection_items (matched_asset)",
]

# ------------------------------------------------------------------ reading the PDF
def read_layout_texts(path):
    """Text of every page with the table rows kept on one line (label ... value). Falls back to plain text on very old pypdf."""
    from pypdf import PdfReader
    r = PdfReader(path)
    if r.is_encrypted: raise ValueError("password protected PDF")
    out = []
    for p in r.pages:
        try: t = p.extract_text(extraction_mode="layout") or ""
        except TypeError: t = p.extract_text() or ""
        except Exception: t = ""
        out.append(t)
    return out

LABELS = {   # label cell -> field.  Only used to find where a value starts and ends.
    "report_no": r"report\s*no\.?",
    "inspection_date": r"d\w{1,2}e\s+of\s+inspection|inspection\s+date",       # also matches the typo "Dae of Inspection" printed on OGTC certificates
    "due_date": r"due\s+date|next\s+(?:inspection\s+)?due(?:\s+date)?|re-?inspection\s+due(?:\s+date)?|valid\s+(?:until|till)",
    "client": r"client", "rig": r"rig\s*no\.?", "standard": r"inspection\s+standard", "location": r"location", "job": r"job\s*(?:number|no\.?)",
    "tool_description": r"description\s+of\s+tool|tool\s+description",
    "serial": r"identification\s*/?\s*serial(?:\s*(?:number|no\.?))?",
    "inspection_performed": r"inspection\s+performed",
}
LABEL_RX = {k: re.compile(v, re.I) for k, v in LABELS.items()}
RESULT_WORDS = r"NOT\s+OK|OK|PASS(?:ED)?|FAIL(?:ED)?|ACCEPT(?:ED)?|REJECT(?:ED)?|DAMAGED?|CRACKED?|WORN|BENT|BROKEN|UNSAFE|NOT\s+SAFE|NOT\s+ACCEPTABLE|UNACCEPTABLE|CONDEMNED|REPAIR(?:\s+REQUIRED)?|N/?A"
RESULT_AT_END = re.compile(r"^(?P<desc>.*?)\s{2,}(?P<res>%s)\s*$" % RESULT_WORDS, re.I)
RESULT_ONLY = re.compile(r"^(?:%s)$" % RESULT_WORDS, re.I)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

def skey(s): return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())

def parse_date(s):
    """DD-MM-YYYY (also DD/MM/YY, YYYY-MM-DD, 6 Oct 2026). None if it is not a real date."""
    s = (s or "").strip()
    try:
        m = re.search(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)", s)
        if m: return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.search(r"(?<!\d)(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?!\d)", s)
        if m:
            y = int(m.group(3)); y += 2000 if y < 100 else 0
            return datetime.date(y, int(m.group(2)), int(m.group(1)))
        m = re.search(r"(?<!\d)(\d{1,2})[\s-]+([A-Za-z]{3,9})[\s,.-]+(\d{4})(?!\d)", s)
        if m and m.group(2)[:3].lower() in MONTHS: return datetime.date(int(m.group(3)), MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
    except ValueError: pass
    return None

def norm_result(raw):
    r = re.sub(r"\s+", " ", (raw or "").strip().upper())
    if r in ("OK", "PASS", "PASSED", "ACCEPT", "ACCEPTED"): return "PASS"
    if r in ("NOT OK", "FAIL", "FAILED", "REJECT", "REJECTED", "DAMAGE", "DAMAGED", "CRACK", "CRACKED", "WORN", "BENT", "BROKEN", "UNSAFE", "NOT SAFE", "NOT ACCEPTABLE", "UNACCEPTABLE", "CONDEMNED", "REPAIR", "REPAIR REQUIRED"): return "FAIL"
    return None

# ------------------------------------------------------------------ tool condition (Comments & Summary)
_STRONG_BAD = re.compile(r"\b(?:NOT\s+SAFE|UNSAFE|DO\s+NOT\s+USE|NOT\s+OK|NOT\s+ACCEPTABLE|UNACCEPTABLE|NOT\s+FIT|UNFIT|OUT\s+OF\s+SERVICE|REJECT\w*|CONDEMN\w*|SCRAP\w*|FAIL\w*|NOT\s+SATISFACTORY|UNSATISFACTORY)\b")
_DAMAGE = r"(?:DAMAG\w*|CRACK\w*|DEFECT\w*|INDICATIONS?|FLAWS?|DISCONTINUIT\w*|WORN|BENT|BROKEN|DEFORM\w*|DISTORT\w*|CORROD\w*|CORROSION|PITTING|PITTED|WASH\s*-?OUT|WASHED|GALL\w*|LEAK\w*|CHIPPED|ELONGAT\w*|EXCESSIVE\s+WEAR|REPAIR\w*|REPLAC\w*|MISSING)"
_NEGATED = re.compile(r"(?:\bNO\b|\bNOT\b|\bWITHOUT\b|\bFREE\s+(?:FROM|OF)\b|\bNIL\b|\bNONE\b)(?:\s+(?:ANY|VISIBLE|OBVIOUS|MAJOR|MINOR|SIGNIFICANT|RELEVANT|LINEAR|FURTHER|SURFACE|SIGN|SIGNS|OF)){0,3}\s+" + _DAMAGE + r"\b(?:\s*(?:,|/|&|\bOR\b|\bAND\b)\s*(?:ANY\s+)?" + _DAMAGE + r"\b)*")      # 'NO CRACKS OR DEFECTS' is one negation
_DAMAGE_RX = re.compile(r"\b" + _DAMAGE + r"\b")
_GOOD = re.compile(r"\b(?:FOUND\s+OK|OK|SATISFACTORY|SAFE\s+TO\s+USE|SAFE\s+FOR\s+USE|FIT\s+FOR\s+(?:INTENDED\s+)?USE|FIT\s+TO\s+USE|FREE\s+(?:FROM|OF)|ACCEPTABLE|ACCEPTED|PASSED?|GOOD\s+CONDITION|SERVICEABLE|NO\s+DEFECTS?|NO\s+DAMAGE|NO\s+INDICATIONS?)\b")

def classify_condition(text):
    """Comments & Summary text -> 'OK' | 'DAMAGED' | None.  Damage wins over OK; negations ('NO CRACKS', 'FREE FROM DAMAGE') do not count as damage."""
    t = re.sub(r"\s+", " ", (text or "").upper()).strip()
    if not t: return None
    if _STRONG_BAD.search(t): return "DAMAGED"
    rest = _NEGATED.sub(" ", t)
    if _DAMAGE_RX.search(rest): return "DAMAGED"
    return "OK" if (_GOOD.search(rest) or rest != t) else None     # 'NO RELEVANT INDICATIONS' / 'NO VISIBLE DAMAGE' say the tool is fine

def read_comments(lines):
    """Text of the 'Comments & Summary' box: from its heading to the 'I certify ...' paragraph (that paragraph is printed on every certificate and is not a finding)."""
    start = next((i for i, ln in enumerate(lines) if any(re.fullmatch(r"(?:comments?\s*(?:&|and)?\s*summary|comments?|remarks?|summary)", c.strip().rstrip(":"), re.I) for c in _cells(ln))), None)
    if start is None: return ""
    out = []
    for ln in lines[start + 1:]:
        s = ln.strip()
        if re.match(r"(I\s+certify|This\s+inspection|Inspected\s+by|Traceability|Name\b|Qualification\b)", s, re.I): break
        if s: out.append(re.sub(r"\s+", " ", s))
    return " ".join(out)

def _field_of(cell):
    c = cell.strip().rstrip(":").strip()
    for k, rx in LABEL_RX.items():
        if rx.fullmatch(c): return k
    return None

def _cells(line): return [c for c in re.split(r"\s{2,}", line.strip()) if c]

# ------------------------------------------------------------------ second certificate layout (PTIS): "label  value" cells, no inspection table
LV_LABELS = {
    "serial": r"material\s*/\s*item\s+serial\s*(?:no|number)?", "tool": r"material\s*/\s*item\s+type\s+and\s+description",
    "date": r"date\s+of\s+inspection", "valid": r"validity\s+of\s+inspection", "cert": r"cert(?:ificate)?\.?\s*no", "type": r"type\s+of\s+inspection",
    "area": r"area\s+of\s+inspection", "results": r"results?", "comments": r"recommendation\s*/\s*comments?",
    # labels that only mark where another value ends (calibration dates etc. must never be read as the inspection dates)
    "_other": r"customer|project|rig\s*&\s*well\s*no|w\.?o\.?\s*no|location|item\s+location|standard\s*/\s*specification|part\s*no|date\s+of\s+work|serial\s*no|calib\w*\s+certificate\s+no|calib\w*\s+date|calib\w*\s+due\s+date|lifting\s+capacity|pole\s+spacing|method|magnetization\s+unit|inspected\s+by",
}
LV_RX = {k: re.compile(v, re.I) for k, v in LV_LABELS.items()}
LV_DETECT = re.compile(r"material\s*/\s*item\s+serial|validity\s+of\s+inspection", re.I)

def _lv_field(cell):
    c = re.sub(r"\s+", " ", cell.strip()).rstrip(":. ").strip()
    for k, rx in LV_RX.items():
        if rx.fullmatch(c): return k
    return None

def parse_page_lv(text):
    """PTIS-style certificate page -> same dict as parse_page. Nothing is guessed; whatever is not read goes to 'review'."""
    lines = re.sub(r"[\ue000-\uf8ff]", " ", text or "").splitlines()
    f = {}; last = None
    for ln in lines:
        cells = _cells(ln); first_label = None
        for i, c in enumerate(cells):
            k = _lv_field(c)
            if not k: continue
            first_label = first_label or k
            vals = []
            for v in cells[i + 1:]:
                if _lv_field(v): break
                vals.append(v)
            if k != "_other" and k not in f: f[k] = " ".join(vals).strip()
            last = k if (k in ("results", "comments") and k in f and i == 0) else last
        if not first_label and last and cells and not re.match(r"(inspected\s+by|this\s+field\s+report)", ln.strip(), re.I):
            f[last] = (f[last] + " " + " ".join(cells)).strip()      # a Results / Comments text that runs over several lines
        elif first_label and first_label not in ("results", "comments"): last = None
    d, due = parse_date(f.get("date")), parse_date(f.get("valid"))
    serial = (f.get("serial") or "").strip(); tool = (f.get("tool") or "").strip()
    comments = " ".join(x for x in [f.get("results"), f.get("comments")] if x).strip()
    cond = classify_condition(comments)
    result = "FAIL" if cond == "DAMAGED" else ("PASS" if cond == "OK" else None)
    desc = " | ".join(re.sub(r"\s+", " ", x).strip() for x in [f.get("type"), f.get("area")] if x and x.strip())
    review = []
    if not serial: review.append("serial number not read")
    if not tool: review.append("tool description not read")
    if not d: review.append("inspection date not read")
    if not due: review.append("due date not read")
    elif d and due <= d: review.append("due date is not after inspection date")
    if not comments: review.append("results / comments not read")
    elif cond is None: review.append("results / comments not understood - check the tool condition")
    return {"report_no": (f.get("cert") or "").strip(), "inspection_date": d, "due_date": due, "tool_description": tool, "serial": serial, "serial_key": skey(serial),
            "inspection_description": desc, "result": result, "result_raw": (f.get("results") or "")[:200], "comments": comments, "tool_status": cond, "review": review}

def parse_page(text):
    """One page -> dict, or None if the page is not a certificate (no tool / serial label)."""
    if LV_DETECT.search(text or ""): return parse_page_lv(text)
    lines = re.sub(r"[\ue000-\uf8ff]", " ", text or "").splitlines()      # tick-mark glyphs (private-use characters) are not text
    cut = next((i for i, ln in enumerate(lines) if any(re.fullmatch(r"description\s+of\s+inspection", c.strip(), re.I) for c in _cells(ln))), None)
    head = lines[:cut] if cut is not None else lines          # header fields are above the inspection table; the calibration table below has its own 'Serial Number'
    f = {}
    for ln in head:
        cells = _cells(ln)
        for i, c in enumerate(cells):
            k = _field_of(c)
            if not k or k in f: continue
            vals = []
            for v in cells[i + 1:]:
                if _field_of(v): break
                vals.append(v)
            f[k] = " ".join(vals).strip()
    flat = re.sub(r"\s+", " ", " ".join(head))
    DATE_RX = r"(\d{1,2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]{3,9}[\s,.-]+\d{4})"
    if not parse_date(f.get("inspection_date")):
        m = re.search(r"(?:D\w{1,2}E\s+OF\s+INSPECTION|INSPECTION\s+DATE)\s*[:\-]?\s*" + DATE_RX, flat, re.I)
        if m: f["inspection_date"] = m.group(1)
    if not parse_date(f.get("due_date")):
        m = re.search(r"(?:DUE\s+DATE|NEXT\s+(?:INSPECTION\s+)?DUE(?:\s+DATE)?|VALID\s+(?:UNTIL|TILL))\s*[:\-]?\s*" + DATE_RX, flat, re.I)
        if m: f["due_date"] = m.group(1)
    if not f.get("serial"):
        m = re.search(r"IDENTIFICATION\s*/?\s*SERIAL\s*(?:NUMBER|NO\.?)?\s*[:\-]\s*(\S+(?: (?!(?:COMMENTS?|DESCRIPTION|RESULT|PICTURE|INSPECTION|CLIENT|REPORT|DUE|DATE|RIG|LOCATION|JOB|VISUAL|MAGNETIC|DYE)\b)\S+)?)", flat, re.I)
        if m: f["serial"] = m.group(1)
    if not f.get("tool_description"):
        m = re.search(r"DESCRIPTION\s+OF\s+TOOL\s*[:\-]\s*(.+?)(?= IDENTIFICATION| DESCRIPTION OF INSPECTION|$)", flat, re.I)
        if m: f["tool_description"] = m.group(1)
    is_cert = (f.get("serial") or f.get("tool_description") or f.get("report_no") or parse_date(f.get("inspection_date"))
               or re.search(r"INSPECTION\s+(?:CERTIFICATE|REPORT)", re.sub(r"\s+", " ", text or ""), re.I))
    if not is_cert: return None
    rows = []
    if cut is not None:
        pend = []
        for ln in lines[cut + 1:]:
            s = ln.strip()
            if not s: continue
            if re.match(r"(picture|comments\b)", s, re.I): break
            if re.fullmatch(r"(?:(?:VI|DPI|MPI)\s*)+", s): continue
            m = RESULT_AT_END.match(s)
            if m:
                if m.group("desc").strip(): pend.append(m.group("desc").strip())
                rows.append((" ".join(pend), m.group("res").strip())); pend = []
            elif RESULT_ONLY.match(s): rows.append((" ".join(pend), s)); pend = []
            else: pend.append(s)
        if pend: rows.append((" ".join(pend), ""))
    results = [norm_result(r[1]) for r in rows]
    result = "FAIL" if "FAIL" in results else ("PASS" if results and all(r == "PASS" for r in results) else None)
    d, due = parse_date(f.get("inspection_date")), parse_date(f.get("due_date"))
    serial = (f.get("serial") or "").strip()
    comments = read_comments(lines)
    cond = classify_condition(comments)
    status = "DAMAGED" if (cond == "DAMAGED" or result == "FAIL") else ("OK" if cond == "OK" else None)
    review = []
    if not serial: review.append("serial number not read")
    if not (f.get("tool_description") or "").strip(): review.append("tool description not read")
    if not d: review.append("inspection date not read")
    if not due: review.append("due date not read")
    elif d and due <= d: review.append("due date is not after inspection date")
    if not rows: review.append("inspection description / result not read")
    elif result is None: review.append("result not understood")
    if not comments: review.append("comments / summary not read")
    elif cond is None: review.append("comments / summary not understood - check the tool condition")
    if cond == "DAMAGED" and result == "PASS": review.append("comments mention damage but the result says OK")
    if cond == "OK" and result == "FAIL": review.append("result says FAIL but the comments say OK")
    return {"report_no": f.get("report_no", "").strip(), "inspection_date": d, "due_date": due, "tool_description": (f.get("tool_description") or "").strip(),
            "serial": serial, "serial_key": skey(serial), "inspection_description": " | ".join(re.sub(r"\s+", " ", r[0]).strip() for r in rows if r[0].strip()),
            "result": result, "result_raw": " | ".join(r[1] for r in rows if r[1]), "comments": comments, "tool_status": status, "review": review}

def parse_pages(texts):
    out = []
    for n, t in enumerate(texts, 1):
        it = parse_page(t)
        if it: it["page_no"] = n; out.append(it)
    return out

def parse_pdf(path): return parse_pages(read_layout_texts(path))

# ------------------------------------------------------------------ database (psycopg connection; %s placeholders)
def save_items(conn, file_id, items, matcher=None):
    """matcher(serial_text) -> list of inventory asset numbers found in that text (vendor_server.find_serials)."""
    for it in items:
        hit = (matcher(it["serial"]) if matcher and it["serial"] else []) or []
        asset = hit[0] if hit else None
        notes = list(it["review"]) + ([] if asset or not it["serial"] else ["serial not found in inventory"])
        conn.execute("INSERT INTO inspection_items (file_id, page_no, report_no, inspection_date, due_date, tool_description, serial_number, serial_key, matched_asset, inspection_description, result, result_raw, review_notes, tool_status, comments)"
                     " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (file_id, it["page_no"], it["report_no"], it["inspection_date"].isoformat() if it["inspection_date"] else None, it["due_date"].isoformat() if it["due_date"] else None,
                      it["tool_description"], it["serial"], it["serial_key"], asset, it["inspection_description"], it["result"], it["result_raw"], "; ".join(notes), it["tool_status"], it.get("comments") or ""))

def load_items(conn, file_ids):
    """{file_id: [(serial, tool, inspection_date, due_date, result, review_notes, inspection_description, tool_status, comments), ...]}"""
    out = {}
    for fid in file_ids:
        out[fid] = conn.execute("SELECT serial_number, tool_description, inspection_date, due_date, result, review_notes, inspection_description, tool_status, comments FROM inspection_items WHERE file_id = %s ORDER BY page_no", (fid,)).fetchall()
    return out

def latest_for_serials(conn, serials, on=None):
    """For the Delivery Ticket: newest certificate per serial (inventory asset number or the serial printed on the certificate).
    -> {serial: {"status": "valid"|"expired"|"damaged"|"failed"|"review"|"missing", ...fields}}.  A damaged tool, a failed result, or a result / condition the parser could not read ("review") is never reported as valid."""
    on = on or datetime.date.today(); out = {}
    for s in serials:
        r = conn.execute("SELECT i.id, i.file_id, i.page_no, i.report_no, i.inspection_date, i.due_date, i.tool_description, i.serial_number, i.inspection_description, i.result, i.review_notes, i.tool_status, i.comments"
                         " FROM inspection_items i WHERE (i.serial_key = %s OR i.matched_asset = %s) ORDER BY i.inspection_date DESC NULLS LAST, i.id DESC LIMIT 1", (skey(s), s)).fetchone()
        if not r: out[s] = {"status": "missing"}; continue
        due = parse_date(str(r[5])[:10]) if r[5] else None
        status = ("damaged" if r[11] == "DAMAGED" else "failed" if r[9] == "FAIL" else "review" if (r[9] is None or r[11] is None) else "expired" if (due is None or due < on) else "valid")
        out[s] = {"status": status, "item_id": r[0], "file_id": r[1], "page_no": r[2], "report_no": r[3], "inspection_date": str(r[4])[:10] if r[4] else "", "due_date": str(r[5])[:10] if r[5] else "",
                  "tool_description": r[6], "serial_number": r[7], "inspection_description": r[8], "result": r[9], "review_notes": r[10], "tool_status": r[11], "comments": r[12]}
    return out
