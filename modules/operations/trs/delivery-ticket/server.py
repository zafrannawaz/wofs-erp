"""Local print server for the QAF-002 Delivery Ticket.
Run:  python server.py     then open http://localhost:8000
Needs: Python 3.9+, `pip install lxml`, and LibreOffice (soffice) installed.
POST /print (JSON)  ->  PDF made from the ORIGINAL QA template (layout untouched).
"""
import datetime, hashlib, html, json, os, re, shutil, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs, quote
from fill_template import fill

HERE = os.path.dirname(os.path.abspath(__file__))
SOFFICE = os.environ.get("SOFFICE") or shutil.which("soffice") or shutil.which("libreoffice") \
    or r"C:\Program Files\LibreOffice\program\soffice.exe"

# --- Inventory lookup (READ-ONLY): serial number -> description, from database trs_mpi ---
# Password: set  $env:PGPASSWORD="..."  in the same PowerShell before running (not stored in any file).
PG_DSN = os.environ.get("ERP_MPI_DSN", "host=localhost dbname=trs_mpi user=postgres")
PLACEHOLDERS = {"", "NN", "?", "NA", "N/A"}   # not real serial numbers
SERIAL_SQL = """SELECT c.sheet_name, e.keyword, e.equipment_description, e.size, e.asset_number, e.id
FROM equipment e JOIN categories c ON c.id = e.category_id
WHERE upper(btrim(e.asset_number)) = upper(btrim(%s))
ORDER BY c.sort_order, e.sr_no, e.id LIMIT 50"""

# Fallback (used ONLY when the exact match above finds nothing): ignores spaces/dashes/slashes, and the letter prefix when only one side has it.
SERIAL_SQL_LOOSE = """SELECT c.sheet_name, e.keyword, e.equipment_description, e.size, e.asset_number, e.id
FROM equipment e JOIN categories c ON c.id = e.category_id
WHERE regexp_replace(upper(e.asset_number), '[^A-Z0-9]', '', 'g') {op} %s
ORDER BY c.sort_order, e.sr_no, e.id LIMIT 50"""

def _serial_tiers(q):
    """Fallback match steps for a typed serial. The number must match COMPLETELY (601 never matches 1601 or 6010)."""
    k = re.sub(r"[^A-Z0-9]", "", (q or "").upper())
    tiers = []
    if len(k) < 3: return tiers                      # too short: would match too many items
    tiers.append(("=", k))                           # 'WS 601' = 'WS-601' = 'WS601'
    m = re.match(r"^[A-Z]+(\d.*)$", k)
    if m and len(m.group(1)) >= 3:                   # typed 'WS 601', database has only '601'
        tiers.append(("=", m.group(1)))
    if k[0].isdigit():                               # typed '601', database has 'WS 601' / 'WS601'
        tiers.append(("~", "^[A-Z]*" + k + "$"))
    return tiers

def lookup_serial(q):
    q = (q or "").strip()
    if q.upper() in PLACEHOLDERS: return []
    import psycopg   # imported here so printing still works even if psycopg is missing
    with psycopg.connect(PG_DSN, connect_timeout=3, options="-c default_transaction_read_only=on") as conn:
        rows = conn.execute(SERIAL_SQL, (q,)).fetchall()
        if not rows:                                    # no exact match: try the looser steps, first step that finds something wins
            for op, val in _serial_tiers(q):
                rows = conn.execute(SERIAL_SQL_LOOSE.format(op=op), (val,)).fetchall()
                if rows: break
    out, seen = [], set()
    for cat, kw, edesc, size, asset, eid in rows:
        desc = (kw or "").strip()                       # Description = KEYWORD column of the inventory
        if not desc:                                    # fallback only if keyword is empty
            desc = (edesc or "").strip(); size = (size or "").strip()
            if size and size.lower() not in desc.lower(): desc = (desc + " " + size).strip()
        key = (cat, desc)
        if key in seen: continue          # identical repeats are shown once (first one is used)
        seen.add(key); out.append({"category": cat, "description": desc, "serial": asset, "id": eid})
    return out

# --- Job No / Del No numbering (kept in dn_numbers.json next to this file; NOT linked to the jobs database) ---
# Job No  = 11-26/0001  (11 = TRS job code, 26 = year, 0001 = running number)
# Del No  = 11-26/0001-1, then -2, -3 ... for every next delivery ticket of the same job
# To start from a different number, edit "last_job" in dn_numbers.json, e.g. {"last_job": {"11-26": 41}, "dn_count": {}}
JOB_CODE = "11"
NUM_FILE = os.path.join(HERE, "dn_numbers.json")
JOB_RE = re.compile(r"^(\d{2})-(\d{2})/(\d{4})$")
DEL_RE = re.compile(r"^(\d{2}-\d{2}/\d{4})-(\d+)$")
_lock = threading.Lock()

def _load_nums():
    try:
        with open(NUM_FILE, encoding="utf-8") as f: s = json.load(f)
    except FileNotFoundError: s = {}
    s.setdefault("last_job", {}); s.setdefault("dn_count", {})
    return s

def _save_nums(s):
    tmp = NUM_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f: json.dump(s, f, indent=1, sort_keys=True)
    os.replace(tmp, NUM_FILE)

def numbers(job=""):
    """Preview only (nothing is saved): next new job number, or next Del No of an existing job."""
    job = (job or "").strip()
    with _lock:
        s = _load_nums()
        recent = sorted(s["dn_count"], reverse=True)[:40]
        if not job:
            p = "%s-%s" % (JOB_CODE, datetime.date.today().strftime("%y"))
            job = "%s/%04d" % (p, s["last_job"].get(p, 0) + 1)
            return {"job": job, "del": job + "-1", "new": True, "jobs": recent}
        if not JOB_RE.match(job): return {"job": job, "del": "", "new": False, "bad": True, "jobs": recent}
        c = s["dn_count"].get(job, 0)
        return {"job": job, "del": "%s-%d" % (job, c + 1), "new": c == 0, "jobs": recent}

