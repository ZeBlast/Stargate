@echo off
rem Stargate: the same app on every computer. The first time, it asks whether this PC is the hub.
rem   start-windows.bat            starts Stargate in the background and opens it in your browser
rem   start-windows.bat --console  runs the hub in this console window instead
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py) || (set PY=python)
where pyw >nul 2>nul && (set PYW=pyw) || (set PYW=pythonw)
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" 2>nul || (
  echo Stargate needs Python 3.11 or newer. Get it from python.org, then run this again.
  pause
  exit /b 1
)
if not exist ".secrets\deps-v6-ok" (
  echo Installing helper packages, one time. Each download is checked against requirements.txt...
  %PY% -m pip install --user -q --require-hashes -r requirements.txt && (if not exist .secrets mkdir .secrets) && echo ok> .secrets\deps-v6-ok
  if not exist ".secrets\deps-v6-ok" (
    echo Installing the helper packages failed. See the messages above.
    pause
    exit /b 1
  )
)
if /i "%~1"=="--console" (
  %PY% stargate.py %2 %3 %4 %5 %6 %7 %8 %9
  pause
  exit /b
)
%PY% stargate_app.py --check >nul 2>"%TEMP%\stargate-check.txt" || (
  echo Stargate can't start on this PC:
  type "%TEMP%\stargate-check.txt"
  echo.
  echo Copy the messages above and send them to whoever helps you with Stargate.
  pause
  exit /b 1
)
echo Starting Stargate. It opens in your browser in a few seconds, and this black window closes by itself.
start "" %PYW% stargate_app.py %*
