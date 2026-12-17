"""TRS MPI sheet viewer (read-only). Shows the workbook tabs as in Excel: same headings, same columns. Plus a search box (serial number, all sheets).
Last Minor/Major Service are shown empty (BLANK_COLS). MPI On / MPI Due / Days Until MPI Due / Comment are shown ONLY for a tool whose MPI date
came from an inspection report applied by the vendor portal (see LINKED_COLS); all other tools show them empty. The database itself is not changed here.
Run:  .\\start_mpi_viewer.ps1   (asks for the postgres password)   ->  https://wofs.bastee.shop/mpi
"""
import json, os, re, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    import psycopg as pg
    V3 = True
except ImportError:
    import psycopg2 as pg
    V3 = False

DSN = os.environ.get("ERP_MPI_DSN", "host=localhost dbname=trs_mpi user=postgres")   # password comes from PGPASSWORD
PORT = int(os.environ.get("PORT", 8003))

# The 15 columns of every equipment tab, in sheet order: (database column, Excel heading)
INV = [("sr_no", "No"), ("keyword", "Keyword"), ("equipment_description", "Equipment Description"), ("size", "Size"), ("asset_number", "Asset Number"),
       ("mpi_on", "MPI On"), ("mpi_due", "MPI Due"), ("days_until_mpi_due", "Days Until MPI Due"), ("test_on", "%s On"), ("test_due", "%s Due"),
       ("days_until_test_due", "Days Until LT Due"), ("last_minor_service", "Last Minor Service"), ("last_major_service", "Last Major Service"),
       ("hours", "HOURS"), ("comment", "Comment")]
# Tabs whose test headings must read "Load Test On / Load Test Due" (display only; the data is not touched)
LOAD_TEST_TABS = re.compile(r"dolly|casing\s*bail", re.I)
# Values shown EMPTY for now, on every equipment sheet (display only: nothing in the database is changed or deleted).
# "Days Until MPI Due" is blank too because it is worked out from MPI Due. To show everything again: BLANK_COLS = set()
BLANK_COLS = {"last_minor_service", "last_major_service"}
BLANK_IDX = [i for i, (c, _) in enumerate(INV) if c in BLANK_COLS]
# Shown only when the tool is LINKED to an inspection: an approved + applied PASS MPI report of the vendor portal whose date is the one now in MPI On.
# "Days Until MPI Due" = MPI Due - today (the view v_equipment works it out).
LINKED_COLS = {"mpi_on", "mpi_due", "days_until_mpi_due", "comment"}
LINKED_IDX = [i for i, (c, _) in enumerate(INV) if c in LINKED_COLS]
LINKED_SQL = ("EXISTS (SELECT 1 FROM inspection_reports r WHERE r.equipment_id = v.id AND r.inspection_type = 'MPI' AND r.result = 'PASS' AND r.status = 'approved' "
              "AND r.applied_at IS NOT NULL AND r.source = 'vendor_portal' AND r.performed_on = v.mpi_on)")
# The four register tabs of the workbook: sheet name -> (table, [(column, Excel heading)])
REG = {
 "JAM LOAD CELL REGISTRY": ("jam_load_cells", [("item_no", "ITEM"), ("jam_unit", "JAM UNIT"), ("load_cell", "LOAD CELL"), ("model", "MODEL"), ("area_in2", "AREA inÂ²"),
        ("range_mamp", "RANGE mAmp"), ("range_lbf", "RANGE lbf"), ("calibration_date", "CALIBRATION DATE"), ("calibration_due_date", "CALIBRATION DUE DATE"),
        ("status", "STATUS"), ("customer", "CUSTOMER"), ("location", "LOCATION")]),
 "TORQUE GAUGE": ("torque_gauges", [("item_no", "Item"), ("gauge_sn", "Torque Gauge S/N"), ("gauge_model", "Torque Gauge Model"), ("max_torque_ftlbs", "Torque Gauge Max Torque (ft.lbs)"),
        ("arm_length_in", "Torque Gauge Arm Length (inch)"), ("load_cell_area", "Load Cell Area"), ("load_cell_sn", "Load Cell S/N"), ("load_cell_model", "Load Cell Model"),
        ("max_pressure_psi", "Load Cell MAX PRESSURE (PSI)"), ("calibration_date", "Calibration Date"), ("calibration_due_date", "Calibration Due Date"), ("status", "Status"), ("location", "Location")]),
 "Master Guage": ("master_gauges", [("sn", "S/N"), ("master_gauge", "MASTER GAUGE"), ("cal_date", "Cal.Date"), ("due_date", "Due.Date")]),
 "Drifts": ("drifts", [("sn", "S/N"), ("pipe_size", "Pipe Size"), ("ppf", "PPF"), ("drift_size", "Drift Size"), ("drift_length", "Drift Length"), ("drift_type", "Drift Type"),
        ("drift_sn", "Drift S/n"), ("certificate_no", "Certificate No:"), ("cal_date", "Date"), ("due_date", "Due Date"), ("(due_date - current_date)", "Days until Calibration due")]),
}