def commit_numbers(job, dn):
    """Called after a PDF was made: remembers the job and Del No so the next ones move on. Re-printing the same Del No changes nothing."""
    job, dn = (job or "").strip(), (dn or "").strip()
    m, d = JOB_RE.match(job), DEL_RE.match(dn)
    if not (m and d and d.group(1) == job): return False
    p, seq, k = "%s-%s" % (m.group(1), m.group(2)), int(m.group(3)), int(d.group(2))
    with _lock:
        s = _load_nums()
        if seq > s["last_job"].get(p, 0): s["last_job"][p] = seq
        if k > s["dn_count"].get(job, 0): s["dn_count"][job] = k
        _save_nums(s)
    return True

TRS_DSN = os.environ.get("ERP_TRS_DSN", "host=localhost dbname=trs user=postgres")
JOBS_HEADINGS = {'job_no': 'JOB #', 'job_size': 'JOB SIZE', 'customer': 'CUSTOMER', 'rig_name': 'RIG NAME', 'well_no': 'WELL #', 'st_dt_no': 'ST # / DT #', 'power_unit_no': 'POWER UNIT#', 'tong_no': 'TONG #', 'fms_no': 'FMS #', 'spider_no': 'SPIDER #', 'chrome_standard': 'CHROME/ STANDARD', 'po_contract_no': 'PO # / CONTRACT#', 'jam_no': 'JAM#', 'erat_order_no': 'ERAT ORDER #', 'date_of_delivery': 'DATE OF DELIVERY', 'erat_dn_no': 'ERAT DN #', 'date_of_return': 'DATE OF RETURN', 'no_of_joints': 'NO. OF JOINTS', 'length_of_tubuler': 'LENGTH OF TUBULER', 'trajectory': 'TRAJECTORY ( HORI/VERT )', 'tubuler_weight': 'TUBULER WEIGHT', 'job_type': 'JOB TYPE', 'optimum_torque': 'OPTIMUM TORQUE', 'connection_type': 'CONNECTION TYPE', 'casing_tubing_grade': 'CASING/ TUBING GRADE', 'average_joints_per_hour': 'AVERAGE JOINTS PER HOUR', 'total_job_time': 'TOTAL JOB TIME (RIG UP TO RIG DOWN)', 'equipment_rig_up_time': 'EQUIPMENT RIG UP TIME', 'equipment_rig_down_time': 'EQUIPMENT RIG DOWN TIME', 'tubular_transfer': 'TUBULAR TRANSFER', 'net_job_time': 'NET JOB TIME (EXCLUDE CIR TIME)', 'total_circulating_time': 'TOTAL CIRCULATING TIME', 'supervisor': 'SUPERVISOR', 'tong_operator_1': 'TONG OPERATOR 1', 'tong_operator_2': 'TONG OPERATOR 2', 'jam_operator_1': 'JAM OPERATOR 1', 'jam_operator_2': 'JAM OPERATOR 2', 'stabber_1': 'STABBER 1', 'stabber_2': 'STABBER 2', 'technician_trainee': 'TECHNICIAN / TRAINEE', 'personnel_attitude_experience': 'PERSONNEL ATITUDE & EXPERIENCE', 'safety_practice_performance': 'SAFETY PRACTICE AND PERFORMANCE', 'equipment_appearance_conditions': 'EQUIPMENT APPEARANCE AND CONDITIONS', 'equipment_performance': 'EQUIPMENT PERFORMANCE', 'service_support_from_operation_base': 'SERVICE AND SUPPORT FORM OPERATION BASE', 'performance_rating': 'PERFORMANCE RATING', 'client_evaluation_comments': 'CLIENT EVALUATION COMMENTS', 'file_send_to_ac': 'File Send to A/C', 'po_no': 'PO No#'}   # column -> original Excel heading

def jobs_page(err=""):
    """Read-only page: the TRS job register (database trs, table jobs), all columns."""
    cols, rows = [], []
    if not err:
        import psycopg
        with psycopg.connect(TRS_DSN, connect_timeout=3, options="-c default_transaction_read_only=on") as conn:
            cur = conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 300")
            cols = [d.name for d in cur.description]; rows = cur.fetchall()
    e = lambda v: html.escape("" if v is None else str(v))
    msg = ('<p class="err">Database not reachable: %s</p>' % e(err)) if err else (
        "<p>%d job(s) shown (newest first, max 300) &bull; %d columns &bull; database trs, table jobs.</p>" % (len(rows), len(cols)))
    th = "".join("<th>%s<br><small>%s</small></th>" % (e(JOBS_HEADINGS.get(c, c)), e(c)) for c in cols)
    ji = cols.index("job_no") if "job_no" in cols else -1
    cell = lambda k, c: ("<td><a href='/job?no=%s'>%s</a></td>" % (quote(str(c), safe=""), e(c))) if (k == ji and c) else "<td>%s</td>" % e(c)
    tb = "".join("<tr>" + "".join(cell(k, c) for k, c in enumerate(r)) + "</tr>" for r in rows)
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>TRS Jobs</title>"
            "<style>:root{color-scheme:light dark}body{font:13px Arial,sans-serif;margin:16px}table{border-collapse:collapse}"
            "th,td{border:1px solid #888;padding:4px 7px;text-align:left;vertical-align:top;white-space:nowrap}th{background:#8886;position:sticky;top:0}small{font-weight:400;opacity:.65}.err{color:#c00;font-weight:700}"
            ".w{overflow:auto;max-height:78vh}input{padding:5px 8px;width:260px}</style></head><body><h2>TRS Jobs (read-only)</h2>"
            "<p><a href='/'>&larr; Back to Delivery Ticket</a> &nbsp; <a href='/jobs'>Refresh</a></p>" + msg +
            "<p><input id='f' placeholder='Filter rows (job no, customer, rig...)' autocomplete='off'></p>"
            "<div class='w'><table id='t'><tr>" + th + "</tr>" + tb + "</table></div>"
            "<script>document.getElementById('f').oninput=function(){var q=this.value.toLowerCase();"
            "document.querySelectorAll('#t tr').forEach(function(r,i){if(i)r.style.display=r.textContent.toLowerCase().indexOf(q)<0?'none':''})}</script>"
            "</body></html>").encode("utf-8")

