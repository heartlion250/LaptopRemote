@echo off
title Laptop Remote
cd /d "%~dp0"
set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python --version >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo Python is not installed. Opening the download page...
  echo During setup, tick "Add python.exe to PATH", then run this file again.
  start https://www.python.org/downloads/
  pause
  exit /b 1
)
if not exist ".venv\ready" (
  echo First run: installing, please wait a minute...
  %PY% -m venv .venv || goto failed
  ".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || goto failed
  echo ok> ".venv\ready"
)
".venv\Scripts\python.exe" server.py %1
pause
exit /b
:failed
echo Setup failed. Check the internet connection and run this file again.
pause
exit /b 1
