"""Fill the QA-controlled QAF-034 TPT Job Order (Word) without touching its layout.
Only text inside existing cells is written; header (logo/company), footer (QAF-034 Issue 2 Jan 2023),
borders, shading, fonts, page setup stay identical.
Trips 1-5 use the template's own table. Trips 6+ continue on extra pages built from the SAME header row
and trip row of the template (8 trips per continuation page); the Special Note moves to the last page.
Usage: python fill_tpt.py data.json out.docx
"""
import copy, datetime, json, sys, zipfile
from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
q = lambda t: "{%s}%s" % (W, t)
TEMPLATE = "QAF-034_template.docx"
LEFT = ["client", "clientContact", "instructionRef", "rig", "well"]          # rows 0-4, cell 1
RIGHT = ["date", "requestNo", "jobNo", "transporter", "vendorContact"]       # rows 0-4, cell 4
TRIP_ROW0, FIRST_PAGE_ROWS, CONT_ROWS, MAX_TRIPS = 7, 5, 8, 29

def d_fmt(iso):
    if not iso: return ""
    try: return datetime.date.fromisoformat(iso).strftime("%d-%b-%y")
    except ValueError: return iso

def set_lines(tc, lines, size=None):
    p = tc.find(q("p"))
    for extra in tc.findall(q("p"))[1:]: tc.remove(extra)
    for r in p.findall(q("r")): p.remove(r)
    lines = [l for l in lines if l]
    if not lines: return
    ppr_rpr = p.find(q("pPr") + "/" + q("rPr"))
    for i, text in enumerate(lines):
        r = etree.SubElement(p, q("r"))
        if ppr_rpr is not None: r.append(copy.deepcopy(ppr_rpr))
        if size:
            rpr = r.find(q("rPr"))
            if rpr is None: rpr = etree.Element(q("rPr")); r.insert(0, rpr)
            for s in rpr.findall(q("sz")): rpr.remove(s)
            etree.SubElement(rpr, q("sz")).set(q("val"), str(size))
        if i: etree.SubElement(r, q("br"))
        t = etree.SubElement(r, q("t")); t.text = text
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")

def fill_trip(tr, t, n):
    c = tr.findall(q("tc"))
    if not any(str(v).strip() for k, v in t.items() if k != "srNo"): return
    f = lambda *k: [str(t.get(x) or "").strip() for x in k]
    set_lines(c[0], [str(n)], 20)
    set_lines(c[1], [d_fmt(t.get("startDate")), d_fmt(t.get("endDate"))], 20)
    set_lines(c[2], f("tripType"), 20)
    set_lines(c[3], f("driverName", "driverContact"), 20)
    set_lines(c[4], f("vehicleType", "vehicleNo"), 20)
    set_lines(c[5], f("route"), 20)
    set_lines(c[6], f("elapsed"), 20)
    set_lines(c[7], f("initiatedBy", "approvedBy"), 20)

def page_break_para():
    p = etree.Element(q("p")); ppr = etree.SubElement(p, q("pPr"))
    etree.SubElement(ppr, q("pageBreakBefore"))
    sp = etree.SubElement(ppr, q("spacing"))
    for k, v in (("before", "0"), ("after", "0"), ("line", "20"), ("lineRule", "exact")): sp.set(q(k), v)
    etree.SubElement(etree.SubElement(ppr, q("rPr")), q("sz")).set(q("val"), "2")
    return p

def strip_ids(el):
    for e in el.iter():
        for a in list(e.attrib):
            if a.endswith("}paraId") or a.endswith("}textId"): del e.attrib[a]

def fill(data, out_path, template=TEMPLATE):
    zin = zipfile.ZipFile(template)
    root = etree.fromstring(zin.read("word/document.xml"))
    body = root.find(q("body")); tbl = body.find(q("tbl"))
    pristine = copy.deepcopy(tbl)
    rows = tbl.findall(q("tr")); cells = lambda r: rows[r].findall(q("tc"))
    for i, k in enumerate(LEFT):  set_lines(cells(i)[1], [str(data.get(k) or "")])
    for i, k in enumerate(RIGHT):
        v = d_fmt(data.get(k)) if k == "date" else str(data.get(k) or "")
        set_lines(cells(i)[4], [v])
    trips = (data.get("trips") or [])[:MAX_TRIPS]
    for n, t in enumerate(trips[:FIRST_PAGE_ROWS]): fill_trip(rows[TRIP_ROW0 + n], t, n + 1)
    extra = trips[FIRST_PAGE_ROWS:]
    if any(any(str(v).strip() for v in t.values()) for t in extra):
        tail = [el for el in body if el.tag not in (q("tbl"), q("sectPr")) and body.index(el) > body.index(tbl)]
        for el in tail: body.remove(el)
        last = tbl
        for ci in range(0, len(extra), CONT_ROWS):
            chunk = extra[ci:ci + CONT_ROWS]
            t2 = copy.deepcopy(pristine); r2 = t2.findall(q("tr"))
            for r in r2[:6]: t2.remove(r)                       # drop the 6 top-block rows, keep header row + trip rows
            r2 = t2.findall(q("tr")); blank = r2[1]
            for r in r2[1:]: t2.remove(r)
            for i, t in enumerate(chunk):
                row = copy.deepcopy(blank); t2.append(row); fill_trip(row, t, FIRST_PAGE_ROWS + ci + i + 1)
            strip_ids(t2)
            brk = page_break_para(); last.addnext(brk); brk.addnext(t2); last = t2
        for el in reversed(tail): last.addnext(el)
    xml = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for it in zin.infolist():
            zout.writestr(it, xml if it.filename == "word/document.xml" else zin.read(it.filename))

if __name__ == "__main__":
    fill(json.load(open(sys.argv[1], encoding="utf8")), sys.argv[2])
