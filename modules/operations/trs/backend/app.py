"""TRS backend: SQLite database + small JSON API for the `jobs` table (standard library only).
Run:  python app.py      -> http://localhost:8001/api/health
Nothing is linked to any other table yet.
"""
import json, os, re, sqlite3, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
DB_DIR = os.path.normpath(os.path.join(HERE, "..", "database"))
DB_PATH = os.environ.get("TRS_DB", os.path.join(DB_DIR, "trs.db"))
SEARCH_COLS = ("job_no", "customer", "rig_name", "well_no", "po_contract_no", "erat_dn_no")

class ApiError(Exception):
    def __init__(self, status, msg): self.status, self.msg = status, msg

def connect():
    con = sqlite3.connect(DB_PATH); con.row_factory = sqlite3.Row; return con

def init_db():
    con = connect(); con.executescript(open(os.path.join(DB_DIR, "schema.sql"), encoding="utf8").read()); con.close()

def job_cols(con, skip=()):
    return [r["name"] for r in con.execute("PRAGMA table_info(jobs)")
            if r["name"] not in ("id", "created_at", "updated_at") + tuple(skip)]

def clean(data, allowed):
    bad = [k for k in data if k not in allowed]
    if bad: raise ApiError(400, "Unknown field(s): " + ", ".join(bad))
    out = {}
    for k, v in data.items():
        v = v.strip() if isinstance(v, str) else v
        out[k] = None if v in ("", None) else str(v)
    return out

def jobs_list(con, q):
    limit = min(int(q.get("limit", 50)), 200); offset = int(q.get("offset", 0)); s = (q.get("q") or "").strip()
    where, args = "", []
    if s:
        where = "WHERE " + " OR ".join(c + " LIKE ?" for c in SEARCH_COLS); args = ["%" + s + "%"] * len(SEARCH_COLS)
    total = con.execute("SELECT COUNT(*) FROM jobs " + where, args).fetchone()[0]
    rows = con.execute("SELECT * FROM jobs %s ORDER BY id DESC LIMIT ? OFFSET ?" % where, args + [limit, offset]).fetchall()
    return 200, {"total": total, "items": [dict(r) for r in rows]}

def job_get(con, job_no):
    r = con.execute("SELECT * FROM jobs WHERE job_no = ?", (job_no,)).fetchone()
    if not r: raise ApiError(404, "Job not found")
    return 200, dict(r)

def job_create(con, d):
    v = clean(d, job_cols(con))
    if not v.get("job_no"): raise ApiError(400, "job_no is required")
    con.execute("INSERT INTO jobs(%s) VALUES(%s)" % (",".join(v), ",".join("?" * len(v))), list(v.values()))
    return 201, job_get(con, v["job_no"])[1]

def job_update(con, job_no, d):
    job_get(con, job_no)
    v = clean(d, job_cols(con, skip=("job_no",)))
    if v: con.execute("UPDATE jobs SET %s, updated_at = datetime('now') WHERE job_no = ?" % ",".join(k + "=?" for k in v), list(v.values()) + [job_no])
    return job_get(con, job_no)

def route(con, method, path, q, body):
    p = path.rstrip("/")
    if p == "/api/health" and method == "GET": return 200, {"ok": True, "db": os.path.basename(DB_PATH)}
    if p == "/api/jobs":
        if method == "GET": return jobs_list(con, q)
        if method == "POST": return job_create(con, body or {})
    m = re.fullmatch(r"/api/jobs/([^/]+)", p)
    if m:
        if method == "GET": return job_get(con, m.group(1))
        if method == "PUT": return job_update(con, m.group(1), body or {})
    raise ApiError(404, "Not found")

class Handler(BaseHTTPRequestHandler):
    def send(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf8")
        self.send_response(status)
        for k, v in (("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(data))),
                     ("Access-Control-Allow-Origin", "*"), ("Access-Control-Allow-Headers", "Content-Type"),
                     ("Access-Control-Allow-Methods", "GET,POST,PUT,OPTIONS")): self.send_header(k, v)
        self.end_headers(); self.wfile.write(data)
    def handle_any(self, method):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}; con = connect()
        try:
            body = None
            if method in ("POST", "PUT"):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not isinstance(body, dict): raise ApiError(400, "JSON object expected")
            status, res = route(con, method, u.path, q, body); con.commit(); self.send(status, res)
        except ApiError as e: con.rollback(); self.send(e.status, {"error": e.msg})
        except json.JSONDecodeError: self.send(400, {"error": "Invalid JSON"})
        except sqlite3.IntegrityError as e:
            con.rollback(); self.send(409, {"error": "job_no already exists" if "UNIQUE" in str(e) else "Invalid data: " + str(e)})
        except Exception: con.rollback(); traceback.print_exc(); self.send(500, {"error": "Server error"})
        finally: con.close()
    def do_GET(self): self.handle_any("GET")
    def do_POST(self): self.handle_any("POST")
    def do_PUT(self): self.handle_any("PUT")
    def do_OPTIONS(self): self.send(204, {})
    def log_message(self, *a): pass

if __name__ == "__main__":
    init_db(); port = int(os.environ.get("PORT", 8001))
    print("TRS API on http://localhost:%d/api/health  (db: %s)" % (port, DB_PATH))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