def query(sql, params=()):
    con = pg.connect(DSN, autocommit=True) if V3 else pg.connect(DSN)
    try:
        if not V3: con.autocommit = True
        cur = con.cursor()
        cur.execute("SET default_transaction_read_only = on")          # the viewer can never write
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        con.close()

def route(path, q):
    if path == "/api/tabs":
        return {"tabs": [r[0] for r in query("SELECT sheet_name FROM categories ORDER BY sort_order")] + list(REG)}
    if path == "/api/tab":
        name = q.get("name", "")
        if name in REG:
            table, cols = REG[name]
            rows = query("SELECT %s FROM %s ORDER BY id" % (", ".join(c for c, _ in cols), table))
            return {"columns": [h for _, h in cols], "rows": rows}
        lab = query("SELECT test_label FROM categories WHERE sheet_name = %s", (name,))
        if not lab: raise KeyError(name)
        rows = query("SELECT %s, v.test_applicable, %s FROM v_equipment v WHERE v.category = %%s ORDER BY v.id" % (", ".join("v." + c for c, _ in INV), LINKED_SQL), (name,))
        out = []
        for r in rows:
            r = list(r); linked = r.pop(); na = not r.pop()
            if not linked:
                for i in LINKED_IDX: r[i] = None
            if na: r[8] = r[9] = "NA"                                   # the sheet shows NA for tests that do not apply
            for i in BLANK_IDX: r[i] = None
            out.append(r)
        label = "Load Test" if LOAD_TEST_TABS.search(name) else lab[0][0]   # Dolly / Casing Bails: heading says Load Test (not Pressure Test)
        return {"columns": [h % label if "%s" in h else h for _, h in INV], "rows": out}
    if path == "/api/search":
        return search(q.get("q", ""))
    raise KeyError(path)

# Search box: a serial number (any part of it; spaces, dashes and capitals do not matter) is looked up on ALL equipment sheets.
# Exact matches come first, then serials that start with the text, then the rest. Read-only, like everything else here.
NORM = "regexp_replace(upper(coalesce(v.asset_number, '')), '[^A-Z0-9]', '', 'g')"
SEARCH_LIMIT = 100
def search(text):
    key = re.sub(r"[^A-Z0-9]", "", str(text or "").upper())
    heads = [h % "Test" if "%s" in h else h for _, h in INV]
    cols = ["Sheet"] + heads[:8] + ["Test Type"] + heads[8:]                 # the test type differs per sheet (Load Test / Pressure Test), so it gets its own column
    if len(key) < 2: return {"columns": cols, "rows": [], "limited": False}
    sql = ("SELECT v.category, c.test_label, %s, v.test_applicable, " + LINKED_SQL + " FROM v_equipment v JOIN categories c ON c.sheet_name = v.category "
           "WHERE " + NORM + " LIKE %%s ORDER BY (" + NORM + " = %%s) DESC, (" + NORM + " LIKE %%s) DESC, c.sort_order, v.id LIMIT %d") % (", ".join("v." + c for c, _ in INV), SEARCH_LIMIT)
    out = []
    for r in query(sql, ("%" + key + "%", key, key + "%")):
        r = list(r); cat, lab, linked, na, vals = r[0], r[1], r[-1], not r[-2], r[2:-2]
        if not linked:
            for i in LINKED_IDX: vals[i] = None
        if na: vals[8] = vals[9] = "NA"
        for i in BLANK_IDX: vals[i] = None
        out.append([cat] + vals[:8] + ["Load Test" if LOAD_TEST_TABS.search(cat) else lab] + vals[8:])
    return {"columns": cols, "rows": out, "limited": len(out) >= SEARCH_LIMIT}

