"""Links the certificates read by inspection_items.py to the inventory (trs_mpi.equipment) - Wellserve ERP vendor portal.

For every tool on an uploaded certificate (any vendor: OGTC, PTIS, ...), after the portal has read it into inspection_items:
    report type MPI                    -> equipment.mpi_on  = Date of inspection,  equipment.mpi_due  = Due date,  equipment.comment = CAT-IV / CAT-III
    report type Load test / Pressure   -> equipment.test_on = Date of inspection,  equipment.test_due = Due date   (the sheet's Load Test / Pressure Test columns)
    CAT-IV when "Description of Inspection" says "full body" (MPI on full body), otherwise CAT-III.
    ("Days Until MPI Due" is not stored: the view v_equipment works it out as due date - today.)
The dates go in through the database's own path: a row in inspection_reports (source 'vendor_portal') and the function apply_inspection_report().
Report types Minor / Major service are not linked (nothing is written for them).

Several vendors (OGTC, PTIS, ...) use the same portal. Each vendor login has its own switch  vendor_users.auto_apply  (default OFF):
    OFF -> every certificate of that vendor is stored as a 'submitted' report and waits for the office:  python vendor_server.py pending | approve <id> | reject <id>
    ON  -> (switch it on only after the first certificates of that vendor were checked)  clean certificates are applied at once, as described below.
Only a CLEAN certificate changes the inventory: result PASS, tool condition OK, both dates read, nothing the parser marked "needs review", and the
tool found in the inventory. Everything else (FAIL, DAMAGED, unreadable parts) is stored as a 'submitted' report for the office to look at; its dates
are NOT applied. A certificate that is not newer than the date already in the inventory is kept but does not change it.
The tool is found by its full serial number (as the portal already does) or - if the certificate shows only a number such as 209 - by that number
AND the words of the tool description (inventory keyword 'HAND SLIP' inside 'HAND SLIP 3-1/2"'); if that points to more than one tool, nothing is guessed.
A serial number that exists several times in the inventory (e.g. HT 50) is applied to every one of those rows.

Deleting a file in the portal removes its reports again and puts back the date of the previous report (or empty). The automatic clean-up of
expired files does NOT do that: the dates stay in the inventory, so an overdue tool keeps showing as overdue.
"""
import datetime, re, sys

TYPE_FIELDS = {"MPI": ("mpi_on", "mpi_due"), "LOAD_TEST": ("test_on", "test_due"), "PRESSURE_TEST": ("test_on", "test_due")}
GROUP = {"MPI": "MPI", "LOAD_TEST": "TEST", "PRESSURE_TEST": "TEST"}
GROUP_TYPES = {"MPI": ("MPI",), "TEST": ("LOAD_TEST", "PRESSURE_TEST")}
NO_INVENTORY = "serial not found in inventory"           # the note inspection_items.save_items adds when the serial is not an inventory serial
STOP = {"FOR", "THE", "AND", "WITH", "NEW", "USED", "SET", "PCS"}
NORM = "regexp_replace(upper(coalesce(asset_number, '')), '[^A-Z0-9]', '', 'g')"

DDL_LINK = [
 "ALTER TABLE inspection_reports ADD COLUMN IF NOT EXISTS portal_file_id BIGINT",       # which uploaded file a report came from
 "CREATE INDEX IF NOT EXISTS idx_insp_reports_portal_file ON inspection_reports (portal_file_id)",
 "ALTER TABLE vendor_users ADD COLUMN IF NOT EXISTS auto_apply BOOLEAN NOT NULL DEFAULT false",    # per vendor: false = office approves first
]

def skey(s): return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())
def words(s): return {w for w in re.findall(r"[A-Z]{3,}", str(s or "").upper()) if w not in STOP}
def to_date(v):
    if v is None or v == "": return None
    if isinstance(v, datetime.date): return v
    try: return datetime.date.fromisoformat(str(v)[:10])
    except ValueError: return None

def category(inspection_description):
    """MPI on full body -> CAT-IV, anything else -> CAT-III"""
    return "CAT-IV" if re.search(r"full\s*-?\s*body", str(inspection_description or ""), re.I) else "CAT-III"

def _cat_of(remarks):
    m = re.search(r"\bCAT-(?:IV|III)\b", remarks or "")
    return m.group(0) if m else None

