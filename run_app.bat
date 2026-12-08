@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3.12 -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
rem background question writer (logs to logs\writer.log); Ctrl+C or closing this window stops both
start "" /b .venv\Scripts\python -m qgapp.worker > nul 2>&1
.venv\Scripts\streamlit run app.py
