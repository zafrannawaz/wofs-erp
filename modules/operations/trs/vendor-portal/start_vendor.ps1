# Vendor Portal launcher (port 8003). The Postgres password is asked every time and is never saved to a file.
#   Start the portal :  powershell -ExecutionPolicy Bypass -File .\start_vendor.ps1
#   Create a vendor  :  powershell -ExecutionPolicy Bypass -File .\start_vendor.ps1 adduser vendor1 "Vendor Company Name"
#   Other commands   :  passwd <user> | disable <user> | enable <user> | users | cleanup
Set-Location $PSScriptRoot

python -c "import psycopg, pypdf" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Missing Python packages. Run once:  pip install `"psycopg[binary]`" pypdf" -ForegroundColor Red
    exit 1
}

$sec = Read-Host "Postgres password (user postgres)" -AsSecureString
$env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))

python -c "import psycopg; psycopg.connect('host=localhost dbname=trs_mpi user=postgres', connect_timeout=3).close(); print('Database OK')"
if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "Database connection FAILED - password wrong? (nothing started)" -ForegroundColor Red
    exit 1
}

python vendor_server.py @args
