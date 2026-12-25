@echo off
setlocal EnableExtensions

set "ROOT=%~dp0"
set "BACKEND=%ROOT%twiggy-backend"
set "PY=%BACKEND%\.venv\Scripts\python.exe"
set "PG_CTL=%BACKEND%\.venv\Lib\site-packages\pgserver\pginstall\bin\pg_ctl.exe"
set "API_PROXY_TARGET=http://127.0.0.1:8000"
set "NEXT_PUBLIC_USE_MOCK=false"

cd /d "%ROOT%"
echo Starting Twiggy...

if not exist "%PY%" goto :missing_python
if not exist "%PG_CTL%" goto :missing_pg_ctl
if not exist "%BACKEND%\.pgdata\PG_VERSION" goto :missing_database

call :port_open 51555
if not errorlevel 1 goto :database_ready
if not exist "%BACKEND%\.pgdata\postmaster.pid" goto :start_database

call :pg_status
set "PG_STATUS=%ERRORLEVEL%"
if "%PG_STATUS%"=="0" goto :wait_existing_database
if "%PG_STATUS%"=="3" goto :remove_stale_pid
goto :pg_status_failed

:wait_existing_database
echo PostgreSQL is starting. Waiting for port 51555...
call :wait_port 51555 90
if errorlevel 1 goto :database_failed
goto :database_ready

:remove_stale_pid
echo Removing stale PostgreSQL PID file...
del /q "%BACKEND%\.pgdata\postmaster.pid"
if exist "%BACKEND%\.pgdata\postmaster.pid" goto :stale_pid_remove_failed

:start_database
echo Starting PostgreSQL...
"%PG_CTL%" start -D "%BACKEND%\.pgdata" -o "-h 127.0.0.1 -p 51555" -l "%BACKEND%\.pgdata\log" -w -t 90
if errorlevel 1 goto :database_failed

:database_ready

call :port_open 8000
if errorlevel 1 (
  pushd "%BACKEND%" >nul
  "%PY%" -m alembic upgrade head
  if errorlevel 1 (
    popd >nul
    goto :migration_failed
  )
  popd >nul
  echo Starting the API...
  start "Twiggy API" /D "%BACKEND%" "%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
  call :wait_http http://127.0.0.1:8000/health 60
  if errorlevel 1 goto :api_failed
)

call :wait_http http://127.0.0.1:8000/health 10
if errorlevel 1 goto :api_failed

call :port_open 3000
if errorlevel 1 (
  echo Starting the website...
  start "Twiggy Web" /D "%ROOT%" "%ComSpec%" /k "npm run dev -- --hostname 127.0.0.1 --port 3000"
)

call :wait_http http://127.0.0.1:3000/ 90
if errorlevel 1 goto :web_failed

echo.
echo Twiggy is ready: http://127.0.0.1:3000
start "" "http://127.0.0.1:3000"
exit /b 0

:port_open
powershell -NoProfile -Command "$client = [System.Net.Sockets.TcpClient]::new(); try { $client.Connect('127.0.0.1', %~1); exit 0 } catch { exit 1 } finally { $client.Dispose() }" >nul 2>&1
exit /b %ERRORLEVEL%

:wait_port
powershell -NoProfile -Command "$port = %~1; $deadline = (Get-Date).AddSeconds(%~2); while ((Get-Date) -lt $deadline) { $client = [System.Net.Sockets.TcpClient]::new(); try { $client.Connect('127.0.0.1', $port); exit 0 } catch { Start-Sleep -Milliseconds 500 } finally { $client.Dispose() } }; exit 1" >nul 2>&1
exit /b %ERRORLEVEL%

:wait_http
powershell -NoProfile -Command "$url = '%~1'; $deadline = (Get-Date).AddSeconds(%~2); while ((Get-Date) -lt $deadline) { try { $response = Invoke-WebRequest -Uri $url -TimeoutSec 3 -UseBasicParsing; if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 400) { exit 0 } } catch { Start-Sleep -Milliseconds 500 } }; exit 1" >nul 2>&1
exit /b %ERRORLEVEL%

:pg_status
"%PG_CTL%" status -D "%BACKEND%\.pgdata" >nul 2>&1
exit /b %ERRORLEVEL%

:missing_python
echo ERROR: Backend Python environment not found at:
echo %PY%
goto :failed

:missing_pg_ctl
echo ERROR: PostgreSQL control utility not found at:
echo %PG_CTL%
goto :failed

:missing_database
echo ERROR: Local PostgreSQL data directory is missing or uninitialized:
echo %BACKEND%\.pgdata
goto :failed

:pg_status_failed
echo ERROR: Could not verify PostgreSQL for this data directory.
echo No database files were changed.
goto :failed

:stale_pid_remove_failed
echo ERROR: Could not remove the stale PostgreSQL PID file:
echo %BACKEND%\.pgdata\postmaster.pid
goto :failed

:database_failed
echo ERROR: PostgreSQL did not become ready on port 51555.
goto :failed

:migration_failed
echo ERROR: Database migrations failed. Check the output above for details.
goto :failed

:api_failed
echo ERROR: The API health check failed at http://127.0.0.1:8000/health
echo Check the API console and confirm that port 8000 belongs to Twiggy.
goto :failed

:web_failed
echo ERROR: The website did not become ready on port 3000.
goto :failed

:failed
pause
exit /b 1
