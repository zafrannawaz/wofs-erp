"""Reads the three original PDFs (source/) and writes assets/forms.json (field positions) + assets/bg_*.svg (exact page picture).
Run only when a PDF changes:  pip install pymupdf   then   python build_forms.py
Nothing is redrawn: the web page shows the original PDF itself, input boxes sit on its blanks, and printing writes text onto the original PDF.
"""
import json, re, pymupdf as fitz
import geom

def dash_runs(page):
    runs = []
    for b in page.get_text('rawdict')['blocks']:
        if b['type'] != 0: continue
        for l in b['lines']:
            cur = None
            for s in l['spans']:
                for ch in s['chars']:
                    if ch['c'] == '\u208b':
                        if cur and abs(ch['bbox'][0] - cur[2]) < 3: cur[2] = ch['bbox'][2]
                        else:
                            if cur: runs.append(cur)
                            cur = list(ch['bbox'])
                    elif cur: runs.append(cur); cur = None
            if cur: runs.append(cur)
    return runs

def by_line(runs):
    lines = {}
    for r in runs: lines.setdefault(round(r[1] / 3), []).append(r)
    return [sorted(v) for _, v in sorted(lines.items())]

def pt_field(fid, label, x0, y0, x1, y1, fs=11, kind='text', base=None):
    return dict(id=fid, label=label, x0=round(x0, 1), y0=round(y0, 1), x1=round(x1, 1), y1=round(y1, 1), fs=fs, kind=kind, base=round(base if base is not None else y1 - 6.3, 1))

def from_runs(names_by_line, runs, fs=11, dates=()):
    lines = by_line(runs); out = []
    assert len(lines) == len(names_by_line), (len(lines), len(names_by_line))
    for names, ln in zip(names_by_line, lines):
        assert len(names) == len(ln), (names, ln)
        for n, r in zip(names, ln): out.append(pt_field(n, n.replace('_', ' ').title(), r[0], r[1], r[2], r[3], fs, 'date' if n in dates else 'text'))
    return out

def cell_field(fid, label, c, fs):
    x0, y0, x1, y1 = c[:4]; h = y1 - y0
    return pt_field(fid, label, x0 + 1, y0 + 1, x1 - 1, y1 - 1, fs, 'text', base=y1 - max(2.6, h * 0.27))

forms = {}
# ---------------- OR : Operation Report
p = fitz.open('source/OR.pdf')[0]
names = [['service_ticket', 'contract_no'], ['company', 'work_order_no'], ['rig_number', 'date'], ['well_number', 'technician_names_1'], ['location', 'technician_names_2'], ['job_no'],
         ['hole_size', 'hole_depth', 'hole_deviation', 'last_tubing_at']]
names += [['pipe%d_size' % i, 'pipe%d_weight' % i, 'pipe%d_grade' % i, 'pipe%d_thread' % i, 'pipe%d_torque' % i, 'pipe%d_no_of_joints' % i] for i in (1, 2, 3)]
names += [['thread_compound', 'friction_factor', 'total_length', 'total_joints']]
names += [[n] for n in ('rig_up_equipment', 'make_up_first_joints', 'make_up_last_joints', 'rig_down_equipment', 'total_job_time', 'net_job_time', 'average_joints_hour')]
names += [['customer_name', 'service_technician_name'], ['remarks_1'], ['remarks_2']]
fields = from_runs(names, dash_runs(p), 10, dates=('date',))
fields.insert(0, pt_field('report_no', 'No.', 489, 69.8, 566, 80.8, 11, base=78.4))
rat_rows = [504.4, 530.8, 558.8, 585.2, 614.2]; rat_x = [(483.6, 488.6, 2), (504.0, 509.0, 4), (522.0, 527.0, 6), (540.0, 545.0, 8), (557.3, 567.3, 10)]
rat_names = ['personal_attitude_experience', 'safety_practices_performance', 'equipment_appearance_conditions', 'service_support_operation_base', 'equipment_performance']
ratings = [dict(id=rat_names[i], value=v, cx=round((a + b) / 2, 1), cy=round(y + 5.2, 1), r=7.2) for i, y in enumerate(rat_rows) for a, b, v in rat_x]
forms['OR'] = dict(key='OR', title='Operation Report', fields=fields, ratings=ratings)