def ensure_schema(conn):
    """Adds the one helper column. Returns False (and does nothing) if the inspection_reports table does not exist."""
    if conn.execute("SELECT to_regclass('public.inspection_reports')").fetchone()[0] is None:
        print("inspection_link: table inspection_reports not found - inventory link is OFF (run 01_create_trs_mpi.sql)", file=sys.stderr)
        return False
    for s in DDL_LINK: conn.execute(s)
    return True

def find_equipment(conn, serial, matched_asset, tool_description):
    """-> ([(equipment_id, test_applicable), ...], how).  how = 'serial' | 'number + tool description' | a reason text when nothing was found."""
    key = skey(matched_asset)
    if key:
        return [(r[0], r[1]) for r in conn.execute("SELECT id, test_applicable FROM equipment WHERE " + NORM + " = %s", (key,)).fetchall()], "serial"
    num = skey(serial)
    if not (num.isdigit() and len(num) >= 3): return [], "not in inventory"
    cands = conn.execute("SELECT id, asset_number, keyword, test_applicable FROM equipment WHERE " + NORM + " ~ %s AND keyword IS NOT NULL", ("^[A-Z]+" + num + "$",)).fetchall()
    tw = words(tool_description)
    good = [c for c in cands if words(c[2]) and words(c[2]) <= tw]
    assets = {skey(c[1]) for c in good}
    if len(assets) > 1: return [], "more than one inventory tool fits"
    return [(c[0], c[3]) for c in good], "number + tool description"

def _exists(conn, eid, typ, insp, report_no):
    return conn.execute("SELECT 1 FROM inspection_reports WHERE equipment_id = %s AND inspection_type = %s AND performed_on = %s AND source = 'vendor_portal' "
                        "AND COALESCE(report_no, '') = %s LIMIT 1", (eid, typ, insp.isoformat(), report_no or "")).fetchone() is not None

def _insert(conn, eid, typ, insp, due, result, report_no, remarks, rel, vendor_name, vendor_ref, status, file_id, applied_now=False):
    cols, extra = "", ""
    if status == "approved": cols += ", reviewed_by, reviewed_at"; extra += ", 'vendor portal (automatic)', now()"
    if applied_now: cols += ", applied_at"; extra += ", now()"
    return conn.execute("INSERT INTO inspection_reports (equipment_id, inspection_type, performed_on, result, next_due, report_no, remarks, attachment_path, vendor_name, vendor_user_ref,"
                        " source, status, submitted_by, submitted_at, portal_file_id" + cols + ") VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'vendor_portal',%s,%s,now(),%s" + extra + ") RETURNING id",
                        (eid, typ, insp.isoformat(), result, due.isoformat() if due else None, report_no or None, remarks, rel, vendor_name, vendor_ref, status, vendor_ref, file_id)).fetchone()[0]

def _result(result, tool_status):
    if result == "FAIL" or tool_status == "DAMAGED": return "FAIL"
    return "PASS" if result == "PASS" else "CONDITIONAL"

