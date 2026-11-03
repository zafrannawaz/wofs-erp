"""Local print server for the QAF-002 Delivery Ticket.
Run:  python server.py     then open http://localhost:8000
Needs: Python 3.9+, `pip install lxml`, and LibreOffice (soffice) installed.
POST /print (JSON)  ->  PDF made from the ORIGINAL QA template (layout untouched).
"""
import json, os, shutil, subprocess, sys, tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from fill_template import fill

HERE = os.path.dirname(os.path.abspath(__file__))
SOFFICE = os.environ.get("SOFFICE") or shutil.which("soffice") or shutil.which("libreoffice") \
    or r"C:\Program Files\LibreOffice\program\soffice.exe"

def make_pdf(data):
    with tempfile.TemporaryDirectory() as tmp:
        xlsx = os.path.join(tmp, "ticket.xlsx")
        fill(data, xlsx, os.path.join(HERE, "QAF-002_template.xlsx"))
        cmd = SOFFICE.split() + ["--headless", "--convert-to", "pdf", "--outdir", tmp, xlsx]
        subprocess.run(cmd, check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return open(os.path.join(tmp, "ticket.pdf"), "rb").read()

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = open(os.path.join(HERE, "index.html"), "rb").read()
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        if self.path != "/print": return self.send_error(404)
        try:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            pdf = make_pdf(data)
        except Exception as e:
            print("print failed:", e, file=sys.stderr); return self.send_error(500)
        self.send_response(200); self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(pdf))); self.end_headers(); self.wfile.write(pdf)

if __name__ == "__main__":
    print("Open http://localhost:8000"); HTTPServer(("0.0.0.0", 8000), H).serve_forever()