# ---------------- CT : Computer Torque Monitoring Report
p = fitz.open('source/CT.pdf')[0]
rows = {(round(y0), round(y1)): cells for y0, y1, cells in geom.bands(p, 130, 660)}
def band(y0): return next(c for (a, b), c in rows.items() if abs(a - y0) <= 1)
F = [pt_field('service_ticket_no', 'Service Ticket No.', 157, 111.4, 425, 122.4, 11, base=120.0), pt_field('job_no', 'Job No.', 475, 111.4, 561, 122.4, 11, base=120.0)]
r = [band(136.5), band(159.5), band(182.4), band(204.3), band(227.3)]
F += [cell_field('company', 'Company', r[0][1], 10), cell_field('ctm_technician_1', 'CTM Technician 1', r[0][3], 10), cell_field('ctm_technician_1_extra', 'CTM Technician 1 (second box)', r[0][4], 10)]
F += [cell_field('company_rep', 'Company Rep', r[1][1], 10), cell_field('ctm_technician_2', 'CTM Technician 2', r[1][3], 10), cell_field('ctm_technician_2_extra', 'CTM Technician 2 (second box)', r[1][4], 10)]
F += [cell_field('location', 'Location', r[2][1], 10), cell_field('ctm_unit_1', 'CTM Unit', r[2][3], 10), cell_field('tong_1', 'Tong', r[2][5], 10)]
F += [cell_field('rig', 'Rig', r[3][1], 10), cell_field('ctm_unit_2', 'CTM Unit', r[3][3], 10), cell_field('tong_2', 'Tong', r[3][5], 10)]
F += [cell_field('well_no', 'Well No.', r[4][1], 10), cell_field('lubricant', 'Lubricant', r[4][3], 10), cell_field('fric_factor', 'Fric. Factor', r[4][5], 10)]
for i, y in enumerate((309.5, 329.3, 348.3, 368.1), 1):
    for c, n in zip(band(y), ('size', 'type', 'weight', 'grade', 'pipe_condition', 'optimum_torque_a', 'optimum_torque_b')):
        F.append(cell_field('pipe%d_%s' % (i, n), 'Pipe %d %s' % (i, n.replace('_', ' ')), c, 10))
for i, y in enumerate((451.2, 470.1, 489.1, 508.0), 1):
    for c, n in zip(band(y), ('size', 'reference', 'minimum', 'optimum', 'maximum', 'turns_low', 'turns_min', 'turns_max')):
        F.append(cell_field('torque%d_%s' % (i, n), 'Torque programme %d %s' % (i, n.replace('_', ' ')), c, 10))
for i, y in enumerate((576.1, 596.0, 616.9, 636.7), 1):
    for c, n in zip(band(y), ('size', 'joints_run', 'rejected', 'accepted', 'comments')):
        F.append(cell_field('run%d_%s' % (i, n), 'Joints %d %s' % (i, n.replace('_', ' ')), c, 10))
F += [pt_field('customer_name', 'Customer Name', 72, 715, 210, 735, 10, base=730.0), pt_field('ctm_technician_name', 'CTM Technician', 396, 715, 534, 735, 10, base=730.0)]
forms['CT'] = dict(key='CT', title='Computer Torque Monitoring Report', fields=F, ratings=[])

# ---------------- ST : Service Ticket (file name ST; the page itself says "Delivery Ticket No")
p = fitz.open('source/ST.pdf')[0]
F = from_runs([['company', 'contract_no'], ['rig_number', 'work_order_no'], ['well_number', 'date'], ['location', 'job_no']], dash_runs(p), 10, dates=('date',))
F.insert(0, pt_field('delivery_ticket_no', 'Delivery Ticket No', 157, 83.3, 300, 94.3, 11, base=92.0))
for y0, y1, cells in geom.bands(p, 200, 660):
    if not (cells and cells[0][4].isdigit()): continue          # only the numbered rows; the unnumbered closing rows of each table are not fields
    k = int(cells[0][4]); rest = cells[1:]
    if 220 < y0 < 420 and len(cells) == 9:
        cols = ['equipment_description', 'serial_numbers', 'departure_date', 'rig_up_date', 'rig_down_date', 'return_date', 'stand_by_days', 'operation_days']; pre = 'a'
    elif 440 < y0 < 540 and len(cells) == 9:
        cols = ['services_personnel', 'names', 'departure_date', 'start_job', 'finish_job', 'return', 'stand_by_days', 'operation_days']; pre = 'b'
    elif 560 < y0 < 650 and len(cells) == 6:
        cols = ['services_operation', 'size', 'quantity', 'length', 'optimum_torque']; pre = 'c'
    else: continue
    F += [cell_field('%s%d_%s' % (pre, k, nm), '%s item %d %s' % (pre.upper(), k, nm.replace('_', ' ')), c, 8) for c, nm in zip(rest, cols)]
