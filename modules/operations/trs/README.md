# TRS backend (Operations > TRS)

Folder: modules\operations\trs\
  database\schema.sql        one table: jobs (49 TRS register headings, same order as Excel)
  database\job_fields.json   Excel heading -> column name
  database\trs.db           created automatically on first run
  backend\app.py            small API (needs no install)

Run:   cd backend   then   python app.py     ->  http://localhost:8001/api/health

If you ran an earlier version, delete database\trs.db first so the new table is created.

API:  GET /api/jobs?q=   POST /api/jobs   GET /api/jobs/{job_no}   PUT /api/jobs/{job_no}
Nothing is linked to other tables yet. Delivery tickets and links will be added when you specify them.
