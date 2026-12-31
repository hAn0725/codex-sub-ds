@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" python -m venv .venv
if not exist ".venv\Scripts\python.exe" goto failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
".venv\Scripts\python.exe" -c "from credentials import key,dialog; key('opendesign') or dialog()" || goto failed
".venv\Scripts\python.exe" manage.py install || goto failed
echo Installed. Restart Codex Desktop.
pause
exit /b 0
:failed
echo Installation did not finish. Check the error above and run install.cmd again.
pause
exit /b 1