RO = "-c default_transaction_read_only=on"
DN_LIST_SQL = ("SELECT del_no, dn_date, data->>'client', jsonb_array_length(COALESCE(data->'items', '[]'::jsonb)), updated_at, data->'items' "
               "FROM delivery_tickets WHERE job_no = %s ORDER BY created_at, id")

# --- Inspection reports (uploaded in the Vendor Portal; database trs_mpi, tables inspection_files / inspection_pages) ---
# The text of every PDF page is stored when the PDF is uploaded. EVERY time a DN is looked at, its serial numbers are searched INSIDE that text
# (what the vendor typed anywhere is never used). A DN cell may hold several serial numbers; each one is matched separately.
REPORTS_DIR = os.path.abspath(os.environ.get("ERP_REPORTS_DIR") or os.path.join(HERE, "..", "vendor-portal", "storage"))
RETENTION_MONTHS = 2
PLACEHOLDERS = {"", "NN", "?", "NA", "N/A"}
RO = "-c default_transaction_read_only=on"
TYPE_LABEL = {"MPI": "MPI", "LOAD_TEST": "Load test", "PRESSURE_TEST": "Pressure test", "MINOR_SERVICE": "Minor service", "MAJOR_SERVICE": "Major service"}

def skey(v): return re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
def _date(v):
    try: return datetime.date.fromisoformat(str(v)[:10])
    except ValueError: return None
def _add_months(d, n):
    import calendar
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12); m += 1
    return datetime.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))

_KNOWN = {"t": 0, "pats": [], "sig": ""}
def known_patterns():
    """Serial numbers of the inventory (trs_mpi.equipment) as flexible text patterns: 'WS 6002' also matches 'WS-6002' or 'WS6002'."""
    if _KNOWN["pats"] and time.time() - _KNOWN["t"] < 300: return _KNOWN["pats"]
    import psycopg
    with psycopg.connect(PG_DSN, connect_timeout=3, options=RO) as conn: rows = conn.execute("SELECT DISTINCT asset_number FROM equipment WHERE asset_number IS NOT NULL").fetchall()
    pats, seen = [], set()
    for (a,) in rows:
        a = str(a).strip(); k = skey(a)
        if a.upper() in PLACEHOLDERS or len(k) < 3 or k in seen: continue
        seen.add(k); chunks = re.findall(r"[A-Za-z0-9]+", a)
        pats.append((a, re.compile(r"(?<![A-Z0-9])" + r"[\s\-_/.]*".join(re.escape(c.upper()) for c in chunks) + r"(?![A-Z0-9])")))
    _KNOWN.update(t=time.time(), pats=pats, sig=hashlib.md5("|".join(sorted(seen)).encode()).hexdigest()); return pats

def _longest(hits):
    return sorted(h for h in hits if not any(o is not h and o[0] <= h[0] and h[1] <= o[1] and (o[1] - o[0]) > (h[1] - h[0]) for o in hits))

def find_serials(text, pats=None):
    up = (text or "").upper(); hits = []
    for a, pat in (pats if pats is not None else known_patterns()):
        for m in pat.finditer(up): hits.append((m.start(), m.end(), a))
    out = []
    for _, _, a in _longest(hits):
        if a not in out: out.append(a)
    return out

def dn_serials(cell):
    """All serial numbers written in one DN serial cell, e.g. 'WS 6002, WS 6003' / 'WS 6002 / WS 6003' / two lines. Inventory serials are
    recognised first (longest match); anything else that looks like a serial (has a digit, 3+ letters/digits) is added as it is."""
    cell = str(cell or ""); pats = known_patterns(); up = cell.upper(); hits = []
    for a, pat in pats:
        for m in pat.finditer(up): hits.append((m.start(), m.end(), a))
    keep = _longest(hits); out, keys = [], set()
    for _, _, a in keep:
        if skey(a) not in keys: keys.add(skey(a)); out.append(a)
    rest = cell
    for st, en, _ in reversed(keep): rest = rest[:st] + " , " + rest[en:]
    for tok in re.split(r"[,;/&+\n]|\band\b", rest, flags=re.I):
        tok = tok.strip()
        if len(skey(tok)) >= 3 and re.search(r"\d", tok) and skey(tok) not in keys and tok.upper() not in PLACEHOLDERS: keys.add(skey(tok)); out.append(tok)
    return out

_SEG = {}
def _segments(fid, pages, pats):
    """Split a PDF into reports: a page that shows other tool serial numbers than the page before starts a new report; pages without any serial continue the report above."""
    ck = (fid, _KNOWN["sig"])
    if ck in _SEG: return _SEG[ck]
    segs, prev = [], None
    for no, text in pages:
        ks = frozenset(skey(a) for a in find_serials(text, pats))
        if not segs or (ks and ks != prev): segs.append({"pages": [], "keys": set(), "text": ""})
        sg = segs[-1]; sg["pages"].append(no); sg["keys"] |= ks; sg["text"] += "\n" + (text or "")
        if ks: prev = ks
    if len(_SEG) > 300: _SEG.clear()
    _SEG[ck] = segs; return segs

# --- Looser matching (used ONLY when the full serial, e.g. 'WS 209', is not found in any report) ---
# A report may show just '209' next to the tool name ('hand slip'). Then a page counts as a match when it contains the serial's number as a
# WHOLE number (209, not 2090 / 1209) AND all the words of the DN description (HAND SLIP; sizes and short words are ignored).
STOP_WORDS = {"FOR", "THE", "AND", "WITH", "NEW", "USED", "SET", "PCS"}

