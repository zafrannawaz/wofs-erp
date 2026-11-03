# QAF-002 Delivery Ticket – setup

Files
- `index.html`          Data-entry form (same measurements as the Excel: column widths, row heights, fonts, logo)
- `QAF-002_template.xlsx` The QA-controlled original. NEVER edit it by hand; QA replaces this file when the format changes.
- `fill_template.py`    Writes only cell values into the template (borders, fonts, logo, footer, print setup stay identical)
- `server.py`           Local server: form + `/print` -> official PDF
- `sample.json`         Example data

Run (Windows/Mac/Linux)
1. Install Python 3.9+ and LibreOffice (libreoffice.org).
2. `pip install lxml`
3. In this folder: `python server.py`
4. Open http://localhost:8000 , fill the form, click **Print (official PDF)**.

If LibreOffice is not found, set SOFFICE to its path, e.g. (Windows)
`set SOFFICE="C:\Program Files\LibreOffice\program\soffice.exe"`

Rules built in
- Editable: Del No (typed manually, e.g. 11-26/0001), Job No, Date, Contact, Client, Rig, Well, Client Ref #, Transport, Raised By, items (Item, Qty, Serial No, Description, Protectors, Comments), Checked by, Received by, Vehicle No.
- Auto: bottom DATE follows the top Date (same as Excel `=C7`).
- Protectors: free entry, no formula (template formula `=B13*2` is removed in output).
- Time: left blank for handwriting.
- Sample names from the old file (Bilal, Adeel, NGR-422) are NOT carried over.

Note: some template cells have coloured fonts (e.g. red/green). The PDF keeps the template's own styles; if that is unintended, QA should fix it once in QAF-002_template.xlsx.
