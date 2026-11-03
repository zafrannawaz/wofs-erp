-- TRS department database (PostgreSQL 16+). One table: jobs = the TRS job register (49 headings, same order as the Excel sheet).
-- Nothing is linked to any other table. All data columns are TEXT for now (entry formats not confirmed).
-- Run (PowerShell):  psql -U postgres -h localhost -v ON_ERROR_STOP=1 -f 01_create_trs.sql
-- Safe to run twice: it does not delete or overwrite anything.

SELECT 'CREATE DATABASE trs' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'trs')\gexec
\connect trs

CREATE TABLE IF NOT EXISTS jobs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  job_no TEXT NOT NULL UNIQUE,              -- JOB #
  job_size TEXT,                            -- JOB SIZE
  customer TEXT,                            -- CUSTOMER
  rig_name TEXT,                            -- RIG NAME
  well_no TEXT,                             -- WELL #
  st_dt_no TEXT,                            -- ST # / DT #
  power_unit_no TEXT,                       -- POWER UNIT#
  tong_no TEXT,                             -- TONG #
  fms_no TEXT,                              -- FMS #
  spider_no TEXT,                           -- SPIDER #
  chrome_standard TEXT,                     -- CHROME/ STANDARD
  po_contract_no TEXT,                      -- PO # / CONTRACT#
  jam_no TEXT,                              -- JAM#
  erat_order_no TEXT,                       -- ERAT ORDER #
  date_of_delivery TEXT,                    -- DATE OF DELIVERY
  erat_dn_no TEXT,                          -- ERAT DN #
  date_of_return TEXT,                      -- DATE OF RETURN
  no_of_joints TEXT,                        -- NO. OF JOINTS
  length_of_tubuler TEXT,                   -- LENGTH OF TUBULER
  trajectory TEXT,                          -- TRAJECTORY ( HORI/VERT )
  tubuler_weight TEXT,                      -- TUBULER WEIGHT
  job_type TEXT,                            -- JOB TYPE
  optimum_torque TEXT,                      -- OPTIMUM TORQUE
  connection_type TEXT,                     -- CONNECTION TYPE
  casing_tubing_grade TEXT,                 -- CASING/ TUBING GRADE
  average_joints_per_hour TEXT,             -- AVERAGE JOINTS PER HOUR
  total_job_time TEXT,                      -- TOTAL JOB TIME (RIG UP TO RIG DOWN)
  equipment_rig_up_time TEXT,               -- EQUIPMENT RIG UP TIME
  equipment_rig_down_time TEXT,             -- EQUIPMENT RIG DOWN TIME
  tubular_transfer TEXT,                    -- TUBULAR TRANSFER
  net_job_time TEXT,                        -- NET JOB TIME (EXCLUDE CIR TIME)
  total_circulating_time TEXT,              -- TOTAL CIRCULATING TIME
  supervisor TEXT,                          -- SUPERVISOR
  tong_operator_1 TEXT,                     -- TONG OPERATOR 1
  tong_operator_2 TEXT,                     -- TONG OPERATOR 2
  jam_operator_1 TEXT,                      -- JAM OPERATOR 1
  jam_operator_2 TEXT,                      -- JAM OPERATOR 2
  stabber_1 TEXT,                           -- STABBER 1
  stabber_2 TEXT,                           -- STABBER 2
  technician_trainee TEXT,                  -- TECHNICIAN / TRAINEE
  personnel_attitude_experience TEXT,       -- PERSONNEL ATITUDE & EXPERIENCE
  safety_practice_performance TEXT,         -- SAFETY PRACTICE AND PERFORMANCE
  equipment_appearance_conditions TEXT,     -- EQUIPMENT APPEARANCE AND CONDITIONS
  equipment_performance TEXT,               -- EQUIPMENT PERFORMANCE
  service_support_from_operation_base TEXT, -- SERVICE AND SUPPORT FORM OPERATION BASE
  performance_rating TEXT,                  -- PERFORMANCE RATING
  client_evaluation_comments TEXT,          -- CLIENT EVALUATION COMMENTS
  file_send_to_ac TEXT,                     -- File Send to A/C
  po_no TEXT,                               -- PO No#
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN NEW.updated_at = now(); RETURN NEW; END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_jobs_updated ON jobs;
CREATE TRIGGER trg_jobs_updated BEFORE UPDATE ON jobs
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE INDEX IF NOT EXISTS idx_jobs_customer ON jobs (customer);
CREATE INDEX IF NOT EXISTS idx_jobs_rig ON jobs (rig_name);
CREATE INDEX IF NOT EXISTS idx_jobs_delivery ON jobs (date_of_delivery);

