"""Vendor Portal for inspection reports (Wellserve ERP / TRS).    https://wofs.bastee.shop/mpi
Vendors (or office staff with their own login) upload inspection report PDFs - one or MANY at once. The system reads the TEXT of every page
of every PDF itself and stores it; it never trusts what a vendor typed. For every certificate page it also reads Date of inspection, Due date,
Description of Tool, Identification/Serial Number, Description of Inspection and Result, and the tool condition (OK / DAMAGED, from Comments & Summary)
(see inspection_items.py) into table inspection_items.
Later the Delivery Ticket looks for the DN's serial numbers in inspection_items and builds the inspection-report PDF for the DN.
Expired reports are kept RETENTION_MONTHS (2) after their expiry date and then deleted.

Run:   powershell -ExecutionPolicy Bypass -File .\\start_vendor.ps1      (asks for the Postgres password)
Users: python vendor_server.py adduser <username> "<Display name>"  |  passwd <username>  |  disable <username>  |  enable <username>  |  users  |  cleanup  |  reparse
Inventory link (MPI sheet): autoapply <username> on|off  |  pending  |  approve <id> [<id>...]  |  reject <id> [<id>...]  |  relink [<file id>...]   (see inspection_link.py)
Needs: Python 3.9+,  pip install "psycopg[binary]" pypdf       (inspection_items.py must stay in the same folder)
Database: trs_mpi (tables vendor_users, vendor_sessions, inspection_files, inspection_pages, inspection_items are created automatically). Files: ./storage (or ERP_REPORTS_DIR).
"""
import base64, calendar, datetime, getpass, hashlib, hmac, html, json, os, re, secrets, sys, threading, time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse
import inspection_items as ii
import inspection_link as il        # certificate -> inventory (MPI sheet) link; same folder

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.abspath(os.environ.get("ERP_REPORTS_DIR") or os.path.join(HERE, "storage"))
PG_DSN = os.environ.get("ERP_MPI_DSN", "host=localhost dbname=trs_mpi user=postgres")
PORT = int(os.environ.get("VENDOR_PORT", "8003"))
RETENTION_MONTHS = 2          # an EXPIRED report is deleted this many months after its expiry date
DEFAULT_VALID_DAYS = 180      # [ASSUMPTION] only if a PDF has no readable Due date AND none was typed: inspection date + 180 days (MPI default cycle in trs_mpi)
MAX_UPLOAD = 250 * 1024 * 1024        # one upload (all files together)
MAX_FILE = 60 * 1024 * 1024
MAX_FILES = 40
MAX_PAGES = 400
MAX_TEXT = 30000              # characters of text kept per page
SESSION_SECONDS = 8 * 3600
PLACEHOLDERS = {"", "NN", "?", "NA", "N/A"}
TYPES = [("MPI", "MPI"), ("LOAD_TEST", "Load test"), ("PRESSURE_TEST", "Pressure test"), ("MINOR_SERVICE", "Minor service"), ("MAJOR_SERVICE", "Major service")]
DIALECT = "pg"                # tests switch this to "sqlite"
LINK_ON = False               # set by init_db(): True when the inventory tables (01_create_trs_mpi.sql) exist

# Company logo for the page header: put the picture as  logo.png  next to this file. It is read once at start-up; no file = no logo.
LOGO = ""
try:
    with open(os.path.join(HERE, "logo.png"), "rb") as _f: LOGO = base64.b64encode(_f.read()).decode("ascii")
except OSError:
    pass

