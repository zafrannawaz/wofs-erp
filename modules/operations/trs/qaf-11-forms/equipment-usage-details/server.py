"""Local print server for QAF-11-035 'Equipment Used During Job' (Equipment Usage details)  (stand-alone form: nothing is saved, nothing is linked to any other form or database).
Run:  python server.py     then open http://localhost:8006
Needs: Python 3.9+, `pip install lxml`, and LibreOffice (soffice) installed.
Save: POST /api/save adds each row's Total Operating Hrs to trs_mpi.equipment.hours (the HOURS column of the MPI sheet) - see save_usage().
GET /api/jobs, /api/dn?job=<Job No>  ->  (read-only) Equipment Description + Serial No of the Delivery Tickets saved for that job (database trs, table delivery_tickets).
   Password: set  $env:PGPASSWORD  in the same PowerShell first.  The Job No is only used to fetch these rows; it is never printed.
POST /print (JSON) -> PDF shown in the browser | POST /pdf -> PDF download | POST /docx -> filled Word file.   All made from the ORIGINAL QA template.
"""
import json, os, re, shutil, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from fill_usage import fill

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "QAF-11-035_template.docx")
PORT = int(os.environ.get("PORT", "8006"))
HOST = os.environ.get("HOST", "0.0.0.0")
SOFFICE = os.environ.get("SOFFICE") or shutil.which("soffice") or shutil.which("libreoffice") or r"C:\Program Files\LibreOffice\program\soffice.exe"
PG_DSN = os.environ.get("ERP_MPI_DSN", "host=localhost dbname=trs_mpi user=postgres")      # inventory (only to keep serials like '46250908 / 625091' in one piece)
TRS_DSN = os.environ.get("ERP_TRS_DSN", "host=localhost dbname=trs user=postgres")          # saved DNs
RO = "-c default_transaction_read_only=on"
LOCK = threading.Lock()          # LibreOffice runs one conversion at a time

def safe(s, default):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(s or "")).strip("-")
    return s[:40] or default

def file_stem(d):
    return "Equipment_Usage_%s_%s" % (safe(d.get("rig_name"), "NoRig"), safe(d.get("date"), "NoDate"))

# ---------------------------------------------------------------- DN link (read-only)
def _skey(s): return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())

def _protected_serials():
    """Inventory serials that themselves contain a separator ('46250908 / 625091'): they must not be cut in two."""
    try:
        import psycopg
        with psycopg.connect(PG_DSN, connect_timeout=3, options=RO) as conn:
            return [r[0] for r in conn.execute("SELECT DISTINCT asset_number FROM equipment WHERE asset_number ~ '[/,&+;]'").fetchall()]
    except Exception: return []

def split_serials(cell, protected=()):
    """One DN serial cell can hold several serials ('WS 6002, WS 6003' / 'WS 6002 / WS 6003' / two lines) -> one entry each."""
    s, keep = str(cell or ""), {}
    for i, a in enumerate(sorted(protected, key=len, reverse=True)):
        tok = "@@%d@@" % i; new = re.sub(re.escape(str(a).strip()), tok, s, flags=re.I)
        if new != s: keep[tok] = str(a).strip(); s = new
    out, seen = [], set()
    for part in re.split(r"[,;&+/\n]|\band\b", s, flags=re.I):
        part = part.strip()
        for tok, a in keep.items(): part = part.replace(tok, a)
        if part and _skey(part) not in seen: seen.add(_skey(part)); out.append(part)
    return out

def dn_rows(job):
    """-> {'rows': [{description, serial}], 'dns': n}: every DN saved for this job, in DN order; the same tool is listed once."""
    import psycopg
    prot = _protected_serials(); rows, seen, dns = [], set(), 0
    with psycopg.connect(TRS_DSN, connect_timeout=3, options=RO) as conn:
        try:
            found = conn.execute("SELECT del_no, data->'items' FROM delivery_tickets WHERE upper(btrim(job_no)) = upper(btrim(%s)) ORDER BY created_at, id", (job,)).fetchall()
        except Exception as ex:
            if getattr(ex, "sqlstate", None) == "42P01" or "delivery_tickets" in str(ex): return {"rows": [], "dns": 0}     # no DN saved yet
            raise
    for _del, items in found:
        dns += 1
        for it in (json.loads(items) if isinstance(items, str) else items) or []:
            desc = " ".join(str(it.get("description") or "").split())
            sers = split_serials(it.get("serialNo"), prot)
            if not sers and desc: sers = [""]
            for sr in sers:
                key = _skey(sr) or desc.lower()
                if key and key not in seen: seen.add(key); rows.append({"description": desc, "serial": sr})
    return {"rows": rows, "dns": dns}

