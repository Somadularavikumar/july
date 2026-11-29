@echo off
REM Double-click to start the July HUD on Windows. Change "web" to "telegram", "cli" or "voice".
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\pip install -r requirements.txt
)
.venv\Scripts\python -m july web
pause