# ------------------------------------------------------------------ database
DDL_PG = [
 """CREATE TABLE IF NOT EXISTS vendor_users (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, username TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL, active BOOLEAN NOT NULL DEFAULT true, created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
 """CREATE TABLE IF NOT EXISTS vendor_sessions (token_hash TEXT PRIMARY KEY, vendor_id BIGINT NOT NULL REFERENCES vendor_users(id), expires_at BIGINT NOT NULL)""",
 """CREATE TABLE IF NOT EXISTS inspection_files (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, vendor_id BIGINT NOT NULL REFERENCES vendor_users(id),
    original_name TEXT, stored_path TEXT NOT NULL, sha256 TEXT NOT NULL, pages INTEGER NOT NULL, inspection_type TEXT NOT NULL, performed_on DATE NOT NULL,
    expiry_date DATE NOT NULL, result TEXT NOT NULL DEFAULT 'PASS', summary TEXT, uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
 """CREATE TABLE IF NOT EXISTS inspection_pages (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, file_id BIGINT NOT NULL REFERENCES inspection_files(id),
    page_no INTEGER NOT NULL, text TEXT NOT NULL, text_key TEXT NOT NULL)""",
 "CREATE INDEX IF NOT EXISTS idx_inspection_pages_file ON inspection_pages (file_id)",
 "CREATE INDEX IF NOT EXISTS idx_inspection_files_expiry ON inspection_files (expiry_date)",
] + ii.DDL_ITEMS

def to_sqlite(sql):
    sql = sql.replace("BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
    sql = sql.replace("TIMESTAMPTZ NOT NULL DEFAULT now()", "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP").replace("BOOLEAN NOT NULL DEFAULT true", "INTEGER NOT NULL DEFAULT 1")
    return sql.replace(" DATE ", " TEXT ").replace("BIGINT", "INTEGER")

def connect():
    import psycopg
    return psycopg.connect(PG_DSN, connect_timeout=3)

def init_db():
    os.makedirs(os.path.join(STORE, "uploads"), exist_ok=True)
    with connect() as conn:
        for s in DDL_PG:
            if DIALECT == "sqlite":
                if s.startswith("ALTER"): continue           # sqlite has no ADD COLUMN IF NOT EXISTS (tests build the table fresh)
                s = to_sqlite(s)
            conn.execute(s)
        global LINK_ON
        LINK_ON = DIALECT != "sqlite" and il.ensure_schema(conn)

# ------------------------------------------------------------------ helpers
def e(v): return html.escape("" if v is None else str(v))
def skey(s): return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())
def d2s(v): return str(v)[:10] if v is not None else ""
def today(): return datetime.date.today()
def add_months(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12); m += 1
    return datetime.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))
def parse_date(s):
    try: return datetime.date.fromisoformat((s or "").strip())
    except ValueError: return None
def delete_file(rel):
    try:
        p = os.path.abspath(os.path.join(STORE, rel))
        if p.startswith(STORE + os.sep) and os.path.isfile(p): os.remove(p)
    except OSError as ex: print("could not delete", rel, ex, file=sys.stderr)
def drop_report(conn, file_id, rel):
    """Remove one uploaded report completely: PDF file, tool rows, page text, file row."""
    delete_file(rel)
    conn.execute("DELETE FROM inspection_items WHERE file_id = %s", (file_id,))
    conn.execute("DELETE FROM inspection_pages WHERE file_id = %s", (file_id,))
    conn.execute("DELETE FROM inspection_files WHERE id = %s", (file_id,))

def hash_pw(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    return "pbkdf2$200000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 200000).hex())
def check_pw(pw, stored):
    try:
        _, it, salt, h = stored.split("$")
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), int(it)).hex(), h)
    except Exception: return False

# ------------------------------------------------------------------ reading serial numbers out of text
_KNOWN = {"t": 0, "pats": []}
def known_patterns():
    if _KNOWN["pats"] and time.time() - _KNOWN["t"] < 300: return _KNOWN["pats"]
    with connect() as conn: rows = conn.execute("SELECT DISTINCT asset_number FROM equipment WHERE asset_number IS NOT NULL").fetchall()
    pats = build_patterns([r[0] for r in rows])
    _KNOWN.update(t=time.time(), pats=pats); return pats

def _pat(text):
    return re.compile(r"(?<![A-Z0-9])" + r"[\s\-_/.]*".join(re.escape(c.upper()) for c in re.findall(r"[A-Za-z0-9]+", text)) + r"(?![A-Z0-9])")

def build_patterns(assets):
    """[(inventory asset number, regex)].  An inventory cell with TWO numbers ('46250908 / 625091') also matches by EITHER number alone
    (the match still points to the whole cell). A part is only used when every part has 4+ letters/digits, so '50/51' style cells are not split."""
    pats, seen = [], set()
    for a in assets:
        a = str(a).strip(); k = skey(a)
        if a.upper() in PLACEHOLDERS or len(k) < 3 or k in seen: continue
        seen.add(k); pats.append((a, _pat(a)))
    for a in list(dict.fromkeys(str(x).strip() for x in assets)):
        parts = [x.strip() for x in re.split(r"\s*[/,&]\s*", a)]
        if len(parts) < 2 or any(len(skey(x)) < 4 for x in parts): continue
        for x in parts:
            if skey(x) not in seen: seen.add(skey(x)); pats.append((a, _pat(x)))
    return pats

def find_serials(text, pats=None):
    """Inventory serial numbers found in a text, in order of appearance. A match inside a longer match (88208 inside 88208-1) is dropped."""
    up = (text or "").upper(); hits = []
    for a, pat in (pats if pats is not None else known_patterns()):
        for m in pat.finditer(up): hits.append((m.start(), m.end(), a))
    keep = [h for h in hits if not any(o is not h and o[0] <= h[0] and h[1] <= o[1] and (o[1] - o[0]) > (h[1] - h[0]) for o in hits)]
    out = []
    for s, _, a in sorted(keep):
        if a not in out: out.append(a)
    return out

