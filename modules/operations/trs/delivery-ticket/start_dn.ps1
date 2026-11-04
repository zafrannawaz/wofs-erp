# Starts the Delivery Ticket server with the Postgres password (asked every time, never saved to a file).
# Run:  powershell -ExecutionPolicy Bypass -File .\start_dn.ps1
Set-Location $PSScriptRoot

$sec = Read-Host "Postgres password (user postgres)" -AsSecureString
$env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))

python -c "import psycopg; psycopg.connect('host=localhost dbname=trs_mpi user=postgres', connect_timeout=3).close(); print('Database OK')"
if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "Database connection FAILED - password wrong? (server not started)" -ForegroundColor Red
    exit 1
}

python server.py
