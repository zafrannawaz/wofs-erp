# Starts the QAF-11 forms (Operation Report, Computer Torque Monitoring Report, Service Ticket, Equipment Maintenance Record, Equipment Usage details) on http://localhost:8004
Set-Location $PSScriptRoot
# The Usage form reads the saved Delivery Tickets (read-only) - the Postgres password is asked here and is not stored in any file
if (-not $env:PGPASSWORD) { $env:PGPASSWORD = Read-Host "Postgres password" }
Start-Process "http://localhost:8004"
python qaf11_server.py
