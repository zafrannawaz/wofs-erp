"""ERP launcher: one command starts every module and serves the landing page.
Run:  .\\start_erp.ps1      (or: python launcher.py)     ->  http://localhost:8080
Standard library only. Servers are listed in modules.json (folder, command, port).
"""
import getpass, json, os, re, shlex, socket, subprocess, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = HERE
CFG = json.load(open(os.path.join(HERE, "modules.json"), encoding="utf8"))
LOGS = os.path.join(HERE, "logs"); os.makedirs(LOGS, exist_ok=True)
ENV = dict(os.environ); PROCS = {}; STARTED = {}; LOCK = threading.Lock()
SERVERS = {s["id"]: s for s in CFG["servers"]}

def resolve_port(s):
    p = s.get("port")
    if isinstance(p, int): return p
    if isinstance(p, str) and p.startswith("auto:"):                # read the port from the module's own script
        try:
            m = re.search(r"\bport\b\W{0,40}?(\d{4,5})", open(os.path.join(BASE, s["folder"], p[5:]), encoding="utf-8", errors="ignore").read(), re.I)
            return int(m.group(1)) if m else None
        except OSError: return None
    return None

def from_ps1(path):
    """Reuse what the module's own start script sets: $env:NAME = 'value' lines and the python command (password lines are skipped)."""
    env, cmd = {}, None
    try: lines = open(path, encoding="utf-8", errors="ignore").read().splitlines()
    except OSError: return env, cmd
    for l in (x.strip() for x in lines):
        m = re.match(r"\$env:(\w+)\s*=\s*(.+)$", l)
        if m and not re.search(r"Read-Host|Marshal|SecureString|ConvertFrom|\$", m.group(2)): env[m.group(1)] = m.group(2).strip().strip("'\"")
        elif re.match(r"(python|py)\s+\S+", l, re.I): cmd = l
    return env, cmd

def port_open(port):
    if not port: return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3): return True
    except OSError: return False

def tail(sid, n=6):
    try: return "".join(open(os.path.join(LOGS, sid + ".log"), encoding="utf-8", errors="ignore").readlines()[-n:]).strip()
    except OSError: return ""

def status(sid):
    s = SERVERS[sid]; port = resolve_port(s); p = PROCS.get(sid)
    if not port: return dict(state="noport", port=None, text="Port not found. Set it in modules.json")
    if port_open(port): return dict(state="running", port=port, own=bool(p and p.poll() is None))
    if p and p.poll() is None and time.time() - STARTED.get(sid, 0) < 40: return dict(state="starting", port=port)
    if p and p.poll() is not None: return dict(state="failed", port=port, text=tail(sid))
    return dict(state="stopped", port=port)

def start(sid):
    s = SERVERS[sid]; folder = os.path.join(BASE, s["folder"])
    with LOCK:
        if status(sid)["state"] in ("running", "starting"): return
        if not os.path.isdir(folder): open(os.path.join(LOGS, sid + ".log"), "w").write("Folder not found: %s\n" % folder); PROCS[sid] = subprocess.Popen([sys.executable, "-c", "pass"]); return
        env = dict(ENV); pe, pc = from_ps1(os.path.join(folder, s.get("ps1", "-")))
        env.update(pe); env.update({k: str(v) for k, v in s.get("env", {}).items()}); cmd = pc or s["command"]   # modules.json "env" (e.g. VENDOR_PORT) was ignored before
        parts = [t.strip('"') for t in shlex.split(cmd, posix=False)]
        if parts[0].lower() in ("python", "py", "python3"): parts[0] = sys.executable
        parts.insert(1, "-u")
        log = open(os.path.join(LOGS, sid + ".log"), "w", encoding="utf-8"); log.write("$ %s  (in %s)\n" % (" ".join(parts), folder)); log.flush()
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        PROCS[sid] = subprocess.Popen(parts, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=flags); STARTED[sid] = time.time()

def stop(sid):
    p = PROCS.get(sid)
    if p and p.poll() is None:
        p.terminate()
        try: p.wait(5)
        except subprocess.TimeoutExpired: p.kill()

class H(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="application/json", headers=None):
        b = body if isinstance(body, bytes) else body.encode("utf8")
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        for k, v in (headers or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)
    def logged_in(self): return "erp_session=1" in (self.headers.get("Cookie") or "")
    def page(self, name):
        return self.send(200, open(os.path.join(HERE, name), "rb").read(), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/", "/login"):                                        # login page first (falls back to the hub if login.html is missing)
            return self.page("login.html" if os.path.exists(os.path.join(HERE, "login.html")) else "launcher.html")
        if p in ("/home", "/launcher.html"):                            # the hub itself, only after Sign in
            if not self.logged_in(): return self.send(302, "", headers={"Location": "/"})
            return self.page("launcher.html")
        if p.startswith("/api/") and not self.logged_in(): return self.send(401, '{"error":"sign in required"}')
        if p == "/api/config": return self.send(200, json.dumps({"sections": CFG["sections"], "hosts": {k: v.get("public_host") for k, v in SERVERS.items()}}))
        if p == "/api/status": return self.send(200, json.dumps({sid: status(sid) for sid in SERVERS}))
        self.send(404, "{}")
    def do_POST(self):
        p = self.path
        if p == "/api/login":                                           # TEMPORARY: no user/password check yet, Sign in always succeeds
            try: n = int(self.headers.get("Content-Length") or 0); data = json.loads(self.rfile.read(n) or b"{}")
            except (ValueError, OSError): data = {}
            age = "; Max-Age=2592000" if data.get("remember") else ""     # "Keep me signed in" = 30 days, else until the browser closes
            return self.send(200, '{"ok":true}', headers={"Set-Cookie": "erp_session=1; Path=/; HttpOnly; SameSite=Lax" + age})
        if p == "/api/logout":
            return self.send(200, '{"ok":true}', headers={"Set-Cookie": "erp_session=; Path=/; Max-Age=0"})
        if not self.logged_in(): return self.send(401, '{"error":"sign in required"}')
        if p == "/api/start_all": [start(s) for s in SERVERS]
        elif p == "/api/stop_all": [stop(s) for s in SERVERS]
        elif p.startswith("/api/start/") and p[11:] in SERVERS: start(p[11:])
        elif p.startswith("/api/stop/") and p[10:] in SERVERS: stop(p[10:])
        else: return self.send(404, "{}")
        self.send(200, "{}")
    def log_message(self, *a): pass

def lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as x: x.connect(("10.255.255.255", 1)); return x.getsockname()[0]
    except OSError: return "this-pc-ip"

def main():
    if any(s.get("needs_db") for s in SERVERS.values()) and not os.environ.get("PGPASSWORD"):
        pw = getpass.getpass("PostgreSQL password (user postgres; Enter to skip): ")
        if pw: ENV["PGPASSWORD"] = pw
    so = r"C:\Program Files\LibreOffice\program\soffice.exe"
    if not ENV.get("SOFFICE") and os.path.exists(so): ENV["SOFFICE"] = so
    for sid in SERVERS: start(sid)
    port = CFG.get("hub_port", 8080); srv = ThreadingHTTPServer((CFG.get("hub_host", "0.0.0.0"), port), H)   # 0.0.0.0 = reachable from other PCs on the network
    print("ERP launcher on http://localhost:%d   (other PCs: http://%s:%d)   Ctrl+C stops everything" % (port, lan_ip(), port))
    threading.Timer(1.0, lambda: webbrowser.open("http://localhost:%d" % port)).start()
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        print("Stopping modules..."); [stop(s) for s in SERVERS]

if __name__ == "__main__": main()

