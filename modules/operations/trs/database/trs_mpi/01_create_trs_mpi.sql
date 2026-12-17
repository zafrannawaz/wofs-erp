-- TRS MPI database "trs_mpi" (PostgreSQL 16+): inventory + MPI / load-test / service tracking (from TRS_Inventory__MPI_.xlsx).
-- Nothing here is linked to the Delivery Ticket, the jobs database or any portal. Hooks for those are tables only (no foreign keys outside this DB).
-- Run:  psql -U postgres -h localhost -v ON_ERROR_STOP=1 -f 01_create_trs_mpi.sql
-- Safe to run twice (nothing is deleted).

SELECT 'CREATE DATABASE trs_mpi' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'trs_mpi')\gexec
\connect trs_mpi

-- 1. One row per Excel tab (equipment type)
CREATE TABLE IF NOT EXISTS categories (
  id SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  sheet_name TEXT NOT NULL UNIQUE,                       -- Excel tab name (spaces trimmed)
  test_label TEXT NOT NULL DEFAULT 'Load Test' CHECK (test_label IN ('Load Test','Pressure Test')),
  mpi_interval_days INTEGER NOT NULL DEFAULT 180,         -- default MPI cycle (sheet used =MPI On + 180)
  is_hidden BOOLEAN NOT NULL DEFAULT false,               -- tab was hidden in Excel
  sort_order INTEGER NOT NULL DEFAULT 0
);