def _loose_terms(serial, desc):
    """'WS 209' + 'HAND SLIP' -> ('209', ['HAND', 'SLIP']). None = not usable: no letter prefix, number shorter than 3 digits, or no description words."""
    s = str(serial or "").strip(); m = re.search(r"(\d{3,})\s*$", s)
    if not m or skey(s) == m.group(1): return None
    words = []
    for w in re.findall(r"[A-Za-z]{3,}", str(desc or "").upper()):
        if w not in STOP_WORDS and w not in words: words.append(w)
    return (m.group(1), words) if words else None

def _loose_page_ok(text, number, words):
    up = (text or "").upper()
    if not re.search(r"(?<!\d)" + re.escape(number) + r"(?!\d)", up): return False
    if "".join(words) in skey(up): return True               # 'hand slip' or 'handslip'
    return all(re.search(r"(?<![A-Z])" + re.escape(w) + r"(?![A-Z])", up) for w in words)

def _runs(nums):
    out = []
    for n in sorted(set(nums)):
        if out and n == out[-1][-1] + 1: out[-1].append(n)
        else: out.append([n])
    return out

def find_reports(serials, descs=None):
    """{serial_key: [report segments found for it]}. A segment = {file_id, name, type, performed, expiry, result, path, pages:[page numbers]}.
    descs = {serial_key: DN description}; only used for the looser number + description match (a segment found that way has "loose": True)."""
    keys = {}
    for s in serials:
        if len(skey(s)) >= 3: keys.setdefault(skey(s), s)
    out = {k: [] for k in keys}
    if not keys: return out
    loose = {}
    for k, orig in keys.items():
        t = _loose_terms(orig, (descs or {}).get(k))
        if t: loose[k] = t
    pats = known_patterns(); inv = {skey(a) for a, _ in pats}
    import psycopg
    loose_cand = {}
    try:
        with psycopg.connect(PG_DSN, connect_timeout=3, options=RO) as conn:
            cand, kl = set(), list(keys)
            for i in range(0, len(kl), 40):
                ch = kl[i:i + 40]
                cand |= {r[0] for r in conn.execute("SELECT DISTINCT file_id FROM inspection_pages WHERE " + " OR ".join(["text_key LIKE %s"] * len(ch)), tuple("%" + k + "%" for k in ch)).fetchall()}
            for k, (num, words) in loose.items():        # files that contain the number AND every description word somewhere
                sql = "SELECT DISTINCT file_id FROM inspection_pages WHERE text_key LIKE %s" + " AND text_key LIKE %s" * len(words)
                loose_cand[k] = {r[0] for r in conn.execute(sql, tuple("%" + x + "%" for x in [num] + words)).fetchall()}
                cand |= loose_cand[k]
            if not cand: return out
            ids = sorted(cand); ph = ",".join(["%s"] * len(ids))
            meta = {r[0]: r for r in conn.execute("SELECT id, original_name, stored_path, inspection_type, performed_on, expiry_date, result FROM inspection_files WHERE id IN (%s)" % ph, tuple(ids)).fetchall()}
            pages = {}
            for fid, no, text in conn.execute("SELECT file_id, page_no, text FROM inspection_pages WHERE file_id IN (%s) ORDER BY file_id, page_no" % ph, tuple(ids)).fetchall(): pages.setdefault(fid, []).append((no, text))
    except Exception as ex:
        if getattr(ex, "sqlstate", None) == "42P01": return out          # vendor portal tables not created yet
        raise
    for fid in ids:
        if fid not in meta: continue
        segs = _segments(fid, pages.get(fid, []), pats); m = meta[fid]
        for k, orig in keys.items():
            unk = None if k in inv else re.compile(r"(?<![A-Z0-9])" + r"[\s\-_/.]*".join(re.escape(c.upper()) for c in re.findall(r"[A-Za-z0-9]+", orig)) + r"(?![A-Z0-9])")
            hits = [sg for sg in segs if (k in sg["keys"]) or (unk is not None and unk.search(sg["text"].upper()))]
            if not hits: continue
            best = min(len(h["keys"]) or 1 for h in hits)      # a report of ONE tool beats a summary page that lists many tools
            for h in hits:
                if (len(h["keys"]) or 1) == best:
                    out[k].append({"file_id": fid, "name": m[1], "path": m[2], "type": m[3], "performed": m[4], "expiry": m[5], "result": m[6], "pages": h["pages"], "nk": best})
    for k, (num, words) in loose.items():
        if out[k]: continue                                  # the full serial was found: the looser match is not used
        for fid in sorted(loose_cand.get(k, ())):
            if fid not in meta: continue
            m = meta[fid]
            for run in _runs([no for no, text in pages.get(fid, []) if _loose_page_ok(text, num, words)]):
                out[k].append({"file_id": fid, "name": m[1], "path": m[2], "type": m[3], "performed": m[4], "expiry": m[5], "result": m[6], "pages": run, "nk": 1, "loose": True})
    return out

def pick_report(cands, today=None):
    """-> (status, [segments]): valid (PASS, not past expiry; newest inspection) | expired (PASS but past expiry, still kept) | failed (only FAIL reports) | none"""
    today = today or datetime.date.today(); valid, expired, failed = [], [], []
    for c in cands or []:
        ex = _date(c["expiry"])
        (failed if c["result"] != "PASS" else valid if (ex and ex >= today) else expired).append(c)
    newest = lambda lst: [c for c in lst if c["file_id"] == max(lst, key=lambda x: (str(x["performed"])[:10], x["file_id"]))["file_id"]]
    for st, lst in (("valid", valid), ("expired", expired), ("failed", failed)):
        if lst:
            one = min(c.get("nk", 1) for c in lst); return st, newest([c for c in lst if c.get("nk", 1) == one])
    return "none", []

def dn_report_rows(del_no):
    """(DN data, entries) - one entry per serial number written in the DN, in DN order (row by row, left to right inside a cell)."""
    d = get_dn(del_no)
    if d is None: return None
    ents = []
    for i, it in enumerate(d.get("items") or [], 1):
        for s in dn_serials(it.get("serialNo")): ents.append({"row": i, "serial": s, "description": it.get("description") or ""})
    found = find_reports([x["serial"] for x in ents], {skey(x["serial"]): x["description"] for x in ents})
    for x in ents: x["status"], x["segs"] = pick_report(found.get(skey(x["serial"])))
    return d, ents

