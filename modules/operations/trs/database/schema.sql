-- TRS department database (SQLite). Single table: the TRS job register.
-- Same 49 headings, same order as the Excel sheet. Nothing is linked to any other table yet.
-- Every column is TEXT for now (entry formats not confirmed); types can be tightened later.

CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_no TEXT NOT NULL UNIQUE,  -- JOB #
  job_size TEXT,  -- JOB SIZE
  customer TEXT,  -- CUSTOMER
  rig_name TEXT,  -- RIG NAME
  well_no TEXT,  -- WELL #
  st_dt_no TEXT,  -- ST # / DT #
  power_unit_no TEXT,  -- POWER UNIT#
  tong_no TEXT,  -- TONG #
  fms_no TEXT,  -- FMS #
  spider_no TEXT,  -- SPIDER #
  chrome_standard TEXT,  -- CHROME/ STANDARD
  po_contract_no TEXT,  -- PO # / CONTRACT#
  jam_no TEXT,  -- JAM#
  erat_order_no TEXT,  -- ERAT ORDER #
  date_of_delivery TEXT,  -- DATE OF DELIVERY
  erat_dn_no TEXT,  -- ERAT DN #
  date_of_return TEXT,  -- DATE OF RETURN
  no_of_joints TEXT,  -- NO. OF JOINTS
  length_of_tubuler TEXT,  -- LENGTH OF TUBULER
  trajectory TEXT,  -- TRAJECTORY ( HORI/VERT )
  tubuler_weight TEXT,  -- TUBULER WEIGHT
  job_type TEXT,  -- JOB TYPE
  optimum_torque TEXT,  -- OPTIMUM TORQUE
  connection_type TEXT,  -- CONNECTION TYPE
  casing_tubing_grade TEXT,  -- CASING/ TUBING GRADE
  average_joints_per_hour TEXT,  -- AVERAGE JOINTS PER HOUR
  total_job_time TEXT,  -- TOTAL JOB TIME (RIG UP TO RIG DOWN)
  equipment_rig_up_time TEXT,  -- EQUIPMENT RIG UP TIME
  equipment_rig_down_time TEXT,  -- EQUIPMENT RIG DOWN TIME
  tubular_transfer TEXT,  -- TUBULAR TRANSFER
  net_job_time TEXT,  -- NET JOB TIME (EXCLUDE CIR TIME)
  total_circulating_time TEXT,  -- TOTAL CIRCULATING TIME
  supervisor TEXT,  -- SUPERVISOR
  tong_operator_1 TEXT,  -- TONG OPERATOR 1
  tong_operator_2 TEXT,  -- TONG OPERATOR 2
  jam_operator_1 TEXT,  -- JAM OPERATOR 1
  jam_operator_2 TEXT,  -- JAM OPERATOR 2
  stabber_1 TEXT,  -- STABBER 1
  stabber_2 TEXT,  -- STABBER 2
  technician_trainee TEXT,  -- TECHNICIAN / TRAINEE
  personnel_attitude_experience TEXT,  -- PERSONNEL ATITUDE & EXPERIENCE
  safety_practice_performance TEXT,  -- SAFETY PRACTICE AND PERFORMANCE
  equipment_appearance_conditions TEXT,  -- EQUIPMENT APPEARANCE AND CONDITIONS
  equipment_performance TEXT,  -- EQUIPMENT PERFORMANCE
  service_support_from_operation_base TEXT,  -- SERVICE AND SUPPORT FORM OPERATION BASE
  performance_rating TEXT,  -- PERFORMANCE RATING
  client_evaluation_comments TEXT,  -- CLIENT EVALUATION COMMENTS
  file_send_to_ac TEXT,  -- File Send to A/C
  po_no TEXT,  -- PO No#
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
