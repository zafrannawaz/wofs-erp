"""QAF-11 forms (Operation Report, Computer Torque Monitoring Report, Service Ticket).
Run:  python qaf11_server.py   ->  https://wofs.bastee.shop/forms      (pip install pypdf reportlab)
The page is the original PDF with input boxes on its blanks. "Print" writes your text onto the original PDF.
"""
import json, os, sys, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util, print_overlay
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
FORMS = print_overlay.FORMS
MENU = ("<!DOCTYPE html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Forms</title>"
        "<body style='font:16px Arial;margin:40px'><p><a href='/f/OR'>Operation Report</a></p><p><a href='/f/CT'>Computer Torque Monitoring Report</a></p><p><a href='/f/ST'>Service Ticket</a></p>__EXTRA_LINKS__</body>")

# --- two separate stand-alone Word-template forms (own folders, own templates; nothing is linked or merged):
#     /f/MR  Equipment Maintenance Record (QAF-11-030)      /f/EU  Equipment Used During Job / Usage details (QAF-11-035)
# They need  pip install lxml  and LibreOffice. If that is missing the other three forms still work and these two are simply not offered.
EXTRA = {}
for _key, _folder, _title in (("MR", "equipment-maintenance-record", "Equipment Maintenance Record"), ("EU", "equipment-usage-details", "Equipment Usage details")):
    try:
        _dir = os.path.join(HERE, _folder); sys.path.insert(0, _dir)
        try:
            _spec = importlib.util.spec_from_file_location("qaf11_" + _key.lower() + "_server", os.path.join(_dir, "server.py"))
            _mod = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_mod)
        finally: sys.path.remove(_dir)
        EXTRA[_key] = (_mod, os.path.join(_dir, "index.html"), _title)
    except Exception as _e: print("NOTE: form %s (%s) not available: %s: %s" % (_key, _folder, type(_e).__name__, _e))
MENU = MENU.replace("__EXTRA_LINKS__", "".join("<p><a href='/f/%s'>%s</a></p>" % (k, v[2]) for k, v in EXTRA.items()))

class H(BaseHTTPRequestHandler):
    def send(self, status, body, ctype):
        b = body if isinstance(body, bytes) else body.encode("utf8")
        self.send_response(status); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        p = self.path.split("?")[0]
        try:
            if p == "/": return self.send(200, MENU, "text/html; charset=utf-8")
            seg = p.strip("/").split("/")            # /f/EU/api/jobs | /f/EU/api/dn?job=...   (read-only, only the Usage form has them)
            if len(seg) == 4 and seg[0] == "f" and seg[1] in EXTRA and seg[2] == "api" and hasattr(EXTRA[seg[1]][0], "handle_api"):
                code, body = EXTRA[seg[1]][0].handle_api(seg[3], parse_qs(urlparse(self.path).query))
                b = body; self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
            if p.startswith("/f/") and p[3:].rstrip("/") in EXTRA:
                return self.send(200, open(EXTRA[p[3:].rstrip("/")][1], "rb").read(), "text/html; charset=utf-8")
            if p.startswith("/f/") and p[3:] in FORMS:
                html = open(os.path.join(HERE, "form.html"), encoding="utf8").read().replace("__KEY__", p[3:]).replace("__TITLE__", FORMS[p[3:]]["title"])
                return self.send(200, html, "text/html; charset=utf-8")
            if p.startswith("/assets/") and os.path.basename(p) in os.listdir(os.path.join(HERE, "assets")):
                name = os.path.basename(p); ct = "image/svg+xml" if name.endswith(".svg") else "application/json"
                return self.send(200, open(os.path.join(HERE, "assets", name), "rb").read(), ct)
            self.send(404, "not found", "text/plain")
        except Exception: traceback.print_exc(); self.send(500, "error", "text/plain")
    def do_POST(self):
        p = self.path
        try:
            if p.startswith("/print/") and p[7:] in FORMS:
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                return self.send(200, print_overlay.render(p[7:], d.get("values"), d.get("ratings")), "application/pdf")
            parts = p.strip("/").split("/")        # /f/MR/print | /f/MR/pdf | /f/MR/docx   |   /f/EU/api/save | delete
            if len(parts) == 4 and parts[0] == "f" and parts[1] in EXTRA and parts[2] == "api" and hasattr(EXTRA[parts[1]][0], "handle_api"):
                code, b = EXTRA[parts[1]][0].handle_api(parts[3], {}, json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}"))
                self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
            if len(parts) == 3 and parts[0] == "f" and parts[1] in EXTRA and parts[2] in ("print", "pdf", "docx"):
                mod = EXTRA[parts[1]][0]; d = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}"); stem = mod.file_stem(d)
                if parts[2] == "docx":
                    import tempfile
                    with tempfile.TemporaryDirectory() as tmp: body = open(mod.make_docx(d, tmp), "rb").read()
                    self.send_response(200); self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                else:
                    body = mod.make_pdf(d); self.send_response(200); self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", '%s; filename="%s.%s"' % ("inline" if parts[2] == "print" else "attachment", stem, "docx" if parts[2] == "docx" else "pdf"))
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            self.send(404, "not found", "text/plain")
        except Exception as e: traceback.print_exc(); self.send(500, "%s: %s" % (type(e).__name__, e), "text/plain")
    def log_message(self, *a): pass

if __name__ == "__main__":
    print("QAF-11 forms on https://wofs.bastee.shop/forms"); ThreadingHTTPServer(("0.0.0.0", 8004), H).serve_forever()

