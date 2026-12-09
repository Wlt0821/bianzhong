@echo off
setlocal
cd /d "%~dp0"

rem find git: PATH first, then the usual install location
set "GIT="
for %%G in (git.exe) do if not defined GIT if not "%%~$PATH:G"=="" set "GIT=%%~$PATH:G"
if not defined GIT if exist "D:\Git\cmd\git.exe" set "GIT=D:\Git\cmd\git.exe"
if not defined GIT if exist "%ProgramFiles%\Git\cmd\git.exe" set "GIT=%ProgramFiles%\Git\cmd\git.exe"

if not defined GIT (
  echo [x] git not found. Install Git for Windows first.
  pause
  exit /b 1
)

echo Using %GIT%
echo.
echo Pushing main to origin ...
"%GIT%" push -u origin main
echo.
if errorlevel 1 (
  echo [x] push failed. If it asks for login, complete the browser window.
) else (
  echo [ok] pushed. Open https://github.com/Wlt0821/bianzhong
)
pause