def _pages_txt(p): return ("p." + ",".join(str(n) for n in p)) if len(p) < 4 else "p.%d-%d" % (p[0], p[-1])

def dn_reports_page(del_no):
    r = dn_report_rows(del_no)
    if r is None: return None
    d, ents = r; e = lambda v: html.escape("" if v is None else str(v)); tr = ""
    pack = {(g["file_id"], tuple(g["pages"])) for x in ents if x["status"] == "valid" for g in x["segs"]}
    for x in ents:
        g = x["segs"][0] if x["segs"] else None
        links = " ".join("<a href='/report-file?f=%s&p=%s' target='_blank'>View %s</a>" % (s["file_id"], ",".join(map(str, s["pages"])), _pages_txt(s["pages"])) for s in x["segs"])
        info = "%s &middot; inspected %s &middot; file %s" % (e(TYPE_LABEL.get(g["type"], g["type"])), e(str(g["performed"])[:10]), e(g["name"])) if g else ""
        if g and g.get("loose"): info += "<br><small>Matched by number + description (the report does not show the full serial)</small>"
        if x["status"] == "valid": cell = "<span class='ok'>&#10004; Valid until %s</span><br>%s<br>%s" % (e(str(g["expiry"])[:10]), info, links)
        elif x["status"] == "expired": cell = "<span class='warn'>&#9888; Expired %s &mdash; not included (deleted %s)</span><br>%s<br>%s" % (e(str(g["expiry"])[:10]), _add_months(_date(g["expiry"]), RETENTION_MONTHS).isoformat(), info, links)
        elif x["status"] == "failed": cell = "<span class='bad'>&#10006; Only a FAIL report found</span><br>%s<br>%s" % (info, links)
        else: cell = "<span class='bad'>&#10006; Serial number not found in any uploaded report</span>"
        tr += "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (x["row"], e(x["serial"]), e(x["description"]), cell)
    job = (d.get("jobNo") or "").strip(); dn = quote(del_no, safe="")
    top = ("<p><a class='btn' href='/dn-reports.pdf?del=%s'>Download inspection reports as one PDF (%d report(s), DN order)</a></p>" % (dn, len(pack))) if pack else "<p class='bad'>No valid report available for this DN yet.</p>"
    body = ("<table><tr><th>DN row</th><th>Serial No</th><th>Description (DN)</th><th>Inspection report</th></tr>" + tr + "</table>") if ents else "<p>This DN has no serial numbers.</p>"
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Inspection reports " + e(del_no) + "</title>"
            "<style>:root{color-scheme:light dark}body{font:15px Arial,sans-serif;margin:16px}table{border-collapse:collapse}th,td{border:1px solid #888;padding:7px 12px;text-align:left;vertical-align:top}"
            "th{background:#8885}a{font-weight:700}.ok{color:#117a11;font-weight:700}.warn{color:#b26a00;font-weight:700}.bad{color:#c00;font-weight:700}"
            ".btn{display:inline-block;padding:9px 18px;background:#0b5cad;color:#fff;border-radius:5px;text-decoration:none}</style></head><body>"
            "<h2>Inspection reports &mdash; DN " + e(del_no) + "</h2><p><a href='/job?no=" + quote(job, safe="") + "'>&larr; Job " + e(job) + "</a> &nbsp; <a href='/?open=" + dn + "'>Open the DN</a></p>"
            "<p>The serial numbers written in the DN are searched inside the uploaded PDFs, in the same order as the DN rows. Expired and FAIL reports are not added to the download.</p>" + top + body +
            "</body></html>").encode("utf-8")

def _cut_pages(path, pages=None):
    from pypdf import PdfReader, PdfWriter
    import io
    r = PdfReader(path); w = PdfWriter()
    for n in (pages or range(1, len(r.pages) + 1)):
        if 1 <= n <= len(r.pages): w.add_page(r.pages[n - 1])
    buf = io.BytesIO(); w.write(buf); return buf.getvalue()

def _safe_path(rel):
    p = os.path.abspath(os.path.join(REPORTS_DIR, rel or ""))
    return p if p.startswith(REPORTS_DIR + os.sep) and os.path.isfile(p) else None

def dn_reports_pdf(del_no):
    r = dn_report_rows(del_no)
    if r is None: return None
    from pypdf import PdfReader, PdfWriter
    import io
    w, seen = PdfWriter(), set()
    for x in r[1]:
        if x["status"] != "valid": continue
        for g in x["segs"]:
            key = (g["file_id"], tuple(g["pages"]))
            p = _safe_path(g["path"])
            if key in seen or not p: continue
            seen.add(key); rd = PdfReader(p)
            for n in g["pages"]:
                if 1 <= n <= len(rd.pages): w.add_page(rd.pages[n - 1])
    if not len(w.pages): return b""
    buf = io.BytesIO(); w.write(buf); return buf.getvalue()

def report_file(file_id, pages=""):
    import psycopg
    with psycopg.connect(PG_DSN, connect_timeout=3, options=RO) as conn:
        row = conn.execute("SELECT stored_path FROM inspection_files WHERE id = %s", (file_id,)).fetchone()
    p = _safe_path(row[0]) if row else None
    if not p: return None
    pg = [int(x) for x in re.findall(r"\d+", pages or "")][:200]
    return _cut_pages(p, pg or None)

