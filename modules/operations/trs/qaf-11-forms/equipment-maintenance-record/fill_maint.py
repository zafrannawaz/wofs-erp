"""Fills the ORIGINAL QAF-11-030 'Equipment Maintenance Record' Word template (QAF-11-030_template.docx) with data.
Only text is written into the existing empty cells / after the existing labels; layout, borders, logo, header and footer stay exactly as QA made them.
Needs: pip install lxml.   fill(template_path, data_dict, out_docx_path)

data = {description, asset_no, date_received,                       # top block (date_received is printed as given, e.g. 17-11-2026)
        major: 'yes'|'no'|'', check_repair: 'yes'|'no'|'',
        problems: [up to 14 lines],  not_reported: [up to 10 lines], max_output: 'yes'|'no'|'',
        parts: [{part_no, qty, desc} x up to 24],  comments: [up to 3 lines],
        technician, final_date}
"""
import copy, zipfile
from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}
def q(t): return "{%s}%s" % (W, t)

MAX = dict(problems=14, not_reported=10, parts=24, comments=3)
CHECKED = "\u2612"        # ballot box with X; the empty boxes of the template (MT Extra) are left untouched
CHECK_FONT = "Segoe UI Symbol"

def _rpr(font="Arial", sz=29, bold=False):
    r = etree.Element(q("rPr"))
    f = etree.SubElement(r, q("rFonts"))
    for a in ("ascii", "hAnsi", "cs"): f.set(q(a), font)
    if bold: etree.SubElement(r, q("b"))
    etree.SubElement(r, q("sz")).set(q("val"), str(sz)); etree.SubElement(r, q("szCs")).set(q("val"), str(sz))
    return r

def _run(text, font="Arial", sz=29, bold=False, tabs=False):
    r = etree.Element(q("r")); r.append(_rpr(font, sz, bold))
    parts = text.split("\t")
    for i, part in enumerate(parts):
        if i: etree.SubElement(r, q("tab"))
        if part:
            t = etree.SubElement(r, q("t")); t.text = part; t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    return r

def _align(p, how):
    """Explicit alignment for the cells we fill (the template's blank cells are aligned differently from row to row)."""
    ppr = p.find("w:pPr", NS)
    if ppr is None: ppr = etree.Element(q("pPr")); p.insert(0, ppr)
    jc = ppr.find("w:jc", NS)
    if jc is None:
        jc = etree.Element(q("jc")); rpr = ppr.find("w:rPr", NS)
        (ppr.insert(list(ppr).index(rpr), jc) if rpr is not None else ppr.append(jc))
    jc.set(q("val"), how)

def _add_text(p, text, sz=29, align=None):
    if text:
        if align: _align(p, align)
        p.append(_run(text, sz=sz))

def _set_check(p, choice):
    """The paragraph holds two boxes (first = Yes, second = No), each a run of font 'MT Extra' with U+F065. The chosen box is replaced by a checked box."""
    if choice not in ("yes", "no"): return
    boxes = [r for r in p.findall("w:r", NS) if any("" in (t.text or "") for t in r.findall("w:t", NS))]
    r = boxes[0 if choice == "yes" else 1]
    for t in r.findall("w:t", NS): t.text = ""
    r.find("w:rPr/w:rFonts", NS).attrib.update({q("ascii"): CHECK_FONT, q("hAnsi"): CHECK_FONT, q("cs"): CHECK_FONT})
    r.find("w:t", NS).text = CHECKED

def _para(cell): return cell.find("w:p", NS)
def _cells(tr): return tr.findall("w:tc", NS)
def _rows(tbl): return tbl.findall("w:tr", NS)

def _clean(s, n=None):
    s = " ".join(str(s or "").replace("\r", " ").replace("\n", " ").split())
    return s[:n] if n else s

def fill_document(root, d):
    body = root.find("w:body", NS); t0, t1, t2, t3 = body.findall("w:tbl", NS)
    r0 = _rows(t0)
    _add_text(_para(_cells(r0[0])[0]), " " + _clean(d.get("description")) if d.get("description") else "")
    _add_text(_para(_cells(r0[1])[0]), _clean(d.get("asset_no")))
    _add_text(_para(_cells(r0[1])[1]), " " + _clean(d.get("date_received")) if d.get("date_received") else "", sz=24)    # smaller so that DD/MM/YY stays on the label's line
    _set_check(_para(_cells(r0[2])[0]), d.get("major")); _set_check(_para(_cells(r0[2])[1]), d.get("check_repair"))
    r1 = _rows(t1)
    for i, line in enumerate((d.get("problems") or [])[:MAX["problems"]]):          # rows 1..14, numbered 1., 2., ... (the form says 'Number Each One')
        if _clean(line): _add_text(_para(_cells(r1[1 + i])[0]), "%d.  %s" % (i + 1, _clean(line)))
    for i, line in enumerate((d.get("not_reported") or [])[:MAX["not_reported"]]):  # rows 17..26, typed as the user wants (numbers as in 'problems found')
        if _clean(line): _add_text(_para(_cells(r1[17 + i])[0]), _clean(line))
    _set_check(_para(_cells(r1[27])[0]), d.get("max_output"))
    r2 = _rows(t2)
    for i, row in enumerate((d.get("parts") or [])[:MAX["parts"]]):                # rows 2..25
        c = _cells(r2[2 + i]); pn, qty, desc = _clean(row.get("part_no")), _clean(row.get("qty")), _clean(row.get("desc"))
        _add_text(_para(c[0]), pn, align="left"); _add_text(_para(c[1]), qty, align="center"); _add_text(_para(c[2]), desc, align="left")
    cm = [_clean(x) for x in (d.get("comments") or [])[:MAX["comments"]]] + ["", "", ""]
    _add_text(_para(_cells(r2[26])[1]), cm[0])            # next to the word 'Comments'
    _add_text(_para(_cells(r2[27])[0]), cm[1]); _add_text(_para(_cells(r2[28])[0]), cm[2])
    name, fdate = _clean(d.get("technician")), _clean(d.get("final_date"))
    if name or fdate:
        # the blank area above 'Name of Technician | Signature | Date of Final Check': last of its 3 empty lines, one centre tab per column
        p = _rows(t3)[0].findall(".//w:p", NS)[-1]; ppr = p.find("w:pPr", NS)
        jc = ppr.find("w:jc", NS)
        if jc is not None: jc.set(q("val"), "left")
        tabs = etree.Element(q("tabs"))
        for pos in (1577, 4946, 8316):
            tb = etree.SubElement(tabs, q("tab")); tb.set(q("val"), "center"); tb.set(q("pos"), str(pos))
        ppr.insert(0, tabs)
        p.append(_run("\t%s\t\t%s" % (name, fdate), sz=24))

def fill(template_path, data, out_path):
    zin = zipfile.ZipFile(template_path)
    root = etree.fromstring(zin.read("word/document.xml")); fill_document(root, data)
    xml = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for it in zin.infolist(): zout.writestr(it, xml if it.filename == "word/document.xml" else zin.read(it.filename))
    return out_path
