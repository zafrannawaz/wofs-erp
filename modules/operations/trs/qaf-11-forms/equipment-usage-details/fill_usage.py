"""Fills the ORIGINAL QAF-11-035 'Equipment Used During Job' (Equipment Usage details) Word template (QAF-11-035_template.docx).
Only text is written into the existing blank cells / on the existing underscore lines; layout, borders, logo, header and footer stay as QA made them.
Needs: pip install lxml.   fill(template_path, data_dict, out_docx_path)

data = {crew_chief, rig_name, date, well_no,
        rows: [{description, serial, started, finished, hours} x up to 15]}      # 'No' is printed (1, 2, 3 ...) for every row that has something in it
"""
import copy, re, zipfile
from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
def q(t): return "{%s}%s" % (W, t)
MAX_ROWS = 15
NBSP = " "

def _clean(s): return " ".join(str(s or "").replace("\r", " ").replace("\n", " ").split())

def _run(text, sz=None, underline=False, rpr=None):
    r = etree.Element(q("r"))
    pr = copy.deepcopy(rpr) if rpr is not None else etree.Element(q("rPr"))
    for tag in ("sz", "szCs"):
        for e in pr.findall("w:" + tag, NS): pr.remove(e)
    if sz:
        etree.SubElement(pr, q("sz")).set(q("val"), str(sz)); etree.SubElement(pr, q("szCs")).set(q("val"), str(sz))
    if underline and pr.find("w:u", NS) is None: etree.SubElement(pr, q("u")).set(q("val"), "single")
    if len(pr): r.append(pr)
    t = etree.SubElement(r, q("t")); t.text = text; t.set(XML_SPACE, "preserve")
    return r

def _center(p):
    ppr = p.find("w:pPr", NS)
    if ppr is None: ppr = etree.Element(q("pPr")); p.insert(0, ppr)
    jc = ppr.find("w:jc", NS)
    if jc is None:
        jc = etree.Element(q("jc")); rpr = ppr.find("w:rPr", NS)
        (ppr.insert(list(ppr).index(rpr), jc) if rpr is not None else ppr.append(jc))
    jc.set(q("val"), "center")

def _fill_line(p, label, value):
    """': ______' that follows the label (Crew Chief / Rig Name / Date / Well #) -> ': ' + the value, underlined, padded to the same length."""
    runs = p.findall("w:r", NS)
    for i, r in enumerate(runs):
        txt = "".join(t.text or "" for t in r.findall("w:t", NS))
        if txt.strip() == label and i + 1 < len(runs):
            nxt = runs[i + 1]; nt = nxt.findall("w:t", NS)[0]; s = nt.text or ""
            m = re.match(r"(\s*:\s*)(_+)", s)
            if not m or not value: return
            width = len(m.group(2)); value = value[:width + 6]
            nt.text = m.group(1); nt.set(XML_SPACE, "preserve")
            nxt.addnext(_run(value + NBSP * max(0, width - len(value)), underline=True, rpr=nxt.find("w:rPr", NS)))
            return

def fill_document(root, d):
    body = root.find("w:body", NS)
    for p in body.findall("w:p", NS):
        for label, key in (("Crew Chief", "crew_chief"), ("Rig Name", "rig_name"), ("Date", "date"), ("Well #", "well_no")):
            _fill_line(p, label, _clean(d.get(key)))
    rows = body.find("w:tbl", NS).findall("w:tr", NS)
    for i, row in enumerate((d.get("rows") or [])[:MAX_ROWS]):
        vals = [_clean(row.get(k)) for k in ("description", "serial", "started", "finished", "hours")]
        if not any(vals): continue
        cells = rows[1 + i].findall("w:tc", NS)
        for tc, v in zip(cells, [str(i + 1)] + vals):
            p = tc.find("w:p", NS); _center(p); p.append(_run(v, sz=20))

def fill(template_path, data, out_path):
    zin = zipfile.ZipFile(template_path)
    root = etree.fromstring(zin.read("word/document.xml")); fill_document(root, data)
    xml = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for it in zin.infolist(): zout.writestr(it, xml if it.filename == "word/document.xml" else zin.read(it.filename))
    return out_path
