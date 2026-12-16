@echo off
REM Double-click to run one scan on Windows. Opens the report when done.
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python -m scanner %*
start "" "output\report.html"
pause
