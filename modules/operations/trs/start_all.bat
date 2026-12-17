@echo off
rem Starts all TRS servers, each in its own window. Double-click this file.
set BASE=%~dp0
start "DN form - port 8000" cmd /k "cd /d %BASE%delivery-ticket && python server.py"
start "TRS API - port 8001" cmd /k "cd /d %BASE%backend && python app.py"
start "TPT form - port 8002" cmd /k "cd /d %BASE%tpt-job-order && python server.py"
timeout /t 3 >nul
start http://localhost:8000
start http://localhost:8002
