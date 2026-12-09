@echo off
setlocal
cd /d "%~dp0"

rem find a Python 3.10+
set "PY="
rem 1) python on PATH  2) py launcher  3) fallback to a common local install
for %%P in (python.exe) do if not defined PY if not "%%~$PATH:P"=="" set "PY=%%~$PATH:P"
if not defined PY (
  where py >nul 2>nul && set "PY=py -3"
)
if not defined PY if exist "D:\python\python.exe" set "PY=D:\python\python.exe"
if not defined PY (
  echo [x] Python not found. Install Python 3.10+ and try again.
  echo     Or edit the path in this file.
  pause
  exit /b 1
)

echo ============================================
echo   bianzhong-agent - web UI
echo   starting on http://127.0.0.1:7790/
echo   (close this window to stop the server)
echo ============================================
echo.
"%PY%" -m webapp.server --port 7790 --open
echo.
echo server stopped.
pause