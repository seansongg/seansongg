@echo off
rem Studio Desk launcher for Windows: double-click.
rem First run installs what's missing (ffmpeg via winget, a Python virtual env); later runs just start.
setlocal EnableDelayedExpansion
cd /d "%~dp0"
where python >nul 2>nul || (echo Install Python 3 from https://www.python.org/downloads/ ^(tick "Add to PATH"^) and run this again. & pause & exit /b 1)
where ffmpeg >nul 2>nul || (winget install -e --id Gyan.FFmpeg || (echo Install ffmpeg, then run this again. & pause & exit /b 1))
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
pip install -q -r requirements-youtube.txt || echo (Captions for YouTube edits are off: faster-whisper didn't install.)
set "KEYFILE=%USERPROFILE%\.studio-desk-runway-key"
if "%RUNWAYML_API_SECRET%"=="" if exist "%KEYFILE%" set /p RUNWAYML_API_SECRET=<"%KEYFILE%"
if "%RUNWAYML_API_SECRET%"=="" (
  set /p RUNWAYML_API_SECRET=Paste your Runway API key ^(starts with key_^), or press Enter for offline demo mode: 
  if not "!RUNWAYML_API_SECRET!"=="" (>"%KEYFILE%" echo !RUNWAYML_API_SECRET!)
)
start "" powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){try{Invoke-WebRequest -UseBasicParsing http://localhost:8000 -TimeoutSec 1 | Out-Null; break}catch{Start-Sleep 1}}; Start-Process http://localhost:8000"
echo Studio Desk is running at http://localhost:8000 (close this window to stop).
uvicorn app.main:app --port 8000