def job_page(no):
    """All saved DNs of one job (click a Del No to open it in the DN form). Read-only."""
    import psycopg
    info, dns = None, []
    with psycopg.connect(TRS_DSN, connect_timeout=3, options=RO) as conn:
        cur = conn.execute("SELECT * FROM jobs WHERE job_no = %s", (no,))
        row = cur.fetchone()
        if row: info = dict(zip([c.name for c in cur.description], row))
        try: dns = conn.execute(DN_LIST_SQL, (no,)).fetchall()
        except Exception as ex:
            if getattr(ex, "sqlstate", None) != "42P01": raise      # 42P01 = table not created yet (no DN saved with this version)
    e = lambda v: html.escape("" if v is None else str(v))
    try:      # how many of the DN's serial numbers already have a valid inspection report
        sers, descs = {}, {}
        for d in dns:
            lst = []
            for it in (d[5] or []):
                for x in dn_serials(it.get("serialNo")): lst.append(x); descs.setdefault(skey(x), it.get("description") or "")
            sers[d[0]] = list(dict.fromkeys(lst))
        found = find_reports([x for v in sers.values() for x in v], descs); today = datetime.date.today()
        cnt = {n: (sum(1 for x in dict.fromkeys(skey(y) for y in v) if pick_report(found.get(x), today)[0] == "valid"), len(set(skey(y) for y in v))) for n, v in sers.items()}
    except Exception as ex:
        print("report counts failed:", ex, file=sys.stderr); cnt = {}
    def rep_cell(n):
        c = cnt.get(n)
        if c and c[1] == 0: return "<span style='color:#888'>no serial numbers</span>"
        return "<a href='/dn-reports?del=%s'>%s</a>" % (quote(str(n), safe=""), ("Inspection reports (%d/%d)" % c) if c else "Inspection reports")
    lab = [("customer", "Client"), ("rig_name", "Rig"), ("well_no", "Well"), ("date_of_delivery", "Delivery date")]
    sm = " &nbsp;&bull;&nbsp; ".join("<b>%s:</b> %s" % (l, e(info.get(k))) for k, l in lab if info and info.get(k))
    rows = "".join("<tr><td><a href='/?open=%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" %
                   (quote(str(d[0]), safe=""), e(d[0]), rep_cell(d[0]), e(d[1]), e(d[2]), e(d[3]), e(str(d[4])[:19])) for d in dns)
    body = ("<table><tr><th>Del No (click to open)</th><th>Inspection reports</th><th>Date</th><th>Client</th><th>Item rows</th><th>Saved at</th></tr>" + rows + "</table>") if dns else \
           "<p>No DN is stored for this job yet. (Only DNs saved with this version of the form are stored; press Save in the DN form.)</p>"
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Job " + e(no) + "</title>"
            "<style>:root{color-scheme:light dark}body{font:15px Arial,sans-serif;margin:16px}table{border-collapse:collapse}"
            "th,td{border:1px solid #888;padding:7px 12px;text-align:left}th{background:#8885}a{font-weight:700}.err{color:#c00;font-weight:700}</style></head><body>"
            "<h2>Job " + e(no) + " - Delivery Tickets</h2><p><a href='/jobs'>&larr; TRS Jobs</a> &nbsp; <a href='/'>Delivery Ticket form</a></p>"
            "<p>" + (sm or ("Job not found in the jobs table." if info is None else "<span style='color:#666'>Job exists in the jobs table; no client, rig or well is saved for it yet.</span>")) + "</p>" + body + "</body></html>").encode("utf-8")

def get_dn(del_no):
    import psycopg
    with psycopg.connect(TRS_DSN, connect_timeout=3, options=RO) as conn:
        row = conn.execute("SELECT data FROM delivery_tickets WHERE del_no = %s", (del_no,)).fetchone()
    if not row: return None
    return json.loads(row[0]) if isinstance(row[0], str) else row[0]

SAVED_SQL = """SELECT sm.id, sm.reference_no, sm.moved_on, sm.qty, e.keyword, e.asset_number, c.sheet_name, sm.note, sm.created_at
FROM stock_movements sm JOIN equipment e ON e.id = sm.equipment_id JOIN categories c ON c.id = e.category_id
WHERE sm.source = 'dn' ORDER BY sm.id DESC LIMIT 300"""

def saved_page(err=""):
    """Read-only page: what 'Save' wrote into trs_mpi.stock_movements."""
    rows = []
    if not err:
        import psycopg
        with psycopg.connect(PG_DSN, connect_timeout=3, options="-c default_transaction_read_only=on") as conn:
            rows = conn.execute(SAVED_SQL).fetchall()
    e = lambda v: html.escape("" if v is None else str(v))
    head = ["#", "Del No", "Date", "Qty", "Keyword", "Serial", "Category", "Note (Job / Client / Rig / Well)", "Saved at"]
    body = "".join("<tr>" + "".join("<td>%s</td>" % e(str(c)[:19] if i == 8 else c) for i, c in enumerate(r)) + "</tr>" for r in rows)
    msg = ('<p class="err">Database not reachable: %s</p>' % e(err)) if err else ("<p>%d line(s) saved from the Delivery Ticket (newest first, max 300). Table: trs_mpi.stock_movements, source = dn.</p>" % len(rows) if rows else "<p>Nothing saved yet.</p>")
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Saved DNs</title>"
            "<style>:root{color-scheme:light dark}body{font:14px Arial,sans-serif;margin:16px}table{border-collapse:collapse;width:100%}"
            "th,td{border:1px solid #888;padding:5px 8px;text-align:left;vertical-align:top}th{background:#8884}.err{color:#c00;font-weight:700}"
            ".w{overflow-x:auto}</style></head><body><h2>Saved Delivery Tickets (inventory movements)</h2><p><a href='/'>&larr; Back to Delivery Ticket</a> &nbsp; <a href='/saved'>Refresh</a> &nbsp; <a href='/jobs'>TRS Jobs</a></p>"
            + msg + "<div class='w'><table><tr>" + "".join("<th>%s</th>" % h for h in head) + "</tr>" + body + "</table></div></body></html>").encode("utf-8")

def make_xlsx(data):
    with tempfile.TemporaryDirectory() as tmp:
        xlsx = os.path.join(tmp, "ticket.xlsx")
        fill(data, xlsx, os.path.join(HERE, "QAF-002_template.xlsx"))
        return open(xlsx, "rb").read()