def read_pdf_text(path):
    from pypdf import PdfReader
    r = PdfReader(path)
    if r.is_encrypted: raise ValueError("password protected PDF")
    if len(r.pages) > MAX_PAGES: raise ValueError("more than %d pages" % MAX_PAGES)
    out = []
    for p in r.pages:
        try: t = p.extract_text(extraction_mode="layout") or ""     # keeps 'label   value' rows apart; plain mode glued 'WS-2405007Identification/Serial Number' together
        except TypeError: t = p.extract_text() or ""                # very old pypdf
        except Exception: t = ""
        out.append(re.sub(r"[ \t]{3,}", "  ", re.sub(r"[\ue000-\uf8ff]", " ", t)))
    return out

def summarize(texts):
    """Tools (serial numbers) found in the pages, for the vendor to see. Nothing here decides which report belongs to which DN."""
    pats = known_patterns(); tools, no_serial, no_text = [], 0, 0
    for t in texts:
        if not t.strip(): no_text += 1
        s = find_serials(t, pats)
        if not s: no_serial += 1
        for a in s:
            if a not in tools: tools.append(a)
    return {"tools": tools, "no_serial_pages": no_serial, "no_text_pages": no_text}

# ------------------------------------------------------------------ retention
def cleanup(now=None):
    """Delete reports that expired more than RETENTION_MONTHS ago (PDF file + text + tool rows + row) and old sessions."""
    cutoff = add_months(now or today(), -RETENTION_MONTHS).isoformat(); n = 0
    with connect() as conn:
        for _id, path in conn.execute("SELECT id, stored_path FROM inspection_files WHERE expiry_date < %s", (cutoff,)).fetchall():
            drop_report(conn, _id, path); n += 1
        conn.execute("DELETE FROM vendor_sessions WHERE expires_at < %s", (int(time.time()),))
    return {"files": n}

def cleanup_loop():
    while True:
        try:
            r = cleanup()
            if r["files"]: print("cleanup: deleted %d expired report file(s)" % r["files"])
        except Exception as ex: print("cleanup failed:", ex, file=sys.stderr)
        time.sleep(6 * 3600)

# ------------------------------------------------------------------ multipart (the cgi module is gone in new Python versions)
def parse_multipart(body, ctype):
    m = re.search(r'boundary=(?:"([^"]+)"|([^;]+))', ctype or "")
    if not m: return {}, []
    b = ("--" + (m.group(1) or m.group(2)).strip()).encode(); fields, files = {}, []
    for part in body.split(b)[1:]:
        if part.startswith(b"--"): break
        part = part[2:] if part.startswith(b"\r\n") else part
        head, _, data = part.partition(b"\r\n\r\n"); data = data[:-2] if data.endswith(b"\r\n") else data
        h = head.decode("utf-8", "replace"); nm = re.search(r'name="([^"]*)"', h); fn = re.search(r'filename="([^"]*)"', h)
        if not nm: continue
        if fn:
            if fn.group(1) or data: files.append({"field": nm.group(1), "filename": fn.group(1), "data": data})
        else: fields[nm.group(1)] = data.decode("utf-8", "replace")
    return fields, files

