@echo off
cd /d "%~dp0"
if exist ".python\python.exe" (
  ".python\python.exe" experiments\run.py --mode all
) else if exist "backend\.venv\Scripts\python.exe" (
  "backend\.venv\Scripts\python.exe" experiments\run.py --mode all
) else (
  python experiments\run.py --mode all
)
pause
