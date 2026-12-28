@echo off
rem Starts the suite on Windows. The first start creates .venv and installs the packages.
setlocal
cd /d "%~dp0"
title FinTech Intelligence Suite
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto packages

echo Setting up for the first time. This needs the internet once and takes a few minutes.
for %%V in (3.12 3.13 3.14) do (
    py -%%V -c "import sys" >nul 2>nul && py -%%V -m venv .venv && goto packages
)
python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul && python -m venv .venv && goto packages
echo.
echo Python 3.12 or newer was not found. Install it from https://www.python.org/downloads/ and start this file again.
goto failed

:packages
fc /b requirements.txt .venv\installed.txt >nul 2>nul && goto run
echo Installing the packages.
rem An interrupted first start can leave .venv without pip.
"%PY%" -m pip --version >nul 2>nul || "%PY%" -m ensurepip >nul
"%PY%" -m pip install --disable-pip-version-check --prefer-binary -r requirements.txt || goto failed
copy /y requirements.txt .venv\installed.txt >nul

:run
rem "(goto)" ends this batch file, and the rest of the line still runs. Otherwise Windows would ask
rem "Terminate batch job (Y/N)?" after Ctrl+C.
(goto) 2>nul & "%~dp0.venv\Scripts\python.exe" "%~dp0run.py" %* || (echo.& pause& cmd /c exit 1)

:failed
echo.
pause
exit /b 1
