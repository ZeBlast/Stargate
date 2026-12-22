@echo off
rem Runs Stargate's automated tests on this Windows PC and saves the results
rem to test-results.txt next to this file. Takes a few minutes. Nothing is
rem sent anywhere; the tests start throwaway hubs on this PC only.
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py) || (set PY=python)
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" 2>nul || (
  echo The tests need Python 3.11 or newer. Get it from python.org, then run this again.
  pause
  exit /b 1
)
if not exist ".secrets\deps-v6-ok" (
  echo Installing helper packages, one time. Each download is checked against requirements.txt...
  %PY% -m pip install --user -q --require-hashes -r requirements.txt || (
    echo Installing the helper packages failed. See the messages above.
    pause
    exit /b 1
  )
)
echo Running the tests. Windows may ask whether Python may use the network: allow Private networks.
%PY% -m unittest discover -s tests -v > test-results.txt 2>&1
set RESULT=%ERRORLEVEL%
%PY% -c "import platform,sys; print('Windows', platform.version(), 'Python', sys.version.split()[0])" >> test-results.txt
echo.
powershell -NoProfile -Command "Get-Content test-results.txt -Tail 8"
echo.
if "%RESULT%"=="0" (echo All tests passed. Results: test-results.txt) else (echo Some tests failed. Send test-results.txt to whoever is helping you.)
pause