PAGE = r'''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>TRS MPI</title><style>
:root{--bg:#f4f5f7;--card:#fff;--ink:#16181d;--line:#c9ccd3;--gry:#e6e8ec;--err:#a11;box-sizing:border-box;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#14171a;--card:#1d2126;--ink:#eceff1;--line:#3a4048;--gry:#2a3037;--err:#ff9b9b}}
*{box-sizing:border-box}html,body{height:100%}
/* The page itself never scrolls: the table area fills the window and scrolls inside it, so the horizontal scroll bar is always visible at the
   bottom of the window and the heading row stays frozen at the top of that area. */
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.4 "Segoe UI",Arial,sans-serif;display:flex;flex-direction:column;height:100vh;height:100dvh;overflow:hidden}
header{flex:none;background:var(--card);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;flex-wrap:wrap;gap:10px;align-items:center}
#q{font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:6px 10px;flex:1 1 280px;max-width:420px}
#info{flex:none;padding:6px 16px;font-size:13px;opacity:.8}#info:empty{display:none}td.sh{cursor:pointer;text-decoration:underline}
select{font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:6px 10px;min-width:260px}
.wrap{flex:1 1 auto;min-height:0;overflow:auto;padding:0}
table{border-collapse:separate;border-spacing:0;background:var(--card);white-space:nowrap;border-left:1px solid var(--line);border-top:1px solid var(--line)}
th,td{border-right:1px solid var(--line);border-bottom:1px solid var(--line);padding:5px 9px;text-align:left}
th{background:var(--gry);position:sticky;top:0;z-index:2}td.n{text-align:right}#err{flex:none;padding:12px 16px;color:var(--err)}#err:empty{display:none}
</style></head><body><header><select id="tab"></select><input id="q" type="search" placeholder="Search serial number (all sheets)" autocomplete="off"></header><div id="err"></div><div id="info"></div><div class="wrap"><table id="t"></table></div>
<script>
var $=function(i){return document.getElementById(i)},M=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function fmt(v){if(v===null)return '';var m=/^(\d{4})-(\d\d)-(\d\d)$/.exec(v);return m?(+m[3])+'-'+M[+m[2]-1]+'-'+m[1].slice(2):v}
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')}
function get(u){return fetch(u).then(function(r){if(!r.ok)throw new Error('Server error '+r.status);return r.json()})}
function err(e){$('err').textContent='Could not read the database: '+e.message+' (is PGPASSWORD set? is PostgreSQL running?)'}
var tok=0,timer=null;
function draw(d,link){var h='<tr>'+d.columns.map(function(c){return '<th>'+esc(c)+'</th>'}).join('')+'</tr>';
 d.rows.forEach(function(r){h+='<tr>'+r.map(function(v,i){var c=(link&&i===0)?' class="sh" data-sheet="'+esc(v).replace(/"/g,'&quot;')+'"':(typeof v==='number'?' class="n"':'');return '<td'+c+'>'+esc(fmt(v))+'</td>'}).join('')+'</tr>'});$('t').innerHTML=h}
function load(){if(!$('tab').value)return;tok++;clearTimeout(timer);$('err').textContent='';$('info').textContent='';get('/api/tab?name='+encodeURIComponent($('tab').value)).then(function(d){draw(d,false)}).catch(err)}
function find(){var v=$('q').value.trim();clearTimeout(timer);if(!v){load();return}
 var my=++tok;timer=setTimeout(function(){$('err').textContent='';get('/api/search?q='+encodeURIComponent(v)).then(function(d){if(my!==tok)return;
  if(d.rows.length){draw(d,true);$('info').textContent=d.rows.length+' match(es) for "'+v+'"'+(d.limited?' (first '+d.rows.length+' shown: type more of the serial to narrow it)':'')+'. Click a sheet name to open that sheet.'}
  else{$('t').innerHTML='';$('info').textContent=v.replace(/[^A-Za-z0-9]/g,'').length<2?'Type at least 2 letters or numbers.':'No serial number matches "'+v+'".'}}).catch(err)},250)}
get('/api/tabs').then(function(d){$('tab').innerHTML=d.tabs.map(function(t){return '<option>'+esc(t)+'</option>'}).join('');load()}).catch(err);
$('tab').onchange=function(){$('q').value='';load()};$('q').oninput=find;
$('t').onclick=function(e){var s=e.target.getAttribute&&e.target.getAttribute('data-sheet');if(s){$('q').value='';$('tab').value=s;load()}};
</script></body></html>'''

class H(BaseHTTPRequestHandler):
    def send(self, status, body, ctype):
        b = body.encode("utf8"); self.send_response(status); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/": return self.send(200, PAGE, "text/html; charset=utf-8")
            self.send(200, json.dumps(route(u.path, q), default=str), "application/json")
        except KeyError: self.send(404, json.dumps({"error": "not found"}), "application/json")
        except Exception as e: traceback.print_exc(); self.send(500, json.dumps({"error": str(e)}), "application/json")
    def log_message(self, *a): pass

if __name__ == "__main__":
    print("MPI viewer (read-only) on http://localhost:%d   DSN: %s" % (PORT, DSN)); ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()


