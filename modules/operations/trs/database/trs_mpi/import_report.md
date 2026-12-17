# TRS MPI import report

Equipment rows: **1285** in 32 tabs; calibration register rows: **78**; blank placeholder rows skipped: 146.

## Per tab / notes
```
OK Power Tongs                    40 rows (Load Test)
OK Power Units                    21 rows (Pressure Test)
OK Bucking Frame                   5 rows (Load Test)
D.P.A.O INSERTS row 11: asset_number was a date in Excel (3219-02-01); original text unknown
OK D.P.A.O INSERTS                17 rows (Load Test)
OK Spider Elevator                24 rows (Load Test)
OK SPIDER BOTTOM GUIDE            28 rows (Load Test)
Spider Elevator Inserts row 55: mpi_on='Asset number ?'
Spider Elevator Inserts row 56: mpi_on='Asset number ?'
Spider Elevator Inserts row 57: mpi_on='Asset number ?'
Spider Elevator Inserts row 58: mpi_on='Asset number ?'
OK Spider Elevator Inserts        59 rows (Load Test)
Side Door row 36: hours=datetime.time(17, 15)
Side Door row 69: hours='7 hrs'
OK Side Door                      90 rows (Load Test)
OK Dual Completion                 9 rows (Load Test)
OK FMS                             7 rows (Load Test)
OK Center latch                   25 rows (Load Test)
Single Joint Elevator row 29: last_major_service='                                                 '
Single Joint Elevator row 71: hours=datetime.time(17, 15)
Single Joint Elevator row 76: hours='20 HRS'
Single Joint Elevator row 78: hours='103 HRS'
Single Joint Elevator row 85: hours='9 + 1.3'
OK Single Joint Elevator         179 rows (Load Test)
OK B.T Elevator                   21 rows (Load Test)
OK HYT YT YC HYC INSERT           67 rows (Load Test)
Rotary Handslip row 102: asset_number was a date in Excel (2572-01-01); original text unknown
OK Rotary Handslip               102 rows (Load Test)
Casing Handslip row 7: asset_number was a date in Excel (2572-01-01); original text unknown
Casing Handslip row 23: hours='17 Hrs & 15 mints'
OK Casing Handslip                43 rows (Load Test)
OK FILLUP TOOL                     4 rows (Load Test)
MANUAL TONG row 22: asset_number was a date in Excel (5047-01-01); original text unknown
MANUAL TONG row 23: asset_number was a date in Excel (5047-02-01); original text unknown
OK MANUAL TONG                    37 rows (Load Test)
HYT, HYC row 140: skipped (no description/asset) values={15: 'NEW ARRIVEL'}
HYT, HYC row 141: skipped (no description/asset) values={15: 'NEW ARRIVEL'}
HYT, HYC row 142: skipped (no description/asset) values={15: 'NEW ARRIVEL'}
HYT, HYC row 143: skipped (no description/asset) values={15: 'NEW ARRIVEL'}
HYT, HYC row 144: skipped (no description/asset) values={15: 'NEW ARRIVEL'}
HYT, HYC row 145: skipped (no description/asset) values={15: 'NEW ARRIVEL'}
OK HYT, HYC                       41 rows (Load Test)
OK MANUAL TONG HANDLE             10 rows (Load Test)
OK MANUAL TONG SEGMENT           105 rows (Load Test)
OK DC DOLLY                        2 rows (Pressure Test)
Casing Bails row 6: last_major_service=33
OK Casing Bails                    7 rows (Pressure Test)
OK Safety Clamp                   43 rows (Load Test)
OK Spring Hanger                   7 rows (Load Test)
OK Lifting Cylinder                8 rows (Load Test)
OK Slings                         83 rows (Load Test)
OK SHACKLES                      113 rows (Load Test)
D.P.A.O ELEVATOR INSERTS row 11: asset_number was a date in Excel (3219-02-01); original text unknown
OK D.P.A.O ELEVATOR INSERTS       17 rows (Load Test)
OK BOWL                            8 rows (Load Test)
OK Pup Joints                     52 rows (Load Test)
OK Pumping Sub                    11 rows (Load Test)
OK JAM LOAD CELL REGISTRY         19 rows
OK TORQUE GAUGE                   18 rows
OK Master Guage                    1 rows
OK Drifts                         40 rows
```

## Duplicate asset numbers inside the same tab (33)
These are kept as they are in the sheet; they need a human decision.

- Casing Handslip: `TRD 33981` appears on rows 20, 32
- D.P.A.O ELEVATOR INSERTS: `88204-1` appears on rows 2, 3, 4, 5
- D.P.A.O ELEVATOR INSERTS: `88208` appears on rows 6, 7, 8, 9, 10
- D.P.A.O ELEVATOR INSERTS: `88209-2` appears on rows 12, 13, 14
- D.P.A.O ELEVATOR INSERTS: `88209-3` appears on rows 15, 16, 17, 18
- D.P.A.O INSERTS: `88204-1` appears on rows 2, 3, 4, 5
- D.P.A.O INSERTS: `88208` appears on rows 6, 7, 8, 9, 10
- D.P.A.O INSERTS: `88209-2` appears on rows 12, 13, 14
- D.P.A.O INSERTS: `88209-3` appears on rows 15, 16, 17, 18
- HYT YT YC HYC INSERT: `WS 290` appears on rows 37, 51
- MANUAL TONG SEGMENT: `HT 50` appears on rows 2, 3, 4, 5, 6, 7, 10
- MANUAL TONG SEGMENT: `TC 162152` appears on rows 76, 78
- MANUAL TONG SEGMENT: `TC 203345` appears on rows 18, 19
- Pup Joints: `PJ 002` appears on rows 22, 45
- Pup Joints: `PJ 006` appears on rows 24, 43
- Pup Joints: `PJ 011` appears on rows 23, 44
- SHACKLES: `SH 117` appears on rows 107, 114
- SHACKLES: `SH 121` appears on rows 38, 72
- SHACKLES: `SH 285` appears on rows 26, 102
- SHACKLES: `SH 33` appears on rows 37, 44
- SHACKLES: `SH 403` appears on rows 10, 68
- SHACKLES: `SH 77` appears on rows 63, 89
- SHACKLES: `SH 78` appears on rows 15, 90
- Safety Clamp: `TRD 26164` appears on rows 10, 25
- Side Door: `TRD 34066` appears on rows 25, 54
- Side Door: `WS 6001` appears on rows 24, 53
- Single Joint Elevator: `53487` appears on rows 178, 179
- Single Joint Elevator: `?` appears on rows 152, 153, 154, 155, 159, 160, 166, 167, 168, 169, 170
- Single Joint Elevator: `ITS 102` appears on rows 36, 47
- Single Joint Elevator: `TRD 18496` appears on rows 68, 75
- Single Joint Elevator: `WS 21038` appears on rows 33, 51
- Spider Elevator Inserts: `WS 269-4` appears on rows 43, 50
- Spider Elevator Inserts: `WS 57-5` appears on rows 16, 47
