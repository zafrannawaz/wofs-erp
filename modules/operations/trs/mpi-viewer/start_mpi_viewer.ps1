# Starts the MPI viewer. Asks for the postgres password (not stored anywhere).
$pw = Read-Host "PostgreSQL password (user postgres)" -AsSecureString
$env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($pw))
Set-Location $PSScriptRoot
Start-Process "http://localhost:8003"
python mpi_viewer.py
