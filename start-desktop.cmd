@echo off
setlocal
cd /d "%~dp0"

set "PY="
rem 1) python on PATH  2) py launcher  3) fallback to a common local install
for %%P in (python.exe) do if not defined PY if not "%%~$PATH:P"=="" set "PY=%%~$PATH:P"
if not defined PY (
  where py >nul 2>nul && set "PY=py -3"
)
if not defined PY if exist "D:\python\python.exe" set "PY=D:\python\python.exe"
if not defined PY (
  echo [x] Python not found. Install Python 3.10+ and try again.
  pause
  exit /b 1
)

echo starting desktop app (PyQt5) ...
"%PY%" main.py
if errorlevel 1 pause