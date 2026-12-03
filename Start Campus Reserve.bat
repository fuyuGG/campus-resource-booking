@echo off
setlocal
cd /d "%~dp0" || goto failed
if not exist ".venv\Scripts\python.exe" (
    echo Creating the project environment with Python 3.13...
    py -3.13 -m venv ".venv" || goto failed
)
".venv\Scripts\python.exe" -m pip --disable-pip-version-check install -q -r "requirements.txt" || goto failed
echo Opening Campus Reserve at http://127.0.0.1:5050/
".venv\Scripts\python.exe" "run.py" --open-browser
if errorlevel 1 goto failed
exit /b 0

:failed
echo Campus Reserve could not start. Review the message above.
pause
exit /b 1
