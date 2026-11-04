"""Local print server for the QAF-002 Delivery Ticket.
Run:  python server.py     then open http://localhost:8000
Needs: Python 3.9+, `pip install lxml`, and LibreOffice (soffice) installed.
POST /print (JSON)  ->  PDF made from the ORIGINAL QA template (layout untouched).
"""
import datetime, html, json, os, re, shutil, subprocess, sys, tempfile, threading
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

def lookup_serial(q):
    q = (q or "").strip()
    if q.upper() in PLACEHOLDERS: return []
    import psycopg   # imported here so printing still works even if psycopg is missing
    with psycopg.connect(PG_DSN, connect_timeout=3, options="-c default_transaction_read_only=on") as conn:
        rows = conn.execute(SERIAL_SQL, (q,)).fetchall()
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
DN_LIST_SQL = ("SELECT del_no, dn_date, data->>'client', jsonb_array_length(COALESCE(data->'items', '[]'::jsonb)), updated_at "
               "FROM delivery_tickets WHERE job_no = %s ORDER BY created_at, id")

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
    lab = [("customer", "Client"), ("rig_name", "Rig"), ("well_no", "Well"), ("date_of_delivery", "Delivery date")]
    sm = " &nbsp;&bull;&nbsp; ".join("<b>%s:</b> %s" % (l, e(info.get(k))) for k, l in lab if info and info.get(k))
    rows = "".join("<tr><td><a href='/?open=%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" %
                   (quote(str(d[0]), safe=""), e(d[0]), e(d[1]), e(d[2]), e(d[3]), e(str(d[4])[:19])) for d in dns)
    body = ("<table><tr><th>Del No (click to open)</th><th>Date</th><th>Client</th><th>Item rows</th><th>Saved at</th></tr>" + rows + "</table>") if dns else \
           "<p>No DN is stored for this job yet. (Only DNs saved with this version of the form are stored; press Save in the DN form.)</p>"
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Job " + e(no) + "</title>"
            "<style>:root{color-scheme:light dark}body{font:15px Arial,sans-serif;margin:16px}table{border-collapse:collapse}"
            "th,td{border:1px solid #888;padding:7px 12px;text-align:left}th{background:#8885}a{font-weight:700}.err{color:#c00;font-weight:700}</style></head><body>"
            "<h2>Job " + e(no) + " - Delivery Tickets</h2><p><a href='/jobs'>&larr; TRS Jobs</a> &nbsp; <a href='/'>Delivery Ticket form</a></p>"
            "<p>" + (sm or "Job not found in the jobs table.") + "</p>" + body + "</body></html>").encode("utf-8")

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
    print("Open http://localhost:8000"); HTTPServer(("0.0.0.0", 8000), H).serve_forever()
