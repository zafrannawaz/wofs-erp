"""Local print server for QAF-11-030 'Equipment Maintenance Record'  (stand-alone form: nothing is saved, nothing is linked to any other form or database).
Run:  python server.py     then open https://wofs.bastee.shop/vendor
Needs: Python 3.9+, `pip install lxml`, and LibreOffice (soffice) installed.
POST /print (JSON) -> PDF shown in the browser | POST /pdf -> PDF download | POST /docx -> filled Word file.   All made from the ORIGINAL QA template.
"""
import json, os, re, shutil, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from fill_maint import fill

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "QAF-11-030_template.docx")
PORT = int(os.environ.get("PORT", "8005"))
HOST = os.environ.get("HOST", "0.0.0.0")
SOFFICE = os.environ.get("SOFFICE") or shutil.which("soffice") or shutil.which("libreoffice") or r"C:\Program Files\LibreOffice\program\soffice.exe"
LOCK = threading.Lock()          # LibreOffice runs one conversion at a time

def safe(s, default):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(s or "")).strip("-")
    return s[:40] or default

def file_stem(d):
    return "Maintenance_Record_%s_%s" % (safe(d.get("asset_no"), "NoAsset"), safe(d.get("date_received"), "NoDate"))

def make_docx(data, tmp):
    out = os.path.join(tmp, "record.docx"); fill(TEMPLATE, data, out); return out

def make_pdf(data):
    with tempfile.TemporaryDirectory() as tmp:
        docx = make_docx(data, tmp)
        with LOCK:
            cmd = [SOFFICE, "--headless", "--norestore", "-env:UserInstallation=" + Path(os.path.join(tmp, "profile")).resolve().as_uri(), "--convert-to", "pdf", "--outdir", tmp, docx]
            subprocess.run(cmd, check=True, capture_output=True, timeout=180)
        with open(os.path.join(tmp, "record.pdf"), "rb") as f: return f.read()

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype, extra=None):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f: return self._send(200, f.read(), "text/html; charset=utf-8")
        self._send(404, b"not found", "text/plain")
    def do_POST(self):
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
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
    print("Equipment Maintenance Record (QAF-11-030): http://localhost:%d" % PORT)
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()