# --- DN -> TRS job register (database trs, table jobs) ---
# Fields linked (only these): job_no <- Job No, customer <- Client, rig_name <- Rig, well_no <- Well,
# date_of_delivery <- DN Date (set by the first DN of the job; later DNs do not change it),
# power_unit_no / tong_no / fms_no / spider_no / jam_no <- SERIAL NO of the DN item whose DESCRIPTION is that equipment.
# "id" is the table's own running number (not written here). Blank values never overwrite existing data.
PARTS = {"segment", "segments", "die", "dies", "insert", "inserts", "jaw", "jaws", "pad", "pads", "cassette", "cassettes", "grip", "grips"}

def classify(desc):
    """Which job-register equipment column does this DN description belong to? None = not one of the five."""
    t = re.sub(r"[^a-z0-9]+", " ", str(desc or "").lower()).strip()
    w = set(t.split())
    if "jam" in w and "load" not in w: return "jam_no"
    if w & PARTS: return None                                  # tong dies, spider inserts... are parts, not the equipment itself
    if "fms" in w or "flush mounted spider" in t or "flush mount spider" in t: return "fms_no"
    if "spider" in w: return "spider_no"
    if "power unit" in t or "hpu" in w or "power pack" in t: return "power_unit_no"
    if "tong" in w or "tongs" in w: return "tong_no"            # "power tong" -> tong
    return None