-- Excel heading shown as the column comment (visible in pgAdmin: column > Properties > Comment)
COMMENT ON COLUMN jobs.job_no IS 'JOB #';
COMMENT ON COLUMN jobs.job_size IS 'JOB SIZE';
COMMENT ON COLUMN jobs.customer IS 'CUSTOMER';
COMMENT ON COLUMN jobs.rig_name IS 'RIG NAME';
COMMENT ON COLUMN jobs.well_no IS 'WELL #';
COMMENT ON COLUMN jobs.st_dt_no IS 'ST # / DT #';
COMMENT ON COLUMN jobs.power_unit_no IS 'POWER UNIT#';
COMMENT ON COLUMN jobs.tong_no IS 'TONG #';
COMMENT ON COLUMN jobs.fms_no IS 'FMS #';
COMMENT ON COLUMN jobs.spider_no IS 'SPIDER #';
COMMENT ON COLUMN jobs.chrome_standard IS 'CHROME/ STANDARD';
COMMENT ON COLUMN jobs.po_contract_no IS 'PO # / CONTRACT#';
COMMENT ON COLUMN jobs.jam_no IS 'JAM#';
COMMENT ON COLUMN jobs.erat_order_no IS 'ERAT ORDER #';
COMMENT ON COLUMN jobs.date_of_delivery IS 'DATE OF DELIVERY';
COMMENT ON COLUMN jobs.erat_dn_no IS 'ERAT DN #';
COMMENT ON COLUMN jobs.date_of_return IS 'DATE OF RETURN';
COMMENT ON COLUMN jobs.no_of_joints IS 'NO. OF JOINTS';
COMMENT ON COLUMN jobs.length_of_tubuler IS 'LENGTH OF TUBULER';
COMMENT ON COLUMN jobs.trajectory IS 'TRAJECTORY ( HORI/VERT )';
COMMENT ON COLUMN jobs.tubuler_weight IS 'TUBULER WEIGHT';
COMMENT ON COLUMN jobs.job_type IS 'JOB TYPE';
COMMENT ON COLUMN jobs.optimum_torque IS 'OPTIMUM TORQUE';
COMMENT ON COLUMN jobs.connection_type IS 'CONNECTION TYPE';
COMMENT ON COLUMN jobs.casing_tubing_grade IS 'CASING/ TUBING GRADE';
COMMENT ON COLUMN jobs.average_joints_per_hour IS 'AVERAGE JOINTS PER HOUR';
COMMENT ON COLUMN jobs.total_job_time IS 'TOTAL JOB TIME (RIG UP TO RIG DOWN)';
COMMENT ON COLUMN jobs.equipment_rig_up_time IS 'EQUIPMENT RIG UP TIME';
COMMENT ON COLUMN jobs.equipment_rig_down_time IS 'EQUIPMENT RIG DOWN TIME';
COMMENT ON COLUMN jobs.tubular_transfer IS 'TUBULAR TRANSFER';
COMMENT ON COLUMN jobs.net_job_time IS 'NET JOB TIME (EXCLUDE CIR TIME)';
COMMENT ON COLUMN jobs.total_circulating_time IS 'TOTAL CIRCULATING TIME';
COMMENT ON COLUMN jobs.supervisor IS 'SUPERVISOR';
COMMENT ON COLUMN jobs.tong_operator_1 IS 'TONG OPERATOR 1';
COMMENT ON COLUMN jobs.tong_operator_2 IS 'TONG OPERATOR 2';
COMMENT ON COLUMN jobs.jam_operator_1 IS 'JAM OPERATOR 1';
COMMENT ON COLUMN jobs.jam_operator_2 IS 'JAM OPERATOR 2';
COMMENT ON COLUMN jobs.stabber_1 IS 'STABBER 1';
COMMENT ON COLUMN jobs.stabber_2 IS 'STABBER 2';
COMMENT ON COLUMN jobs.technician_trainee IS 'TECHNICIAN / TRAINEE';
COMMENT ON COLUMN jobs.personnel_attitude_experience IS 'PERSONNEL ATITUDE & EXPERIENCE';
COMMENT ON COLUMN jobs.safety_practice_performance IS 'SAFETY PRACTICE AND PERFORMANCE';
COMMENT ON COLUMN jobs.equipment_appearance_conditions IS 'EQUIPMENT APPEARANCE AND CONDITIONS';
COMMENT ON COLUMN jobs.equipment_performance IS 'EQUIPMENT PERFORMANCE';
COMMENT ON COLUMN jobs.service_support_from_operation_base IS 'SERVICE AND SUPPORT FORM OPERATION BASE';
COMMENT ON COLUMN jobs.performance_rating IS 'PERFORMANCE RATING';
COMMENT ON COLUMN jobs.client_evaluation_comments IS 'CLIENT EVALUATION COMMENTS';
COMMENT ON COLUMN jobs.file_send_to_ac IS 'File Send to A/C';
COMMENT ON COLUMN jobs.po_no IS 'PO No#';
