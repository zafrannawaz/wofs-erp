# trs_mpi - TRS inventory + MPI / load test / service database (PostgreSQL)

Source: TRS_Inventory__MPI_.xlsx (36 tabs). Nothing is linked to the Delivery Ticket, jobs database or any portal.

Files
  01_create_trs_mpi.sql   creates database trs_mpi: tables, view v_equipment, inspection function, agent hooks (safe to run twice)
  02_load_mpi_data.sql    one-time load of all data from the Excel (refuses to run twice)
  build_mpi_data.py       regenerates 02 + import_report.md from the Excel (pip install openpyxl)
  import_report.md        what was skipped / flagged / duplicated
  TRS_Inventory__MPI_.xlsx  original source

Run (PowerShell, in this folder)
  psql -U postgres -h localhost -v ON_ERROR_STOP=1 -f 01_create_trs_mpi.sql
  psql -U postgres -h localhost -d trs_mpi -v ON_ERROR_STOP=1 -f 02_load_mpi_data.sql
Check:  psql -U postgres -h localhost -d trs_mpi -c "SELECT count(*) FROM equipment;"     -> 1285

Tables
  categories (32 tabs) / equipment (1285 items) / jam_load_cells / torque_gauges / master_gauges / drifts
  view v_equipment = the old sheet: Days Until MPI Due / LT Due are calculated every day, status overdue / due within 30 days / ok
  stock_movements (empty)      future: DN takes items out, new stock comes in (reference_no is plain text, no link)
  inspection_reports (empty)   future: vendor portal writes here; approved PASS report -> SELECT apply_inspection_report(id) updates equipment dates
  events + agent_tasks (empty) agent connectivity: events are written automatically; NOTIFY channel "erp_events" wakes listeners