def save_job(p):
    job = (p.get("jobNo") or "").strip()
    if not job: return {"skipped": "Job No is empty"}
    vals = {"customer": (p.get("client") or "").strip(), "rig_name": (p.get("rig") or "").strip(), "well_no": (p.get("well") or "").strip()}
    found = {}
    for it in p.get("items") or []:
        f, ser = classify(it.get("description")), str(it.get("serialNo") or "").strip()
        if f and ser and ser not in found.setdefault(f, []): found[f].append(ser)
    vals.update({f: ", ".join(v) for f, v in found.items()})
    d = (p.get("date") or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", d): vals["date_of_delivery"] = d   # DN DATE -> DATE OF DELIVERY
    vals = {k: v for k, v in vals.items() if v}
    import psycopg
    with psycopg.connect(TRS_DSN, connect_timeout=3) as conn:   # one transaction
        cols = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'jobs'").fetchall()}
        if not cols: raise ValueError("table jobs not found in database trs")
        bad = [k for k in vals if k not in cols]
        if bad: raise ValueError("jobs table has no column: " + ", ".join(bad))
        sel = "date_of_delivery" if "date_of_delivery" in vals else "1"
        row = conn.execute("SELECT " + sel + " FROM jobs WHERE job_no = %s", (job,)).fetchone()
        if row:
            action = "updated"
            if "date_of_delivery" in vals and row[0] not in (None, ""): del vals["date_of_delivery"]   # the first delivery date stays
            if vals:
                sets = ", ".join("%s = %%s" % k for k in vals) + (", updated_at = now()" if "updated_at" in cols else "")
                conn.execute("UPDATE jobs SET " + sets + " WHERE job_no = %s", tuple(vals.values()) + (job,))
        else:
            action = "added"
            names = ["job_no"] + list(vals)
            conn.execute("INSERT INTO jobs (" + ", ".join(names) + ") VALUES (" + ", ".join(["%s"] * len(names)) + ")", (job,) + tuple(vals.values()))
        stored = False
        form, delno = p.get("form"), (p.get("delNo") or "").strip()
        if isinstance(form, dict) and delno:       # the whole DN (header + all rows) so it can be reopened from the job
            conn.execute("CREATE TABLE IF NOT EXISTS delivery_tickets (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, job_no TEXT NOT NULL, "
                         "del_no TEXT NOT NULL UNIQUE, dn_date TEXT, data JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_delivery_tickets_job ON delivery_tickets (job_no)")
            conn.execute("INSERT INTO delivery_tickets (job_no, del_no, dn_date, data) VALUES (%s, %s, %s, %s::jsonb) "
                         "ON CONFLICT (del_no) DO UPDATE SET job_no = EXCLUDED.job_no, dn_date = EXCLUDED.dn_date, data = EXCLUDED.data, updated_at = now()",
                         (job, delno, (p.get("date") or "").strip(), json.dumps(form)))
            stored = True
    return {"job_no": job, "action": action, "fields": vals, "dn_stored": stored}

def _qty(v):
    m = re.search(r"\d+(?:\.\d+)?", str(v or ""))
    return float(m.group(0)) if m else 1.0

def save_dn(p):
    """Save: writes ONLY the tools of this DN that came from the inventory (rows with an inventory id) into trs_mpi.stock_movements
    as 'issue' lines (reference_no = Del No, source = 'dn'). Saving the same Del No again replaces its lines. equipment.status is NOT changed."""
    delno, job = (p.get("delNo") or "").strip(), (p.get("jobNo") or "").strip()
    print("SAVE request: del", delno, "job", job, "rows", len(p.get("items") or []), file=sys.stderr)
    if not delno: raise ValueError("Del No is empty")
    rows = p.get("items") or []
    items = [it for it in rows if str(it.get("eid") or "").isdigit()]
    try: moved = datetime.date.fromisoformat((p.get("date") or "").strip())
    except ValueError: moved = None
    note = " | ".join(x for x in [("Job " + job) if job else "", ("Client " + (p.get("client") or "").strip()) if (p.get("client") or "").strip() else "",
                                  ("Rig " + (p.get("rig") or "").strip()) if (p.get("rig") or "").strip() else "",
                                  ("Well " + (p.get("well") or "").strip()) if (p.get("well") or "").strip() else ""] if x)
    import psycopg
    with psycopg.connect(PG_DSN, connect_timeout=3) as conn:      # one transaction: all lines or none
        conn.execute("DELETE FROM stock_movements WHERE source = 'dn' AND reference_no = %s", (delno,))
        for it in items:
            conn.execute("INSERT INTO stock_movements (equipment_id, movement_type, moved_on, reference_no, qty, note, source) "
                         "VALUES (%s, 'issue', COALESCE(%s, current_date), %s, %s, %s, 'dn')",
                         (int(it["eid"]), moved, delno, _qty(it.get("qty")), note))
    try: commit_numbers(job, delno)
    except Exception as e: print("could not save job/del number:", e, file=sys.stderr)
    out = {"saved": len(items), "skipped": len(rows) - len(items), "delNo": delno}
    try: out["job"] = save_job(p)
    except Exception as e:
        print("TRS jobs save failed:", e, file=sys.stderr)
        out["job_error"] = type(e).__name__ + ": " + str(e)
    return out

def make_pdf(data):
    with tempfile.TemporaryDirectory() as tmp:
        xlsx = os.path.join(tmp, "ticket.xlsx")
        fill(data, xlsx, os.path.join(HERE, "QAF-002_template.xlsx"))
        cmd = SOFFICE.split() + ["--headless", "--convert-to", "pdf", "--outdir", tmp, xlsx]
        subprocess.run(cmd, check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return open(os.path.join(tmp, "ticket.pdf"), "rb").read()

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/serial":
            q = parse_qs(u.query).get("q", [""])[0]
            try: body, code = json.dumps({"matches": lookup_serial(q)}).encode(), 200
            except Exception as e:
                print("inventory lookup failed:", e, file=sys.stderr)
                local = self.client_address[0] in ("127.0.0.1", "::1")   # reason is shown only on this PC, never over the network
                body, code = json.dumps({"matches": [], "error": "inventory unavailable", "reason": (type(e).__name__ + ": " + str(e)) if local else ""}).encode(), 503
            self.send_response(code); self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        if u.path in ("/dn-reports", "/dn-reports.pdf", "/report-file"):
            try:
                qs = parse_qs(u.query); dn = qs.get("del", [""])[0].strip()
                if u.path == "/report-file": data, ctype, name = report_file(qs.get("f", [""])[0], qs.get("p", [""])[0]), "application/pdf", "inspection-report.pdf"
                elif u.path == "/dn-reports.pdf": data, ctype, name = dn_reports_pdf(dn), "application/pdf", "DN_%s_Inspection_Reports.pdf" % re.sub(r"[^A-Za-z0-9-]+", "-", dn)
                else: data, ctype, name = dn_reports_page(dn), "text/html; charset=utf-8", None
                code = 200 if data else 404
                if data is None: data = b"<p style='font:15px Arial'>Not found. (DN not stored, or the report file is gone.)</p>"; ctype = "text/html; charset=utf-8"
                elif data == b"": code, data, ctype = 404, b"<p style='font:15px Arial'>No valid inspection report for this DN yet.</p>", "text/html; charset=utf-8"
            except Exception as ex:
                print("inspection reports failed:", ex, file=sys.stderr)
                local = self.client_address[0] in ("127.0.0.1", "::1")
                code, ctype, name, data = 500, "text/html; charset=utf-8", None, ("<p style='font:15px Arial'>Could not load inspection reports: %s</p>" % html.escape((type(ex).__name__ + ": " + str(ex)) if local else "unavailable")).encode("utf-8")
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Cache-Control", "no-store")
            if name and code == 200: self.send_header("Content-Disposition", 'inline; filename="%s"' % name)
            self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data); return
        if u.path == "/job":
            no = parse_qs(u.query).get("no", [""])[0].strip()
            try: body = job_page(no)
            except Exception as ex:
                print("job page failed:", ex, file=sys.stderr)
                body = ("<p style='font:15px Arial'>Could not load job: %s</p>" % html.escape(type(ex).__name__ + ": " + str(ex) if self.client_address[0] in ("127.0.0.1", "::1") else "unavailable")).encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        if u.path == "/api/dn":
            try:
                d = get_dn(parse_qs(u.query).get("del", [""])[0].strip())
                body, code = json.dumps({"data": d}).encode(), (200 if d is not None else 404)
            except Exception as ex:
                print("dn open failed:", ex, file=sys.stderr)
                body, code = json.dumps({"error": "unavailable"}).encode(), 503
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        if u.path == "/jobs":
            try: body = jobs_page()
            except Exception as ex:
                print("jobs page failed:", ex, file=sys.stderr)
                body = jobs_page((type(ex).__name__ + ": " + str(ex)) if self.client_address[0] in ("127.0.0.1", "::1") else "unavailable")
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        if u.path == "/saved":
            try: body = saved_page()
            except Exception as ex:
                print("saved page failed:", ex, file=sys.stderr)
                body = saved_page((type(ex).__name__ + ": " + str(ex)) if self.client_address[0] in ("127.0.0.1", "::1") else "unavailable")
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        if u.path == "/api/numbers":
            try: body, code = json.dumps(numbers(parse_qs(u.query).get("job", [""])[0])).encode(), 200
            except Exception as e:
                print("numbers failed:", e, file=sys.stderr)
                body, code = json.dumps({"error": "numbers unavailable"}).encode(), 503
            self.send_response(code); self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        body = open(os.path.join(HERE, "index.html"), "rb").read()
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        if self.path not in ("/print", "/xlsx", "/save"): return self.send_error(404)
        try:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/save":
                out, ctype = json.dumps(save_dn(data)).encode(), "application/json"
            else:
                if self.path == "/print": out, ctype = make_pdf(data), "application/pdf"
                else: out, ctype = make_xlsx(data), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                try: commit_numbers(data.get("jobNo"), data.get("delNo"))
                except Exception as e: print("could not save job/del number:", e, file=sys.stderr)
        except Exception as e:
            print(self.path, "failed:", e, file=sys.stderr)
            if self.path != "/save": return self.send_error(500)
            local = self.client_address[0] in ("127.0.0.1", "::1")
            out, ctype = json.dumps({"error": "save failed", "reason": (type(e).__name__ + ": " + str(e)) if local else ""}).encode(), "application/json"
            self.send_response(500); self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

if __name__ == "__main__":
    print("Open https://wofs.bastee.shop/dn"); HTTPServer(("0.0.0.0", 8000), H).serve_forever()