def list_jobs():
    import psycopg
    with psycopg.connect(TRS_DSN, connect_timeout=3, options=RO) as conn:
        try:
            r = conn.execute("SELECT job_no, (array_agg(data->>'client' ORDER BY updated_at DESC))[1] FROM delivery_tickets GROUP BY job_no ORDER BY max(updated_at) DESC LIMIT 300").fetchall()
        except Exception as ex:
            if getattr(ex, "sqlstate", None) == "42P01" or "delivery_tickets" in str(ex): return []
            raise
    return [{"job_no": a, "client": b or ""} for a, b in r]

# ---------------------------------------------------------------- Save + MPI sheet hours (database trs_mpi)
DDL_USAGE = [
 "CREATE TABLE IF NOT EXISTS equipment_usage (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, job_no TEXT, rig_name TEXT, well_no TEXT, crew_chief TEXT, form_date TEXT, "
 "data JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())",
 # the hours this saved form has added to equipment.hours (so a re-save or delete can take them back exactly)
 "CREATE TABLE IF NOT EXISTS equipment_usage_lines (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, usage_id BIGINT NOT NULL REFERENCES equipment_usage(id) ON DELETE CASCADE, "
 "row_no INTEGER NOT NULL, equipment_id BIGINT NOT NULL REFERENCES equipment(id), hours_applied NUMERIC NOT NULL)",
 "CREATE INDEX IF NOT EXISTS idx_usage_lines_usage ON equipment_usage_lines (usage_id)",
]

def parse_hours(text):
    """'9.25' / '9,5' / '9:30' / '9 hrs' -> number, or None if there is no number."""
    t = str(text or "").strip()
    m = re.search(r"(\d+):(\d{1,2})\b", t)
    if m: return round(int(m.group(1)) + int(m.group(2)) / 60.0, 2)
    m = re.search(r"\d+(?:[.,]\d+)?", t)
    return float(m.group(0).replace(",", ".")) if m else None

def _full(cell):
    ks = {_skey(cell)}
    parts = [x.strip() for x in re.split(r"[/,&+;]", str(cell or ""))]
    if len(parts) > 1 and all(len(_skey(x)) >= 4 for x in parts): ks |= {_skey(x) for x in parts}      # '46250908 / 625091' = either number
    return {k for k in ks if k}

def _digits(k):
    m = re.fullmatch(r"[A-Z]*?(\d{3,})", k); return m.group(1) if m else None

def match_inventory(serial, inv):
    """inv = [(id, asset_number, full_keys)].  Exact serial first; then number-only vs 'WS 601' (like the DN lookup). -> list of (id, asset)."""
    sk = _full(serial)
    if not sk: return []
    hit = [(i, a) for i, a, ks in inv if sk & ks]
    if hit: return hit
    return [(i, a) for i, a, ks in inv if any(_digits(x) and _digits(x) == _digits(y) and (x.isdigit() or y.isdigit()) for x in sk for y in ks)]

def _undo(conn, uid):
    for eid, h in conn.execute("SELECT equipment_id, hours_applied FROM equipment_usage_lines WHERE usage_id = %s", (uid,)).fetchall():
        conn.execute("UPDATE equipment SET hours = GREATEST(COALESCE(hours, 0) - %s, 0), updated_at = now() WHERE id = %s", (h, eid))
    conn.execute("DELETE FROM equipment_usage_lines WHERE usage_id = %s", (uid,))

