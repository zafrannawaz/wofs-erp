"""Fill the QA-controlled QAF-002 Delivery Ticket template without touching its layout.
Only cell values are written (XML level), so borders, fonts, logo, footer and
print setup stay byte-identical to the QA file.
Usage: python fill_template.py data.json out.xlsx
"""
import json, re, sys, zipfile, datetime
from lxml import etree

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
Q = lambda t: "{%s}%s" % (NS, t)
SHEET = "xl/worksheets/sheet1.xml"
TEMPLATE = "QAF-002_template.xlsx"

HEADER = {"delNo": "C1", "jobNo": "C5", "contact": "C9", "client": "I5", "rig": "I7",
          "well": "I9", "clientRef": "L5", "transport": "L7", "raisedBy": "L9",
          "checkedBy": "C37", "receivedBy": "L36", "vehicleNo": "L37"}
ITEM_COLS = {"item": "A", "qty": "B", "serialNo": "C", "description": "D",
             "protectors": "K", "comments": "L"}
FIRST_ITEM_ROW, MAX_ITEMS = 13, 17
ALL_INPUTS = list(HEADER.values()) + ["C7"] + [c + str(r) for r in range(13, 30) for c in ITEM_COLS.values()]

def col_idx(ref):
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters: n = n * 26 + ord(ch) - 64
    return n

def get_cell(root, ref):
    row_no = re.search(r"\d+", ref).group(0)
    row = root.find(".//%s[@r='%s']" % (Q("row"), row_no))
    for c in row.findall(Q("c")):
        if c.get("r") == ref: return c
    new = etree.Element(Q("c")); new.set("r", ref)
    pos = 0
    for i, c in enumerate(row.findall(Q("c"))):
        if col_idx(c.get("r")) < col_idx(ref): pos = i + 1
    row.insert(pos, new)
    return new

def clear(c):
    for ch in list(c): c.remove(ch)
    if "t" in c.attrib: del c.attrib["t"]

def put(root, ref, value):
    c = get_cell(root, ref); clear(c)
    if value in (None, ""): return
    if isinstance(value, (int, float)):
        etree.SubElement(c, Q("v")).text = repr(value)
    else:
        c.set("t", "inlineStr")
        is_ = etree.SubElement(c, Q("is")); t = etree.SubElement(is_, Q("t"))
        t.text = str(value)
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")

def excel_serial(iso):
    d = datetime.date.fromisoformat(iso)
    return (d - datetime.date(1899, 12, 30)).days

def fill(data, out_path, template=TEMPLATE):
    zin = zipfile.ZipFile(template)
    root = etree.fromstring(zin.read(SHEET))
    for ref in ALL_INPUTS: put(root, ref, None)            # wipe sample data & K13 formula
    for key, ref in HEADER.items(): put(root, ref, data.get(key))
    serial = excel_serial(data["date"]) if data.get("date") else None
    put(root, "C7", serial)
    c40 = get_cell(root, "C40")                              # keeps formula =C7 (auto date)
    v = c40.find(Q("v")); v.text = str(serial or 0)
    for i, it in enumerate((data.get("items") or [])[:MAX_ITEMS]):
        for key, col in ITEM_COLS.items():
            val = it.get(key)
            if key == "qty" and isinstance(val, str) and re.fullmatch(r"\d+(\.\d+)?", val.strip()):
                val = float(val) if "." in val else int(val)
            put(root, "%s%d" % (col, FIRST_ITEM_ROW + i), val)
    xml = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename == "xl/calcChain.xml": continue   # K13 formula removed
            raw = zin.read(item.filename)
            if item.filename == SHEET: raw = xml
            elif item.filename == "[Content_Types].xml":
                raw = re.sub(rb"<Override[^>]*calcChain[^>]*/>", b"", raw)
            elif item.filename == "xl/_rels/workbook.xml.rels":
                raw = re.sub(rb"<Relationship [^>]*calcChain[^>]*/>", b"", raw)
            zout.writestr(item, raw)

if __name__ == "__main__":
    fill(json.load(open(sys.argv[1], encoding="utf8")), sys.argv[2])