def process_pdf(user, name, data, typ, perf, exp, res):
    """-> (status, message, summary). Reads every page of the PDF, stores the file, its text and the tool rows read from the certificates.
    perf / exp (typed by the vendor) are only a fallback: dates found inside the PDF win."""
    if not data.startswith(b"%PDF"): return ("error", "not a PDF file", None)
    if len(data) > MAX_FILE: return ("error", "file is bigger than %d MB" % (MAX_FILE // 1048576), None)
    sha = hashlib.sha256(data).hexdigest()
    with connect() as conn:
        dup = conn.execute("SELECT id, uploaded_at FROM inspection_files WHERE sha256 = %s", (sha,)).fetchone()
    if dup: return ("skipped", "already uploaded on %s (same file)" % d2s(dup[1]), None)
    rel = "uploads/%s.pdf" % secrets.token_hex(12); path = os.path.join(STORE, rel)
    with open(path, "wb") as fh: fh.write(data)
    try: texts = read_pdf_text(path)
    except Exception as ex:
        delete_file(rel); return ("error", "could not read this PDF (%s)" % ex, None)
    summ = summarize(texts)
    try: found = ii.parse_pdf(path)
    except Exception as ex:
        found = []; print("certificate parsing failed:", type(ex).__name__, ex, file=sys.stderr)
    summ["items"] = len(found); summ["review"] = sum(1 for i in found if i["review"]); summ["damaged"] = sum(1 for i in found if i["tool_status"] == "DAMAGED")
    dates = [i["inspection_date"] for i in found if i["inspection_date"]]; dues = [i["due_date"] for i in found if i["due_date"]]
    perf = min(dates) if dates else perf
    if not perf:        # a report is never refused for this (damaged-tool reports too): saved with today's date, clearly marked, so the office can check the PDF
        perf = today(); summ["date_from_upload"] = True
    exp = max(dues) if dues else (exp or perf + datetime.timedelta(days=DEFAULT_VALID_DAYS))   # file is deleted only after its LAST tool has expired
    res = "FAIL" if any(i["result"] == "FAIL" or i["tool_status"] == "DAMAGED" for i in found) else (res or ("PASS" if found else "REVIEW"))   # nothing could be read = 'REVIEW', never a PASS
    pats = known_patterns(); matcher = lambda s: find_serials(s, pats)
    with connect() as conn:
        fid = conn.execute("INSERT INTO inspection_files (vendor_id, original_name, stored_path, sha256, pages, inspection_type, performed_on, expiry_date, result, summary) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                           (user["id"], os.path.basename(name)[:200], rel, sha, len(texts), typ, perf.isoformat(), exp.isoformat(), res, json.dumps(summ))).fetchone()[0]
        for i, t in enumerate(texts, 1):
            t = t[:MAX_TEXT]; conn.execute("INSERT INTO inspection_pages (file_id, page_no, text, text_key) VALUES (%s,%s,%s,%s)", (fid, i, t, skey(t)))
        ii.save_items(conn, fid, found, matcher)
        lk = None
        if LINK_ON:
            ar = conn.execute("SELECT auto_apply FROM vendor_users WHERE id = %s", (user["id"],)).fetchone()
            lk = il.safe_link(conn, fid, typ, user.get("display_name"), user.get("username"), rel, bool(ar and ar[0]))
    msg = "%d page(s), %d tool(s) read" % (len(texts), len(found)) + (", %d need review" % summ["review"] if summ["review"] else "") + (", %d DAMAGED" % summ["damaged"] if summ["damaged"] else "")
    if not found: msg += " - no certificate layout recognised" + ("" if not summ.get("date_from_upload") else ", saved with today's date")
    elif summ.get("date_from_upload"): msg += " - inspection date not readable, saved with today's date"
    if summ.get("no_text_pages") and summ["no_text_pages"] == len(texts): msg += " - the PDF is a scanned picture, no text could be read (needs a text PDF or OCR)"
    if lk: msg += il.describe(lk)
    return ("ok", msg, summ)

def reparse():
    """Read the tool rows again from the stored PDFs, for files uploaded before inspection_items existed or before comments / tool condition were read (comments IS NULL)."""
    n = t = 0; pats = known_patterns(); matcher = lambda s: find_serials(s, pats)
    with connect() as conn:
        rows = conn.execute("SELECT f.id, f.stored_path FROM inspection_files f WHERE NOT EXISTS (SELECT 1 FROM inspection_items i WHERE i.file_id = f.id) OR EXISTS (SELECT 1 FROM inspection_items i WHERE i.file_id = f.id AND i.comments IS NULL) ORDER BY f.id").fetchall()
        for fid, rel in rows:
            p = os.path.abspath(os.path.join(STORE, rel))
            if not os.path.isfile(p): print("missing file:", rel); continue
            try: found = ii.parse_pdf(p)
            except Exception as ex: print("file %s: could not parse (%s)" % (fid, ex)); continue
            conn.execute("DELETE FROM inspection_items WHERE file_id = %s", (fid,))      # rows are only ever written by the parser, nothing typed by a person is lost
            ii.save_items(conn, fid, found, matcher); n += 1; t += len(found)
    return {"files_checked": n, "tools_read": t}

def relink(ids=None):
    """Links files uploaded BEFORE the inventory link existed (or whose link was skipped). Reads their tool rows again if needed, then links.
    What is already linked is skipped, so it is safe to run again. ids = list of file ids, or None for all files."""
    if not LINK_ON: sys.exit("inventory tables not found")
    print(reparse())
    with connect() as conn:
        pats = known_patterns(); fixed = 0       # tools whose serial was 'not found' before may match now (e.g. one of two numbers in an inventory cell)
        for iid, ser, notes in conn.execute("SELECT id, serial_number, review_notes FROM inspection_items WHERE matched_asset IS NULL AND coalesce(serial_number, '') <> ''").fetchall():
            hit = find_serials(ser, pats)
            if hit:
                conn.execute("UPDATE inspection_items SET matched_asset = %s, review_notes = %s WHERE id = %s", (hit[0], "; ".join(n for n in (notes or "").split("; ") if n and n != il.NO_INVENTORY), iid)); fixed += 1
        if fixed: print("serials matched to the inventory now:", fixed)
        q = ("SELECT f.id, f.inspection_type, f.stored_path, u.display_name, u.username, u.auto_apply FROM inspection_files f JOIN vendor_users u ON u.id = f.vendor_id "
             + ("WHERE f.id = ANY(%s) " if ids else "") + "ORDER BY f.id")
        for fid, typ, rel, dn, un, auto in conn.execute(q, (ids,) if ids else None).fetchall():
            st = il.safe_link(conn, fid, typ, dn, un, rel, bool(auto))
            print("file %s (%s, %s):%s" % (fid, typ, un, il.describe(st) or " nothing to link"))

# ------------------------------------------------------------------ pages
CSS = """:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;font:15px/1.5 Arial,Helvetica,sans-serif;background:#f2f4f7;color:#111}
header{background:#fff;border-bottom:3px solid #0b5cad;padding:10px 20px;display:flex;align-items:center;gap:16px}header img{height:38px}
header h1{font-size:18px;margin:0 auto 0 0}header form{margin:0}main{max-width:1150px;margin:20px auto;padding:0 16px}
.card{background:#fff;border:1px solid #d5d9e0;border-radius:8px;padding:18px 20px;margin-bottom:18px}h2{margin:0 0 12px;font-size:17px}
label{display:block;font-weight:700;margin:10px 0 3px;font-size:13px}input[type=text],input[type=password],input[type=date],select,input[type=file]{width:100%;max-width:420px;padding:8px;border:1px solid #9aa3af;border-radius:5px;font:inherit;background:#fff}
button,.btn{display:inline-block;padding:8px 18px;border:1px solid #0b5cad;background:#0b5cad;color:#fff;border-radius:5px;font:inherit;cursor:pointer;text-decoration:none}
button.sec,.btn.sec{background:#fff;color:#0b5cad}button.red{background:#fff;color:#b00020;border-color:#b00020}table{border-collapse:collapse;width:100%}
th,td{border:1px solid #cfd4dc;padding:6px 9px;text-align:left;vertical-align:top;font-size:14px}th{background:#eef1f5}.ok{color:#116611;font-weight:700}.warn{color:#b26a00;font-weight:700}.bad{color:#b00020;font-weight:700}
.msg{padding:10px 14px;border-radius:6px;margin-bottom:14px}.msg.e{background:#fdecea;border:1px solid #b00020}.msg.g{background:#e8f5e9;border:1px solid #2e7d32}small,.hint{color:#555;font-size:12.5px}.row2{display:flex;gap:18px;flex-wrap:wrap}
table.in th,table.in td{font-size:12.5px;padding:3px 6px}"""
def layout(title, body, user=None):
    out = ("<form method='post' action='/logout'><span style='margin-right:10px'>%s</span><button class='sec'>Log out</button></form>" % e(user["display_name"])) if user else ""
    img = ("<img src='data:image/png;base64,%s' alt=''>" % LOGO) if LOGO else ""
    return ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>%s</title><style>%s</style></head><body>"
            "<header>%s<h1>Wellserve Vendor Portal &mdash; Inspection Reports</h1>%s</header><main>%s</main></body></html>" % (e(title), CSS, img, out, body)).encode("utf-8")

def login_page(msg=""):
    m = ("<div class='msg e'>%s</div>" % e(msg)) if msg else ""
    return layout("Vendor login", """<div class='card' style='max-width:420px;margin:40px auto'><h2>Login</h2>%s<form method='post' action='/login'>
<label>Username</label><input type='text' name='username' autocomplete='username' autofocus required><label>Password</label><input type='password' name='password' autocomplete='current-password' required>
<p><button>Log in</button></p></form></div>""" % m)

def status_of(expiry, t=None):
    t = t or today(); ex = parse_date(d2s(expiry))
    if ex is None: return ("-", "")
    if ex >= t: return ("Valid until %s" % ex.isoformat(), "ok")
    return ("Expired %s &mdash; auto-deletes %s" % (ex.isoformat(), add_months(ex, RETENTION_MONTHS).isoformat()), "bad")

def tools_text(summary):
    try: s = json.loads(summary or "{}")
    except ValueError: s = {}
    tools = s.get("tools") or []; txt = ", ".join(tools[:10]) + (" +%d more" % (len(tools) - 10) if len(tools) > 10 else "")
    extra = []
    if s.get("date_from_upload"): extra.append("inspection date could not be read: upload date used, please check the PDF")
    if s.get("no_text_pages"): extra.append("%d page(s) have no readable text (scanned)" % s["no_text_pages"])
    return (e(txt) if txt else "<span class='warn'>no tool serial number found</span>") + ("<br><small>%s</small>" % e("; ".join(extra)) if extra else "")

def items_html(items):
    """The tools read from the certificates: serial, description, inspection date, due date, result, tool condition."""
    tr = ""
    for serial, tool, insp, due, result, notes, _desc, cond, comments in items:
        st, cls = status_of(due)
        rc = {"PASS": "ok", "FAIL": "bad"}.get(result or "", "warn")
        cc = {"OK": "ok", "DAMAGED": "bad"}.get(cond or "", "warn")
        tr += ("<tr><td>%s</td><td>%s</td><td>%s</td><td class='%s'>%s</td><td class='%s'>%s</td><td class='%s'>%s%s</td></tr>"
               % (e(serial) or "?", e(tool), e(d2s(insp)), cls, e(d2s(due)) or "?", rc, e(result or "?"), cc, e(cond or "?"),
                  ("<br><small>%s</small>" % e(comments)) if comments else ""))
        if notes: tr += "<tr><td colspan='6' class='warn'>check: %s</td></tr>" % e(notes)
    return ("<table class='in'><tr><th>Serial No</th><th>Tool</th><th>Inspected</th><th>Due date</th><th>Result</th><th>Tool condition (comments)</th></tr>%s</table>" % tr) if tr else ""

def dashboard_page(user, conn, msg="", kind="g"):
    m = ("<div class='msg %s'>%s</div>" % (kind, e(msg))) if msg else ""
    opts = "".join("<option value='%s'>%s</option>" % (k, v) for k, v in TYPES)
    up = """<div class='card'><h2>Upload inspection reports (PDF)</h2><form method='post' action='/upload' enctype='multipart/form-data'><div class='row2'>
<div><label>Report type</label><select name='type'>%s</select></div><div><label>Inspection date (optional)</label><input type='date' name='performed_on'>
<div class='hint'>Only used if the PDF has no readable date</div></div>
<div><label>Valid until (optional)</label><input type='date' name='expiry_date'><div class='hint'>Only used if the PDF has no readable due date</div></div></div>
<label>PDF files &mdash; you can select many at once (up to %d files)</label><input type='file' name='file' accept='application/pdf,.pdf' multiple required>
<p class='hint'>The system reads the dates, tool description, serial number, inspection description and result from inside the PDFs itself; you do not need to type anything. Check the table below after uploading.</p><p><button>Upload</button></p></form></div>""" % (opts, MAX_FILES)
    rows = conn.execute("SELECT id, original_name, inspection_type, performed_on, expiry_date, result, pages, summary FROM inspection_files WHERE vendor_id = %s ORDER BY id DESC LIMIT 500", (user["id"],)).fetchall()
    its = ii.load_items(conn, [r[0] for r in rows])
    tr = ""
    for _id, nm, typ, perf, exp, res, pg, summ in rows:
        st, cls = status_of(exp)
        tr += ("<tr><td>%s<br><small>%s page(s) &middot; %s &middot; uploaded result %s</small></td><td>%s</td><td class='%s'>%s</td><td><a href='/file?id=%s' target='_blank'>View PDF</a></td>"
               "<td><form method='post' action='/delete' onsubmit=\"return confirm('Delete this file and its reports?')\"><input type='hidden' name='id' value='%s'><button class='red'>Delete</button></form></td></tr>"
               % (e(nm), pg, e(typ), e(res), items_html(its.get(_id) or []) or tools_text(summ), cls, st, _id, _id))
    lst = ("<table><tr><th>File</th><th>Tools read from the PDF</th><th>Status (last tool)</th><th></th><th></th></tr>%s</table>" % tr) if tr else "<p>No reports uploaded yet.</p>"
    note = "<p class='hint'>Expired reports stay here for %d months after their last tool's due date and are then deleted automatically.</p>" % RETENTION_MONTHS
    return layout("My reports", m + up + "<div class='card'><h2>My uploaded files</h2>" + lst + note + "</div>", user)

def result_page(user, results):
    tr = ""
    for name, st, msg, summ in results:
        cls = {"ok": "ok", "skipped": "warn", "error": "bad"}[st]
        tr += "<tr><td>%s</td><td class='%s'>%s</td><td>%s</td><td>%s</td></tr>" % (e(name), cls, {"ok": "Saved", "skipped": "Skipped", "error": "Not saved"}[st], e(msg), tools_text(json.dumps(summ)) if summ else "")
    n_ok = sum(1 for r in results if r[1] == "ok")
    return layout("Upload result", "<div class='card'><h2>Upload result: %d of %d file(s) saved</h2><table><tr><th>File</th><th>Status</th><th>Details</th><th>Inventory tools found inside</th></tr>%s</table>"
                  "<p><a class='btn' href='/'>Back</a></p></div>" % (n_ok, len(results), tr), user)

# ------------------------------------------------------------------ HTTP
FAILS = {}
class H(BaseHTTPRequestHandler):
    server_version = "VendorPortal"
    def log_message(self, fmt, *a): pass
    def send_body(self, code, body, ctype="text/html; charset=utf-8", headers=()):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body))); self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in headers: self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def redirect(self, url, headers=()): self.send_body(303, b"", headers=[("Location", url)] + list(headers))
    def user(self):
        c = SimpleCookie(self.headers.get("Cookie", "")); tok = c.get("vp_session")
        if not tok: return None
        with connect() as conn:
            r = conn.execute("SELECT u.id, u.username, u.display_name FROM vendor_sessions s JOIN vendor_users u ON u.id = s.vendor_id WHERE s.token_hash = %s AND s.expires_at > %s AND u.active",
                             (hashlib.sha256(tok.value.encode()).hexdigest(), int(time.time()))).fetchone()
        return {"id": r[0], "username": r[1], "display_name": r[2]} if r else None
    def same_origin(self):
        o = self.headers.get("Origin"); return (not o) or urlparse(o).netloc == self.headers.get("Host")
    def form(self):
        n = int(self.headers.get("Content-Length") or 0)
        return {k: v[0] for k, v in parse_qs(self.rfile.read(min(n, 1 << 20)).decode("utf-8", "replace")).items()}
    def do_GET(self):
        try:
            u = urlparse(self.path); q = parse_qs(u.query); user = self.user()
            if u.path == "/login": return self.send_body(200, login_page())
            if not user: return self.redirect("/login")
            if u.path == "/":
                with connect() as conn: return self.send_body(200, dashboard_page(user, conn, (q.get("m") or [""])[0], (q.get("k") or ["g"])[0]))
            if u.path == "/file":
                with connect() as conn: r = conn.execute("SELECT stored_path, original_name FROM inspection_files WHERE id = %s AND vendor_id = %s", (q.get("id", [""])[0], user["id"])).fetchone()
                p = os.path.abspath(os.path.join(STORE, r[0])) if r else ""
                if not r or not p.startswith(STORE + os.sep) or not os.path.isfile(p): return self.send_body(404, layout("Not found", "<div class='card'>File not found.</div>", user))
                return self.send_body(200, open(p, "rb").read(), "application/pdf", [("Content-Disposition", 'inline; filename="%s"' % re.sub(r'[^A-Za-z0-9._-]+', "_", r[1] or "report.pdf"))])
            self.send_body(404, layout("Not found", "<div class='card'>Page not found.</div>", user))
        except Exception as ex: self.fail(ex)
    def do_POST(self):
        try:
            if not self.same_origin(): return self.send_body(403, b"Forbidden")
            u = urlparse(self.path)
            if u.path == "/login": return self.login()
            user = self.user()
            if u.path == "/logout":
                c = SimpleCookie(self.headers.get("Cookie", "")); tok = c.get("vp_session")
                if tok:
                    with connect() as conn: conn.execute("DELETE FROM vendor_sessions WHERE token_hash = %s", (hashlib.sha256(tok.value.encode()).hexdigest(),))
                return self.redirect("/login", [("Set-Cookie", "vp_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")])
            if not user: return self.redirect("/login")
            if u.path == "/upload": return self.upload(user)
            if u.path == "/delete": return self.delete(user)
            self.send_body(404, b"Not found")
        except Exception as ex: self.fail(ex)
    def fail(self, ex):
        print("error:", type(ex).__name__, ex, file=sys.stderr)
        local = self.client_address[0] in ("127.0.0.1", "::1")
        self.send_body(500, layout("Error", "<div class='card'><h2>Something went wrong</h2><p>%s</p><p><a href='/'>Back</a></p></div>" % e((type(ex).__name__ + ": " + str(ex)) if local else "Please try again or contact the office.")))
    def login(self):
        f = self.form(); name = (f.get("username") or "").strip().lower(); key = (self.client_address[0], name); fl = FAILS.get(key, (0, 0))
        if fl[0] >= 5 and time.time() < fl[1]: return self.send_body(429, login_page("Too many wrong attempts. Wait one minute and try again."))
        with connect() as conn:
            r = conn.execute("SELECT id, password_hash FROM vendor_users WHERE lower(username) = %s AND active", (name,)).fetchone()
            if not r or not check_pw(f.get("password") or "", r[1]):
                FAILS[key] = (fl[0] + 1, time.time() + 60); return self.send_body(401, login_page("Wrong username or password."))
            tok = secrets.token_urlsafe(32)
            conn.execute("INSERT INTO vendor_sessions (token_hash, vendor_id, expires_at) VALUES (%s, %s, %s)", (hashlib.sha256(tok.encode()).hexdigest(), r[0], int(time.time()) + SESSION_SECONDS))
        FAILS.pop(key, None)
        self.redirect("/", [("Set-Cookie", "vp_session=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict" % (tok, SESSION_SECONDS))])
    def upload(self, user):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD: return self.redirect("/?k=e&m=" + quote("Upload is too big (max %d MB in one go). Upload in smaller batches." % (MAX_UPLOAD // 1048576)))
        fields, files = parse_multipart(self.rfile.read(n), self.headers.get("Content-Type"))
        files = [f for f in files if f["field"] == "file" and f["filename"]]
        typ = fields.get("type"); perf = parse_date(fields.get("performed_on")); exp = parse_date(fields.get("expiry_date"))
        bad = lambda m: self.redirect("/?k=e&m=" + quote(m))
        if not files: return bad("Please choose at least one PDF file.")
        if len(files) > MAX_FILES: return bad("Too many files (max %d in one upload)." % MAX_FILES)
        if typ not in dict(TYPES): return bad("Please choose the report type.")
        if perf and exp and exp < perf: return bad("'Valid until' cannot be before the inspection date.")
        results = []
        for f in files:
            try: st, msg, summ = process_pdf(user, f["filename"], f["data"], typ, perf, exp, None)
            except Exception as ex: st, msg, summ = "error", "%s: %s" % (type(ex).__name__, ex), None
            results.append((f["filename"], st, msg, summ))
        self.send_body(200, result_page(user, results))
    def delete(self, user):
        f = self.form()
        with connect() as conn:
            r = conn.execute("SELECT id, stored_path FROM inspection_files WHERE id = %s AND vendor_id = %s", (f.get("id"), user["id"])).fetchone()
            if r:
                if LINK_ON: il.unlink_file(conn, r[0])      # puts back the previous inspection date in the inventory
                drop_report(conn, r[0], r[1])
        self.redirect("/?m=File+deleted")

# ------------------------------------------------------------------ command line
def cli(argv):
    cmd = argv[0]; init_db()
    if cmd == "cleanup": print(cleanup()); return
    if cmd == "reparse": print(reparse()); return
    if cmd == "users":
        with connect() as conn:
            auto = "auto_apply" if LINK_ON else "false"
            for u, d, a, au in conn.execute("SELECT username, display_name, active, %s FROM vendor_users ORDER BY username" % auto).fetchall():
                print("%-20s %-30s %-9s inventory auto-apply: %s" % (u, d, "active" if a else "DISABLED", "ON" if au else "off (office approves)"))
        return
    if cmd == "relink":
        relink([int(x) for x in argv[1:] if x.isdigit()] or None); return
    if cmd == "pending":
        if not LINK_ON: sys.exit("inventory tables not found")
        with connect() as conn:
            for i, v, a, k, t, p, d, res, rem in il.pending(conn): print("#%-5s %-12s %-14s %-22s %-10s inspected %s due %s %s\n        %s" % (i, v, a, k, t, p, d, res, (rem or "")[:150]))
        return
    if len(argv) < 2: sys.exit("username missing")
    name = argv[1].strip().lower()
    with connect() as conn:
        if cmd == "adduser":
            disp = argv[2] if len(argv) > 2 else name; pw = getpass.getpass("Password (min 8 characters): ")
            if len(pw) < 8 or pw != getpass.getpass("Repeat password: "): sys.exit("Passwords do not match or are shorter than 8 characters.")
            conn.execute("INSERT INTO vendor_users (username, display_name, password_hash) VALUES (%s,%s,%s)", (name, disp, hash_pw(pw))); print("user created:", name)
        elif cmd == "passwd":
            pw = getpass.getpass("New password (min 8 characters): ")
            if len(pw) < 8 or pw != getpass.getpass("Repeat password: "): sys.exit("Passwords do not match or are shorter than 8 characters.")
            conn.execute("UPDATE vendor_users SET password_hash = %s WHERE lower(username) = %s", (hash_pw(pw), name)); conn.execute("DELETE FROM vendor_sessions WHERE vendor_id IN (SELECT id FROM vendor_users WHERE lower(username) = %s)", (name,)); print("password changed")
        elif cmd == "autoapply":
            if not LINK_ON: sys.exit("inventory tables not found")
            on = (argv[2].lower() if len(argv) > 2 else "")
            if on not in ("on", "off"): sys.exit("usage: autoapply <username> on|off")
            print("changed" if il.set_auto(conn, name, on == "on") else "no such user", name, on)
        elif cmd in ("approve", "reject"):
            if not LINK_ON: sys.exit("inventory tables not found")
            for rid in argv[1:]:
                if not rid.isdigit(): sys.exit("report id must be a number (see: pending)")
                print("#" + rid, (il.approve if cmd == "approve" else il.reject)(conn, int(rid), "office (command line)"))
        elif cmd in ("disable", "enable"):
            conn.execute("UPDATE vendor_users SET active = %s WHERE lower(username) = %s", (cmd == "enable", name)); print(cmd + "d:", name)
        else: sys.exit("unknown command")

if __name__ == "__main__":
    if len(sys.argv) > 1: cli(sys.argv[1:])
    else:
        init_db(); threading.Thread(target=cleanup_loop, daemon=True).start()
        print("Vendor portal: http://localhost:%d   (reports folder: %s)" % (PORT, STORE)); ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()