def link_file(conn, file_id, typ, vendor_name, vendor_ref, rel_path, auto=False):
    """Links the tools of one uploaded file (already in inspection_items). Safe to run again: what is already linked is skipped.
    -> counts per TOOL: applied / superseded / review / no_match / unreadable / not_applicable / already, plus tools and rows (inventory rows touched)."""
    st = dict(tools=0, rows=0, applied=0, superseded=0, review=0, no_match=0, unreadable=0, not_applicable=0, already=0, type_not_linked=False)
    if typ not in TYPE_FIELDS: st["type_not_linked"] = True; return st
    on_col = TYPE_FIELDS[typ][0]
    seen, groups = set(), {}
    items = conn.execute("SELECT id, page_no, report_no, serial_number, matched_asset, inspection_date, due_date, tool_description, inspection_description, result, review_notes, tool_status "
                         "FROM inspection_items WHERE file_id = %s ORDER BY inspection_date NULLS LAST, id", (file_id,)).fetchall()
    for it in items: groups.setdefault((skey(it[3]), str(it[5])), []).append(it[8] or "")
    for _iid, page, report_no, serial, matched, insp, due, tool, desc, result, notes, tstatus in items:
        gk = (skey(serial), str(insp))
        if gk[0]:
            if gk in seen: continue          # same tool, same date on another page (e.g. PTIS: MPI page + dimensional page): one inspection, not two
            seen.add(gk)
        st["tools"] += 1
        eqs, how = find_equipment(conn, serial, matched, tool)
        if not eqs: st["no_match"] += 1; continue
        insp_d, due_d = to_date(insp), to_date(due)
        if not insp_d: st["unreadable"] += 1; continue
        other = [n for n in (notes or "").split("; ") if n and n != NO_INVENTORY]
        clean = bool(result == "PASS" and tstatus == "OK" and due_d and due_d > insp_d and not other)
        apply_now = clean and auto
        cat = category(" | ".join(groups.get(gk, [desc]))) if typ == "MPI" else None
        outcome = set()
        for eid, applicable in eqs:
            if typ != "MPI" and not applicable: outcome.add("not_applicable"); continue
            if _exists(conn, eid, typ, insp_d, report_no): outcome.add("already"); continue
            base = [cat, vendor_name, ("report " + report_no) if report_no else "", "file %s p.%s" % (file_id, page), ("matched by " + how) if how != "serial" else "", desc]
            if apply_now:
                cur = to_date(conn.execute("SELECT " + on_col + " FROM equipment WHERE id = %s", (eid,)).fetchone()[0])
                if cur is not None and insp_d <= cur:
                    rem = " | ".join(x for x in [cat, "superseded: inventory already has " + cur.isoformat()] + base[1:] if x)
                    _insert(conn, eid, typ, insp_d, due_d, "PASS", report_no, rem, rel_path, vendor_name, vendor_ref, "approved", file_id, applied_now=True); outcome.add("superseded")
                else:
                    rid = _insert(conn, eid, typ, insp_d, due_d, "PASS", report_no, " | ".join(x for x in base if x), rel_path, vendor_name, vendor_ref, "approved", file_id)
                    conn.execute("SELECT apply_inspection_report(%s)", (rid,)).fetchone()
                    if typ == "MPI": conn.execute("UPDATE equipment SET comment = %s WHERE id = %s", (cat, eid))
                    outcome.add("applied"); st["rows"] += 1
            else:
                why = "; ".join(other) or ("result / condition not clean" if not clean else "__W__")
                _insert(conn, eid, typ, insp_d, due_d, _result(result, tstatus), report_no, " | ".join(x for x in base[:5] + [("WAITING FOR OFFICE: automatic apply is OFF for this vendor" if why == "__W__" else "NEEDS REVIEW: " + why), desc] if x), rel_path, vendor_name, vendor_ref, "submitted", file_id)
                outcome.add("review")
        for k in ("applied", "superseded", "review", "not_applicable", "already"):
            if k in outcome: st[k] += 1; break
    return st

def safe_link(conn, *args):
    """link_file inside a savepoint: if anything goes wrong the upload itself still succeeds and only the link is rolled back."""
    try:
        with conn.transaction(): return link_file(conn, *args)
    except Exception as ex:
        print("inventory link failed:", type(ex).__name__, ex, file=sys.stderr)
        return {"error": "%s: %s" % (type(ex).__name__, ex)}

def describe(st):
    """Short text for the upload result line."""
    if not st or st.get("type_not_linked"): return ""
    if st.get("error"): return " - inventory NOT updated (%s)" % st["error"][:150]
    parts = []
    if st["applied"]: parts.append("inventory updated for %d tool(s)" % st["applied"])
    if st["superseded"]: parts.append("%d older than the date already in the inventory (not changed)" % st["superseded"])
    if st["review"]: parts.append("%d waiting for the office to approve (not applied yet)" % st["review"])
    if st["no_match"]: parts.append("%d not found in the inventory" % st["no_match"])
    if st["unreadable"]: parts.append("%d without a readable inspection date" % st["unreadable"])
    if st["not_applicable"]: parts.append("%d with NA test in the inventory" % st["not_applicable"])
    return (" - " + ", ".join(parts)) if parts else ""

