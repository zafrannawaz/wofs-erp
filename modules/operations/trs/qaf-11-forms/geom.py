"""Table-grid helpers: finds the cells of the ruled tables in a PDF page (used by build_forms.py)."""
def raw_segments(p):
    H, V = [], []
    for d in p.get_drawings():
        for it in d['items']:
            if it[0] == 're':
                r = it[1]
                if r.height <= 1.6 and r.width > 2: H.append((round((r.y0 + r.y1) / 2, 1), r.x0, r.x1))
                elif r.width <= 1.6 and r.height > 2: V.append((round((r.x0 + r.x1) / 2, 1), r.y0, r.y1))
            elif it[0] == 'l':                                   # PDFs made by LibreOffice/Excel draw borders as lines
                a, b = it[1], it[2]
                if abs(a.y - b.y) < 0.3 and abs(a.x - b.x) > 2: H.append((round(a.y, 1), min(a.x, b.x), max(a.x, b.x)))
                elif abs(a.x - b.x) < 0.3 and abs(a.y - b.y) > 2: V.append((round(a.x, 1), min(a.y, b.y), max(a.y, b.y)))
    return H, V

def merge(lst, tol=1.5):
    out = []
    for pos, a, b in sorted(lst):
        for i, (p2, a2, b2) in enumerate(out):
            if abs(p2 - pos) <= tol and a <= b2 + 2 and b >= a2 - 2: out[i] = (p2, min(a, a2), max(b, b2)); break
        else: out.append((pos, a, b))
    return out

def bands(p, ymin=0, ymax=9999):
    """rows between consecutive horizontal lines; per row the cells between the vertical lines that span that row"""
    H, V = raw_segments(p); H = merge(H); V = merge(V)
    ys = sorted({round(y, 1) for y, _, _ in H if ymin <= y <= ymax})
    words = p.get_text('words'); rows = []
    for y0, y1 in zip(ys, ys[1:]):
        if y1 - y0 < 8: continue
        xs = sorted({round(x, 1) for x, a, b in V if a - 2 <= y0 + 1 and b + 2 >= y1 - 1}); xs2 = []
        for x in xs:
            if not xs2 or x - xs2[-1] > 3: xs2.append(x)
        cells = []
        for xa, xb in zip(xs2, xs2[1:]):
            txt = ' '.join(w[4] for w in words if xa <= (w[0] + w[2]) / 2 <= xb and y0 <= (w[1] + w[3]) / 2 <= y1)
            cells.append((xa, y0, xb, y1, txt))
        rows.append((y0, y1, cells))
    return rows
