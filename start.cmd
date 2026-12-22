@echo off
setlocal
cd /d "%~dp0"
echo Starting Function Point AI at http://127.0.0.1:5173/
echo Keep this window open. Press Ctrl+C to stop.
set "PY=%~dp0..\..\..\..\code\knowledge_base\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -B launch.py
if errorlevel 1 (
    echo Startup failed. See the error above.
    pause
    exit /b 1
)
