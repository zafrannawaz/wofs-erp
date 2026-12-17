# Equipment Maintenance Record (QAF-11-030)

Stand-alone web form + official PDF/Word, made by filling the ORIGINAL QA template (`QAF-11-030_template.docx`) - layout, logo, header and footer untouched.
Nothing is saved on the server and nothing is linked to any other form or database. (Drafts are kept only in the browser so a reload does not lose typing.)

Run:  `.\start_equipment_maintenance_record.ps1`  (or `python server.py`)  ->  http://localhost:8005      Needs: Python 3.9+, `pip install lxml`, LibreOffice.
Buttons: Print (official PDF) | Download PDF | Download Word | Clear form.
When QA issues a new version of the form: replace `QAF-11-030_template.docx` (the cell positions are in `fill_*.py`).