def _recompute(conn, eid, grp):
    """Sets the inventory dates of one tool (MPI or test) from the newest applied portal report that is left - or empty if none is left."""
    types = GROUP_TYPES[grp]; on_col, due_col = TYPE_FIELDS[types[0]]
    r = conn.execute("SELECT performed_on, next_due, remarks FROM inspection_reports WHERE equipment_id = %%s AND inspection_type IN (%s) AND source = 'vendor_portal' "
                     "AND status = 'approved' AND applied_at IS NOT NULL ORDER BY performed_on DESC, id DESC LIMIT 1" % ",".join(["%s"] * len(types)), (eid,) + types).fetchone()
    sets, vals = "%s = %%s, %s = %%s" % (on_col, due_col), [r[0] if r else None, r[1] if r else None]
    if grp == "MPI": sets += ", comment = %s"; vals.append(_cat_of(r[2]) if r else None)
    conn.execute("UPDATE equipment SET " + sets + " WHERE id = %s", tuple(vals) + (eid,))

def unlink_file(conn, file_id):
    """The user deleted a file in the portal: its reports go, and every tool whose current date came from it gets the previous report's date back."""
    rows = conn.execute("SELECT r.equipment_id, r.inspection_type, r.performed_on, e.mpi_on, e.test_on FROM inspection_reports r JOIN equipment e ON e.id = r.equipment_id "
                        "WHERE r.portal_file_id = %s AND r.status = 'approved' AND r.applied_at IS NOT NULL", (file_id,)).fetchall()
    redo = {(eid, GROUP[typ]) for eid, typ, perf, mpi_on, test_on in rows if to_date(mpi_on if typ == "MPI" else test_on) == to_date(perf)}
    conn.execute("DELETE FROM inspection_reports WHERE portal_file_id = %s", (file_id,))
    for eid, grp in sorted(redo): _recompute(conn, eid, grp)
    return len(redo)

def set_auto(conn, username, on):
    return conn.execute("UPDATE vendor_users SET auto_apply = %s WHERE lower(username) = %s", (bool(on), username.strip().lower())).rowcount

def pending(conn):
    return conn.execute("SELECT r.id, r.vendor_name, e.asset_number, e.keyword, r.inspection_type, r.performed_on, r.next_due, r.result, r.remarks FROM inspection_reports r "
                        "JOIN equipment e ON e.id = r.equipment_id WHERE r.source = 'vendor_portal' AND r.status = 'submitted' ORDER BY r.id").fetchall()

def approve(conn, rid, who="office"):
    """Office approves a waiting report: PASS -> dates go into the inventory (unless the inventory already has a newer or equal date), FAIL / CONDITIONAL -> dates never change."""
    r = conn.execute("SELECT equipment_id, inspection_type, performed_on, result, remarks FROM inspection_reports WHERE id = %s AND source = 'vendor_portal' AND status = 'submitted'", (rid,)).fetchone()
    if not r: return "report %s is not waiting for approval" % rid
    eid, typ, perf, result, remarks = r
    conn.execute("UPDATE inspection_reports SET status = 'approved', reviewed_by = %s, reviewed_at = now() WHERE id = %s", (who, rid))
    if typ in TYPE_FIELDS and result == "PASS":
        cur = to_date(conn.execute("SELECT " + TYPE_FIELDS[typ][0] + " FROM equipment WHERE id = %s", (eid,)).fetchone()[0])
        if cur is not None and to_date(perf) <= cur:
            conn.execute("UPDATE inspection_reports SET applied_at = now(), remarks = %s WHERE id = %s", ("superseded: inventory already has %s | %s" % (cur.isoformat(), remarks or ""), rid))
            return "approved, but the inventory already has %s - not changed" % cur.isoformat()
    conn.execute("SELECT apply_inspection_report(%s)", (rid,)).fetchone()
    if typ == "MPI" and result == "PASS":
        conn.execute("UPDATE equipment SET comment = %s WHERE id = %s", (_cat_of(remarks) or "CAT-III", eid))
    return "approved" + (" and applied" if result == "PASS" and typ in TYPE_FIELDS else " (dates not changed)")

def reject(conn, rid, who="office"):
    n = conn.execute("UPDATE inspection_reports SET status = 'rejected', reviewed_by = %s, reviewed_at = now() WHERE id = %s AND source = 'vendor_portal' AND status = 'submitted'", (who, rid)).rowcount
    return "rejected" if n else "report %s is not waiting for approval" % rid
