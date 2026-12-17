# TPT Job Order (QAF-034 Issue 2 Jan 2023)  -  Operations > TRS

Files
  index.html              data-entry form (same measurements as the Word file)
  QAF-034_template.docx   QA-controlled original. Never edit by hand; QA replaces it when the format changes.
  fill_tpt.py             writes ONLY cell text into the template (header, logo, footer, borders, shading untouched)
  server.py               local server: form + /print -> official PDF
  sample.json             example data

Run
  1. Python 3.9+, LibreOffice, and `pip install lxml`
  2. cd  ...\operations\trs\tpt-job-order
  3. python server.py         ->  http://localhost:8002
  4. Fill form -> "Print (official PDF)".

Rules
  - Form starts with 10 trip rows; '+ Add trip row' goes up to 29 trips per TPT.
  - Print: trips 1-5 on page 1 (the template's own table); trips 6+ continue on extra pages built from the same
    header/trip rows (8 per page, header row repeated, SR# continues). Special Note + invoice line print on the last page.
  - SR# numbers itself for rows that have data.
  - Trip Date has Start/End; Driver, Vehicle and Initiated/Approved print on two lines in their cell.
  - Footer "QAF-034 Issue 2 Jan 2023" prints only (not on screen).

Field sources (not connected yet - every field is plain editable now; each input has a data-src tag)
  dn      client, clientContact, instructionRef, rig, well, jobNo      -> to come from the Delivery Ticket
  portal  transporter, vendorContact, driverName, driverContact, vehicleType, vehicleNo -> to come from the transporter login portal
  manual  date, requestNo, startDate, endDate, tripType, route, elapsed, initiatedBy, approvedBy

Hooks for auto-fill / agents (browser console or later code)
  TPT.getData()            -> JSON of the whole form
  TPT.setData({...})       -> fill fields (same keys as sample.json)
  TPT.lock(['client','rig']) -> make auto-filled fields read-only
  POST /print with that JSON -> PDF   (an agent can call this with no screen)
