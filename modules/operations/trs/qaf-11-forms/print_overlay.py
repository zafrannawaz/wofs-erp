"""Official print: writes the entered text ONTO the original QA PDF. The original page (logo, lines, labels, footer) is not touched.
Pure Python: pip install pypdf reportlab.
"""
import datetime, io, json, os
from pypdf import PdfReader, PdfWriter
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

HERE = os.path.dirname(os.path.abspath(__file__))
FORMS = json.load(open(os.path.join(HERE, "assets", "forms.json"), encoding="utf8"))
FONT = "Helvetica"

def d_fmt(v):
    try: return datetime.date.fromisoformat(v).strftime("%d-%b-%y")
    except ValueError: return v

def clean(s):                                                     # the built-in PDF font is Latin-1: keep what it can show
    return str(s).replace("\r", " ").replace("\n", " ").encode("cp1252", "replace").decode("cp1252")

def fit(text, width, fs, min_fs=5.5):
    while fs > min_fs and stringWidth(text, FONT, fs) > width: fs -= 0.25
    while len(text) > 1 and stringWidth(text, FONT, fs) > width: text = text[:-1]
    return text, fs

def render(key, values, ratings=None):
    form = FORMS[key]; W, H = form["page"]
    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=(W, H)); c.setFillColorRGB(0, 0, 0)
    for f in form["fields"]:
        v = (values or {}).get(f["id"])
        if v is None or not str(v).strip(): continue
        t = clean(d_fmt(str(v).strip()) if f["kind"] == "date" else str(v).strip())
        t, fs = fit(t, f["x1"] - f["x0"] - 3, f["fs"])
        c.setFont(FONT, fs); c.drawString(f["x0"] + 1.5, H - f["base"], t)
    c.setLineWidth(1.1)
    for r in form["ratings"]:
        if (ratings or {}).get(r["id"]) == r["value"]: c.circle(r["cx"], H - r["cy"], r["r"], stroke=1, fill=0)
    c.save(); buf.seek(0)
    w = PdfWriter(clone_from=os.path.join(HERE, "source", key + ".pdf"))      # page belongs to the writer (needed by pypdf 7+)
    w.pages[0].merge_page(PdfReader(buf).pages[0])
    out = io.BytesIO(); w.write(out)
    return out.getvalue()