def save_usage(data):
    """Saves the form (insert, or update when data['id'] is given) and ADDS each row's Total Operating Hrs to the HOURS column of that tool in the MPI sheet
    (trs_mpi.equipment.hours).  A re-save first takes back what this form added before, so the same form never counts twice.
    A row is applied only if it has a serial AND a number in Total Operating Hrs AND the serial matches exactly ONE inventory row."""
    import psycopg
    rows = data.get("rows") or []
    with psycopg.connect(PG_DSN, connect_timeout=3) as conn:                     # one transaction: everything or nothing
        for ddl in DDL_USAGE: conn.execute(ddl)
        uid = data.get("id")
        if uid not in (None, "") and str(uid).isdigit():
            uid = int(uid)
            if not conn.execute("SELECT 1 FROM equipment_usage WHERE id = %s FOR UPDATE", (uid,)).fetchone(): uid = None
            else: _undo(conn, uid)
        else: uid = None
        payload = json.dumps({k: data.get(k) for k in ("job_no", "crew_chief", "rig_name", "date", "well_no", "rows")})
        vals = (data.get("job_no"), data.get("rig_name"), data.get("well_no"), data.get("crew_chief"), data.get("date"), payload)
        if uid is None:
            uid = conn.execute("INSERT INTO equipment_usage (job_no, rig_name, well_no, crew_chief, form_date, data) VALUES (%s,%s,%s,%s,%s,%s::jsonb) RETURNING id", vals).fetchone()[0]
        else:
            conn.execute("UPDATE equipment_usage SET job_no=%s, rig_name=%s, well_no=%s, crew_chief=%s, form_date=%s, data=%s::jsonb, updated_at=now() WHERE id=%s", vals + (uid,))
        inv = [(i, a, _full(a)) for i, a in conn.execute("SELECT id, asset_number FROM equipment WHERE asset_number IS NOT NULL").fetchall()]
        applied, skipped = [], []
        for n, r in enumerate(rows, 1):
            desc, ser, htxt = (r.get("description") or "").strip(), (r.get("serial") or "").strip(), (r.get("hours") or "").strip()
            if not (ser or htxt or desc): continue
            h = parse_hours(htxt)
            if not htxt: continue                                                  # no hours typed: nothing to add
            if h is None or h <= 0: skipped.append({"row": n, "serial": ser, "reason": "Total Operating Hrs has no number"}); continue
            if not ser: skipped.append({"row": n, "serial": "", "reason": "no serial number, so the tool is unknown"}); continue
            m = match_inventory(ser, inv)
            if not m: skipped.append({"row": n, "serial": ser, "reason": "serial not found in the MPI sheet"}); continue
            if len({i for i, _ in m}) > 1: skipped.append({"row": n, "serial": ser, "reason": "serial is in %d MPI sheet rows (%s) - not guessed" % (len(m), ", ".join(sorted({a for _, a in m})[:3]))}); continue
            eid, asset = m[0]
            tot = conn.execute("UPDATE equipment SET hours = COALESCE(hours, 0) + %s, updated_at = now() WHERE id = %s RETURNING hours", (h, eid)).fetchone()[0]
            conn.execute("INSERT INTO equipment_usage_lines (usage_id, row_no, equipment_id, hours_applied) VALUES (%s,%s,%s,%s)", (uid, n, eid, h))
            applied.append({"row": n, "serial": ser, "asset": asset, "hours": h, "total": float(tot)})
    return {"id": uid, "applied": applied, "skipped": skipped}

def list_saved():
    import psycopg
    with psycopg.connect(PG_DSN, connect_timeout=3, options=RO) as conn:
        try: r = conn.execute("SELECT id, form_date, job_no, rig_name, well_no, crew_chief, updated_at FROM equipment_usage ORDER BY id DESC LIMIT 60").fetchall()
        except Exception as ex:
            if getattr(ex, "sqlstate", None) == "42P01" or "equipment_usage" in str(ex): return []
            raise
    return [{"id": a, "date": b or "", "job_no": c or "", "rig_name": d or "", "well_no": e or "", "crew_chief": f or "", "saved": str(g)[:16]} for a, b, c, d, e, f, g in r]

def open_saved(uid):
    import psycopg
    with psycopg.connect(PG_DSN, connect_timeout=3, options=RO) as conn:
        row = conn.execute("SELECT data FROM equipment_usage WHERE id = %s", (uid,)).fetchone()
    if not row: return None
    d = json.loads(row[0]) if isinstance(row[0], str) else row[0]; d["id"] = int(uid); return d

