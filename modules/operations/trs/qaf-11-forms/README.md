# QAF-11 forms: Operation Report (OR), Computer Torque Monitoring Report (CT), Service Ticket (ST), Equipment Fault Report (FR)

Built from the original PDFs in source\ (FR was made from Fault_Report.xls: Excel -> one-page PDF, same layout). Nothing is redrawn or changed:
  - the web page IS the original PDF (assets\bg_*.svg) with input boxes placed exactly on its blanks / empty table cells
  - "Print (official PDF)" writes your text onto the ORIGINAL PDF (print_overlay.py); logo, lines, labels, footer stay untouched

Run
  pip install pypdf reportlab
  cd ...\trs\qaf-11-forms
  .\start_qaf11.ps1        (or: python qaf11_server.py)     ->  http://localhost:8004
  Pages: /f/OR  /f/CT  /f/ST  /f/FR

Fields: OR 49 + 25 rating spots (click a number to circle it, click again to clear) / CT 99 / ST 234 / FR 88 (header 10, equipment table 18 rows x 4, remarks 4 lines, S.T. name and date).
Printing writes text in the PDF's built-in Helvetica (Latin letters/numbers). Long text is shrunk to fit its box.
Not linked to any database, DN, job or portal. Nothing is saved.

If a PDF changes: replace the file in source\ and run  pip install pymupdf  then  python build_forms.py
(field positions are re-detected from the new PDF; check names in build_forms.py if the layout changed).