for i, y in enumerate((698.5, 712.4, 726.3, 740.4), 1): F.append(pt_field('remarks_%d' % i, 'Remarks line %d' % i, 92, y - 11, 305, y + 1.5, 10, base=y - 2.2))
F += [pt_field('customer_line_1', 'Customer Name & Signature line 1', 321, 701.4, 549, 713.9, 10, base=710.2), pt_field('customer_line_2', 'Customer Name & Signature line 2', 321, 729.4, 549, 741.9, 10, base=738.2)]
forms['ST'] = dict(key='ST', title='Service Ticket', fields=F, ratings=[])

# ---------------- FR : Equipment Fault Report (made from Fault_Report.xls: Excel -> one-page PDF, source/FR.pdf)
p = fitz.open('source/FR.pdf')[0]
bs = [r for r in geom.bands(p, 100, 740) if len(r[2]) >= 1]
F = []
head = [r for r in bs if 100 < r[0] < 206]
for i, (nm_l, nm_r) in enumerate((('customer', 'date'), ('rig_name_number', 'job_type'), ('well_name_number', 'tubular_size'), ('lead_s_technician', 'job_commenced'), ('delivery_ticket_no', 'job_completed'))):
    cells = head[i][2]
    F.append(cell_field(nm_l, nm_l.replace('_', ' ').title(), cells[1], 10))
    f = cell_field(nm_r, nm_r.replace('_', ' ').title(), cells[3], 10)
    if nm_r == 'date': f['kind'] = 'date'
    F.append(f)
rows = [r for r in bs if 271 < r[0] < 610]
assert len(rows) == 18, len(rows)
for i, (y0, y1, cells) in enumerate(rows, 1):
    for c, nm in zip(cells, ('equipment_description', 'equipment_number', 'size', 'faults')):
        F.append(cell_field('eq%d_%s' % (i, nm), 'Equipment row %d %s' % (i, nm.replace('_', ' ')), c, 9))
rem = [r for r in bs if 609 < r[0] < 690]
assert len(rem) == 4, len(rem)
F.append(pt_field('remarks_1', 'Remarks line 1', 100, rem[0][0] + 1, rem[0][2][0][2] - 1, rem[0][1] - 1, 10, base=rem[0][1] - 5.5))
for i, (y0, y1, cells) in enumerate(rem[1:], 2): F.append(cell_field('remarks_%d' % i, 'Remarks line %d' % i, cells[0], 10))
st = [r for r in bs if 690 < r[0] < 736]
assert len(st) == 2, len(st)
F.append(cell_field('st_name_signature', 'S. T. Name & Signature', st[0][2][1], 10))
f = cell_field('st_date', 'Date', st[1][2][1], 10); f['kind'] = 'date'; F.append(f)
forms['FR'] = dict(key='FR', title='Equipment Fault Report', fields=F, ratings=[])

for k, f in forms.items():
    pg = fitz.open('source/%s.pdf' % k)[0]
    open('assets/bg_%s.svg' % k, 'w', encoding='utf8').write(pg.get_svg_image(text_as_path=True))
    f['page'] = [pg.rect.width, pg.rect.height]
    ids = [x['id'] for x in f['fields']]; assert len(ids) == len(set(ids)), 'duplicate field ids in ' + k
    print(k, len(f['fields']), 'fields', len(f['ratings']), 'rating spots')
json.dump(forms, open('assets/forms.json', 'w', encoding='utf8'))