def delete_saved(uid):
    """Deletes the saved form and takes back the hours it had added."""
    import psycopg
    with psycopg.connect(PG_DSN, connect_timeout=3) as conn:
        if not conn.execute("SELECT 1 FROM equipment_usage WHERE id = %s FOR UPDATE", (uid,)).fetchone(): return False
        _undo(conn, uid); conn.execute("DELETE FROM equipment_usage WHERE id = %s", (uid,)); return True

def handle_api(name, qs, body=None):
    """-> (http status, json bytes).  Used by this server and by the QAF-11 hub.  body = the posted JSON (for save / delete)."""
    try:
        if name == "save" and body is not None: return 200, json.dumps(save_usage(body)).encode()
        if name == "delete" and body is not None:
            return (200, b'{"deleted":true}') if str(body.get("id", "")).isdigit() and delete_saved(int(body["id"])) else (404, b'{"error":"saved form not found"}')
        if name == "saved": return 200, json.dumps({"saved": list_saved()}).encode()
        if name == "open":
            d = open_saved(int((qs.get("id", ["0"])[0] or "0")))
            return (200, json.dumps(d).encode()) if d else (404, b'{"error":"saved form not found"}')
        if name == "jobs": return 200, json.dumps({"jobs": list_jobs()}).encode()
        if name == "dn":
            job = (qs.get("job", [""])[0] or "").strip()
            return 200, json.dumps(dn_rows(job) if job else {"rows": [], "dns": 0}).encode()
        return 404, b'{"error":"not found"}'
    except Exception as ex:
        print("DN lookup failed:", type(ex).__name__, ex, file=sys.stderr)
        return 503, json.dumps({"error": "database not reachable (is PGPASSWORD set in the window that runs this server?)", "reason": type(ex).__name__ + ": " + str(ex)}).encode()

def make_docx(data, tmp):
    out = os.path.join(tmp, "usage.docx"); fill(TEMPLATE, data, out); return out

def make_pdf(data):
    with tempfile.TemporaryDirectory() as tmp:
        docx = make_docx(data, tmp)
        with LOCK:
            cmd = [SOFFICE, "--headless", "--norestore", "-env:UserInstallation=" + Path(os.path.join(tmp, "profile")).resolve().as_uri(), "--convert-to", "pdf", "--outdir", tmp, docx]
            subprocess.run(cmd, check=True, capture_output=True, timeout=180)
        with open(os.path.join(tmp, "usage.pdf"), "rb") as f: return f.read()

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype, extra=None):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            code, body = handle_api(u.path[5:], parse_qs(u.query)); return self._send(code, body, "application/json", {"Cache-Control": "no-store"})
        if self.path.split("?")[0] in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f: return self._send(200, f.read(), "text/html; charset=utf-8")
        self._send(404, b"not found", "text/plain")
    def do_POST(self):
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path.startswith("/api/"):
                code, body = handle_api(self.path[5:], {}, data); return self._send(code, body, "application/json", {"Cache-Control": "no-store"})
            stem = file_stem(data)
            if self.path == "/print": return self._send(200, make_pdf(data), "application/pdf", {"Content-Disposition": 'inline; filename="%s.pdf"' % stem})
            if self.path == "/pdf": return self._send(200, make_pdf(data), "application/pdf", {"Content-Disposition": 'attachment; filename="%s.pdf"' % stem})
            if self.path == "/docx":
                with tempfile.TemporaryDirectory() as tmp:
                    with open(make_docx(data, tmp), "rb") as f: body = f.read()
                return self._send(200, body, "application/vnd.openxmlformats-officedocument.wordprocessingml.document", {"Content-Disposition": 'attachment; filename="%s.docx"' % stem})
            self._send(404, b"not found", "text/plain")
        except Exception as ex:
            self._send(500, ("Error: %s: %s" % (type(ex).__name__, ex)).encode("utf-8"), "text/plain; charset=utf-8")

if __name__ == "__main__":
    if not (os.path.exists(SOFFICE) or shutil.which(SOFFICE)): print("WARNING: LibreOffice (soffice) not found - PDF will fail; set $env:SOFFICE", file=sys.stderr)
    print("Equipment Usage details (QAF-11-035): http://localhost:%d" % PORT)
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()