-- 2. Inventory: one row per item (same 15 columns as every Excel tab)
CREATE TABLE IF NOT EXISTS equipment (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  category_id SMALLINT NOT NULL REFERENCES categories(id),
  sr_no INTEGER,                                          -- "No"
  keyword TEXT,                                           -- "Keyword"
  equipment_description TEXT,                             -- "Equipment Description"
  size TEXT,                                              -- "Size"
  asset_number TEXT,                                      -- "Asset Number" (NOT unique: sheet has repeats / placeholders like NN)
  mpi_on DATE,                                            -- "MPI On"
  mpi_due DATE,                                           -- "MPI Due"
  test_on DATE,                                           -- "Load Test On" / "Pressure Test On" (see categories.test_label)
  test_due DATE,                                          -- "Load Test Due" / "Pressure Test Due"
  test_applicable BOOLEAN NOT NULL DEFAULT true,          -- false where sheet says NA
  last_minor_service DATE,                                -- "Last Minor Service"
  last_major_service DATE,                                -- "Last Major Service"
  hours NUMERIC,                                          -- "HOURS"
  comment TEXT,                                           -- "Comment"
  extra_note TEXT,                                        -- stray notes found outside the table (column P)
  mpi_interval_days INTEGER,                              -- item cycle (180/365) where the sheet had a formula; NULL = category default
  status TEXT NOT NULL DEFAULT 'available' CHECK (status IN ('available','issued','quarantined','retired')),  -- [ASSUMPTION] for the future DN/stock link
  import_notes TEXT,                                      -- cells the import could not store as date/number (original value kept here)
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_equipment_asset ON equipment (asset_number);
CREATE INDEX IF NOT EXISTS idx_equipment_category ON equipment (category_id);
CREATE INDEX IF NOT EXISTS idx_equipment_mpi_due ON equipment (mpi_due);

-- 3. Calibration registers (hidden tabs in the workbook)
CREATE TABLE IF NOT EXISTS jam_load_cells (            -- tab "JAM LOAD CELL REGISTRY"
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  item_no INTEGER, jam_unit TEXT, load_cell TEXT, model TEXT, area_in2 NUMERIC,
  range_mamp TEXT, range_lbf NUMERIC, calibration_date DATE, calibration_due_date DATE,
  status TEXT, customer TEXT, location TEXT, import_notes TEXT
);
CREATE TABLE IF NOT EXISTS torque_gauges (             -- tab "TORQUE GAUGE"
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  item_no INTEGER, gauge_sn TEXT, gauge_model TEXT, max_torque_ftlbs NUMERIC, arm_length_in NUMERIC,
  load_cell_area NUMERIC, load_cell_sn TEXT, load_cell_model TEXT, max_pressure_psi NUMERIC,
  calibration_date DATE, calibration_due_date DATE, status TEXT, location TEXT, import_notes TEXT
);
CREATE TABLE IF NOT EXISTS master_gauges (             -- tab "Master Guage"
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  sn INTEGER, master_gauge TEXT, cal_date DATE, due_date DATE, import_notes TEXT
);
CREATE TABLE IF NOT EXISTS drifts (                    -- tab "Drifts"
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  sn INTEGER, pipe_size TEXT, ppf NUMERIC, drift_size NUMERIC, drift_length NUMERIC, drift_type TEXT,
  drift_sn TEXT, certificate_no TEXT, cal_date DATE, due_date DATE, import_notes TEXT
);

-- 4. Stock movements (placeholder for: DN takes items from inventory, new stock is added). NOT linked to any DN yet.
CREATE TABLE IF NOT EXISTS stock_movements (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  equipment_id BIGINT REFERENCES equipment(id),
  movement_type TEXT NOT NULL CHECK (movement_type IN ('new_stock','issue','return','transfer','adjustment')),
  moved_on DATE NOT NULL DEFAULT current_date,
  reference_no TEXT,                                    -- e.g. a DN number, plain text (no foreign key yet)
  qty NUMERIC NOT NULL DEFAULT 1,
  note TEXT, source TEXT NOT NULL DEFAULT 'manual', created_by TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 5. Inspection reports (vendor portal will write here; agents can review). Portal/vendor ids are plain text for now.
CREATE TABLE IF NOT EXISTS inspection_reports (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  equipment_id BIGINT NOT NULL REFERENCES equipment(id),
  inspection_type TEXT NOT NULL CHECK (inspection_type IN ('MPI','LOAD_TEST','PRESSURE_TEST','MINOR_SERVICE','MAJOR_SERVICE')),
  performed_on DATE NOT NULL,
  result TEXT NOT NULL CHECK (result IN ('PASS','FAIL','CONDITIONAL')),
  next_due DATE,                                         -- if empty, performed_on + interval is used
  hours NUMERIC,
  report_no TEXT, remarks TEXT, attachment_path TEXT,
  vendor_name TEXT, vendor_user_ref TEXT,                -- later: portal user id
  source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('vendor_portal','manual','agent')),
  agent_run_id TEXT,                                     -- set when an AI agent created/reviewed the report
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','submitted','approved','rejected')),
  submitted_by TEXT, submitted_at TIMESTAMPTZ, reviewed_by TEXT, reviewed_at TIMESTAMPTZ, applied_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_insp_equipment ON inspection_reports (equipment_id);
CREATE INDEX IF NOT EXISTS idx_insp_status ON inspection_reports (status);

-- 6. Agent connectivity: event outbox + task queue (empty until agents are connected)
CREATE TABLE IF NOT EXISTS events (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  event_type TEXT NOT NULL,                              -- e.g. inspection_report.submitted, inspection.applied, equipment.mpi_overdue
  entity_type TEXT NOT NULL, entity_id BIGINT,
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  processed_at TIMESTAMPTZ, processed_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_unprocessed ON events (id) WHERE processed_at IS NULL;

CREATE TABLE IF NOT EXISTS agent_tasks (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  task_type TEXT NOT NULL,                               -- e.g. review_inspection_report, check_mpi_due
  entity_type TEXT, entity_id BIGINT,
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','needs_approval','done','failed')),
  agent_name TEXT, requires_human_approval BOOLEAN NOT NULL DEFAULT true,
  result JSONB, approved_by TEXT, approved_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- updated_at helper
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN NEW.updated_at = now(); RETURN NEW; END; $$ LANGUAGE plpgsql;
DO $$ DECLARE t TEXT; BEGIN
  FOREACH t IN ARRAY ARRAY['equipment','inspection_reports','agent_tasks'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS trg_%1$s_updated ON %1$s', t);
    EXECUTE format('CREATE TRIGGER trg_%1$s_updated BEFORE UPDATE ON %1$s FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t);
  END LOOP;
END $$;

-- Every new event also pings listeners instantly (agents can LISTEN erp_events instead of polling)
CREATE OR REPLACE FUNCTION notify_event() RETURNS trigger AS $$
BEGIN PERFORM pg_notify('erp_events', NEW.id::text); RETURN NEW; END; $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_events_notify ON events;
CREATE TRIGGER trg_events_notify AFTER INSERT ON events FOR EACH ROW EXECUTE FUNCTION notify_event();

-- A report moving to 'submitted' raises an event (an agent or a supervisor picks it up)
CREATE OR REPLACE FUNCTION inspection_report_events() RETURNS trigger AS $$
BEGIN
  IF NEW.status = 'submitted' AND (TG_OP = 'INSERT' OR OLD.status IS DISTINCT FROM 'submitted') THEN
    NEW.submitted_at = COALESCE(NEW.submitted_at, now());
    INSERT INTO events(event_type, entity_type, entity_id, payload)
    VALUES ('inspection_report.submitted', 'inspection_report', NEW.id,
            jsonb_build_object('equipment_id', NEW.equipment_id, 'inspection_type', NEW.inspection_type, 'result', NEW.result, 'source', NEW.source));
  END IF;
  RETURN NEW;
END; $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_inspection_events ON inspection_reports;
CREATE TRIGGER trg_inspection_events BEFORE INSERT OR UPDATE ON inspection_reports FOR EACH ROW EXECUTE FUNCTION inspection_report_events();

-- Approved PASS report -> inventory dates are updated "directly". FAIL / CONDITIONAL never change dates (only raise an event).
CREATE OR REPLACE FUNCTION apply_inspection_report(p_report_id BIGINT) RETURNS TEXT AS $$
DECLARE r inspection_reports%ROWTYPE; e equipment%ROWTYPE; c categories%ROWTYPE; due DATE; msg TEXT;
BEGIN
  SELECT * INTO r FROM inspection_reports WHERE id = p_report_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'report % not found', p_report_id; END IF;
  IF r.status <> 'approved' THEN RAISE EXCEPTION 'report % is % - only approved reports can be applied', p_report_id, r.status; END IF;
  IF r.applied_at IS NOT NULL THEN RETURN 'already applied'; END IF;
  SELECT * INTO e FROM equipment WHERE id = r.equipment_id FOR UPDATE;
  SELECT * INTO c FROM categories WHERE id = e.category_id;
  IF r.result <> 'PASS' THEN
    msg := 'result ' || r.result || ': dates not changed';
  ELSE
    due := COALESCE(r.next_due, r.performed_on + COALESCE(e.mpi_interval_days, c.mpi_interval_days));
    IF r.inspection_type = 'MPI' THEN UPDATE equipment SET mpi_on = r.performed_on, mpi_due = due WHERE id = e.id;
    ELSIF r.inspection_type IN ('LOAD_TEST','PRESSURE_TEST') THEN UPDATE equipment SET test_on = r.performed_on, test_due = due WHERE id = e.id;
    ELSIF r.inspection_type = 'MINOR_SERVICE' THEN UPDATE equipment SET last_minor_service = r.performed_on WHERE id = e.id;
    ELSE UPDATE equipment SET last_major_service = r.performed_on WHERE id = e.id; END IF;
    IF r.hours IS NOT NULL THEN UPDATE equipment SET hours = r.hours WHERE id = e.id; END IF;
    msg := 'equipment ' || e.id || ' updated';
  END IF;
  UPDATE inspection_reports SET applied_at = now() WHERE id = r.id;
  INSERT INTO events(event_type, entity_type, entity_id, payload)
  VALUES ('inspection.applied', 'equipment', e.id, jsonb_build_object('report_id', r.id, 'result', r.result, 'type', r.inspection_type, 'message', msg));
  RETURN msg;
END; $$ LANGUAGE plpgsql;

-- 7. Same view the Excel sheets had: "Days Until MPI Due" / "Days Until LT Due" are calculated, not stored
CREATE OR REPLACE VIEW v_equipment AS
SELECT e.id, c.sheet_name AS category, e.sr_no, e.keyword, e.equipment_description, e.size, e.asset_number,
       e.mpi_on, e.mpi_due, (e.mpi_due - current_date) AS days_until_mpi_due,
       CASE WHEN e.mpi_due IS NULL THEN 'no date' WHEN e.mpi_due < current_date THEN 'overdue'
            WHEN e.mpi_due <= current_date + 30 THEN 'due within 30 days' ELSE 'ok' END AS mpi_status,
       c.test_label, e.test_on, e.test_due, e.test_applicable, (e.test_due - current_date) AS days_until_test_due,
       e.last_minor_service, e.last_major_service, e.hours, e.comment, e.extra_note, e.status
FROM equipment e JOIN categories c ON c.id = e.category_id
ORDER BY c.sort_order, e.sr_no, e.id;
