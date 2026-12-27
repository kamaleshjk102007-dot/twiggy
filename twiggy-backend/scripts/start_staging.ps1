[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$ApiPort = 8001,
    [switch]$ImportDataset,
    # Kept for compatibility with older invocations. Import is now opt-in.
    [switch]$SkipDatasetImport,
    [switch]$AllowStalePostmasterPidRemoval
)

$ErrorActionPreference = "Stop"

$backendRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $backendRoot ".venv\Scripts\python.exe"
$pgCtl = Join-Path $backendRoot ".venv\Lib\site-packages\pgserver\pginstall\bin\pg_ctl.exe"
$pgData = Join-Path $backendRoot ".pgdata"
$stageDatabase = "twiggy_staging"
$stageDatabaseUrl = "postgresql+psycopg://postgres:@127.0.0.1:51555/$stageDatabase"
$pgLog = Join-Path $env:TEMP "twiggy-staging-postgres.log"
$runDatasetImport = $ImportDataset -and -not $SkipDatasetImport
. (Join-Path $PSScriptRoot "native_process.ps1")
. (Join-Path $PSScriptRoot "http_verification.ps1")

if ($ImportDataset -and $SkipDatasetImport) {
    throw "Use either -ImportDataset or -SkipDatasetImport, not both."
}

if (-not (Test-Path -LiteralPath $python)) {
    throw "Backend virtual environment is missing: $python"
}
if (-not (Test-Path -LiteralPath $pgCtl)) {
    throw "Bundled PostgreSQL control utility is missing: $pgCtl"
}
if (-not (Test-Path -LiteralPath (Join-Path $pgData "PG_VERSION"))) {
    throw "The existing local PostgreSQL cluster is not initialized: $pgData"
}

function Test-LoopbackPort {
    param([Parameter(Mandatory = $true)][int]$Port)

    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $connect = $client.ConnectAsync("127.0.0.1", $Port)
        return $connect.Wait(750) -and $client.Connected
    }
    catch {
        return $false
    }
    finally {
        $client.Dispose()
    }
}

function Test-LoopbackPortAvailable {
    param([Parameter(Mandatory = $true)][int]$Port)

    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
    try {
        $listener.Server.ExclusiveAddressUse = $true
        $listener.Start()
        return $true
    }
    catch {
        return $false
    }
    finally {
        $listener.Stop()
    }
}

function Stop-OwnedApiProcess {
    param([Parameter(Mandatory = $false)][System.Diagnostics.Process]$Process)

    if ($null -eq $Process) {
        return
    }
    try {
        if (-not $Process.HasExited) {
            $Process.Kill()
            [void]$Process.WaitForExit(10000)
        }
    }
    catch {
        try {
            if (-not $Process.HasExited) {
                Write-Host "ERROR: Could not stop the staging API process created by this launcher."
            }
        }
        catch {
            # A process that already exited needs no cleanup.
        }
    }
}

function Invoke-StagingPython {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [string[]]$ArgumentList = @(),
        [string]$SourceText
    )

    $invokeArguments = @{
        FilePath = $python
        WorkingDirectory = $backendRoot
        ArgumentList = $ArgumentList
    }
    if ($PSBoundParameters.ContainsKey("SourceText")) {
        $invokeArguments.SourceText = $SourceText
    }
    $result = Invoke-CapturedNativeProcess @invokeArguments
    if (-not [string]::IsNullOrWhiteSpace($result.StandardOutput)) {
        Write-Host $result.StandardOutput.TrimEnd()
    }
    if (-not [string]::IsNullOrWhiteSpace($result.StandardError)) {
        Write-Host "$Label stderr (exit code $($result.ExitCode)):
$($result.StandardError.TrimEnd())"
    }
    if ($result.ExitCode -ne 0) {
        throw "$Label failed with native exit code $($result.ExitCode). See the captured output above."
    }
    return $result
}

$scopedVariables = @{
    DATABASE_URL = $stageDatabaseUrl
    ALEMBIC_DATABASE_URL = $stageDatabaseUrl
    APP_ENV = "staging"
    MCP_AUTH_MODE = "logto"
    LOGTO_ISSUER = "https://c9neye.logto.app/oidc"
    LOGTO_JWKS_URI = "https://c9neye.logto.app/oidc/jwks"
    MCP_OAUTH_RESOURCE = "https://twiggy-backend-n1g5.onrender.com/mcp"
    PUBLIC_BASE_URL = "http://localhost:$ApiPort"
    FRONTEND_URL = "http://localhost:3000"
    MCP_ALLOWED_HOSTS = "localhost:$ApiPort,127.0.0.1:$ApiPort"
    MCP_ALLOWED_ORIGINS = "http://localhost:3000,http://127.0.0.1:3000"
    CORS_ORIGINS = "http://localhost:3000,http://127.0.0.1:3000"
    ORDER_SIMULATOR_ENABLED = "false"
}
$previousVariables = @{}
foreach ($name in $scopedVariables.Keys) {
    $previousVariables[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}
$originalLocation = Get-Location
$startedPostgresHere = $false
$stagingReady = $false
$apiProcess = $null

try {
    foreach ($name in $scopedVariables.Keys) {
        [Environment]::SetEnvironmentVariable($name, $scopedVariables[$name], "Process")
    }
    Set-Location $backendRoot

    $accountLinkCheck = @'
from app.services.logto_linking import require_client_configuration
require_client_configuration()
print("ACCOUNT_LINK_CONFIGURATION=PASS")
'@
    [void](Invoke-StagingPython -Label "Logto account-link configuration check" -SourceText $accountLinkCheck)

    if (-not (Test-LoopbackPortAvailable -Port $ApiPort)) {
        throw "Staging API port $ApiPort cannot be reserved on 127.0.0.1. Identify its owner or reservation before continuing."
    }

    $pgListener = Test-LoopbackPort -Port 51555
    & $pgCtl status -D $pgData *> $null
    $pgCtlStatus = $LASTEXITCODE
    if ($pgListener -and $pgCtlStatus -ne 0) {
        throw "Port 51555 belongs to a process outside this PostgreSQL data directory. Refusing to connect."
    }
    if (-not $pgListener -and $pgCtlStatus -eq 0) {
        throw "The local PostgreSQL cluster reports running without its expected listener. Inspect it before continuing."
    }
    if (-not $pgListener) {
        $pidFile = Join-Path $pgData "postmaster.pid"
        if (Test-Path -LiteralPath $pidFile) {
            $recordedPidText = (Get-Content -LiteralPath $pidFile -TotalCount 1).Trim()
            $recordedPid = 0
            if (-not [int]::TryParse($recordedPidText, [ref]$recordedPid)) {
                throw "The PostgreSQL PID file is invalid. Refusing to remove it."
            }
            if (Get-Process -Id $recordedPid -ErrorAction SilentlyContinue) {
                throw "The PostgreSQL PID file refers to a live process. Refusing to remove it."
            }
            if (-not $AllowStalePostmasterPidRemoval) {
                throw "A stale-looking PostgreSQL PID file was left unchanged. After independently verifying that its PID is absent and port 51555 is closed, rerun with -AllowStalePostmasterPidRemoval."
            }
            Remove-Item -LiteralPath $pidFile -Force
        }

        & $pgCtl start -D $pgData -o "-h 127.0.0.1 -p 51555" -l $pgLog -w -t 90
        if ($LASTEXITCODE -ne 0) {
            throw "PostgreSQL did not start. No database was created or migrated. Check $pgLog."
        }
        $startedPostgresHere = $true
    }

    $deadline = (Get-Date).AddSeconds(90)
    do {
        $pgListener = Test-LoopbackPort -Port 51555
        if ($pgListener) { break }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    if (-not $pgListener) {
        throw "PostgreSQL is not reachable on 127.0.0.1:51555. Staging setup stopped before database changes."
    }

    $createStageDatabase = @'
import psycopg
from psycopg import sql

with psycopg.connect(
    host="127.0.0.1", port=51555, user="postgres", dbname="postgres",
    connect_timeout=3, options="-c default_transaction_read_only=on"
) as check_conn:
    if check_conn.execute("SELECT 1").fetchone() != (1,):
        raise SystemExit("Maintenance database ping failed.")
print("POSTGRES_DATABASE_CONNECTION=PASS")

with psycopg.connect(
    host="127.0.0.1", port=51555, user="postgres", dbname="postgres", autocommit=True,
    connect_timeout=3
) as conn:
    exists = conn.execute(
        "SELECT 1 FROM pg_database WHERE datname = %s", ("twiggy_staging",)
    ).fetchone()
    if exists:
        print("STAGING_DATABASE=EXISTS")
    else:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier("twiggy_staging")))
        print("STAGING_DATABASE=CREATED")
'@
    [void](Invoke-StagingPython -Label "Staging database inspection" -SourceText $createStageDatabase)

    $verifyStageDatabase = @'
import psycopg

with psycopg.connect(
    host="127.0.0.1", port=51555, user="postgres", dbname="twiggy_staging",
    connect_timeout=3, options="-c default_transaction_read_only=on"
) as conn:
    name = conn.execute("SELECT current_database()").fetchone()[0]
    if name != "twiggy_staging":
        raise SystemExit("Connected to an unexpected database.")
print("STAGING_DATABASE_CONNECTION=PASS")
'@
    [void](Invoke-StagingPython -Label "Staging database connection check" -SourceText $verifyStageDatabase)

    $verifyStagingUrls = @'
import os
from sqlalchemy.engine import make_url
from app.core.config import settings

urls = [
    os.environ.get("DATABASE_URL"),
    os.environ.get("ALEMBIC_DATABASE_URL"),
    settings.database_url,
]
for raw in urls:
    parsed = make_url(raw or "")
    if (parsed.host, parsed.port, parsed.database) != ("127.0.0.1", 51555, "twiggy_staging"):
        raise SystemExit("A staging database URL is not the required local staging target.")
if os.environ.get("MCP_AUTH_MODE", "").lower() != "logto" or settings.mcp_auth_mode.lower() != "logto":
    raise SystemExit("The staging process and loaded settings must both use MCP_AUTH_MODE=logto.")
print("DATABASE_URLS=STAGING_ONLY")
print("MCP_AUTH_MODE=LOGTO")
'@
    [void](Invoke-StagingPython -Label "Staging environment check" -SourceText $verifyStagingUrls)

    Write-Host "Applying Alembic migrations to twiggy_staging only..."
    [void](Invoke-StagingPython -Label "Alembic upgrade" -ArgumentList @("-m", "alembic", "upgrade", "head"))
    $currentRevision = Invoke-StagingPython -Label "Alembic current revision" -ArgumentList @("-m", "alembic", "current")
    $revisionMatches = @([regex]::Matches(
        $currentRevision.StandardOutput,
        '(?m)^\s*([0-9a-f]{12})(?:\s+\(head\))?\s*$'
    ) | ForEach-Object { $_.Groups[1].Value })
    if ($revisionMatches.Count -ne 1 -or $revisionMatches[0] -ne "b19c0f82d4a6") {
        throw "twiggy_staging did not reach the expected head b19c0f82d4a6."
    }
    Write-Host "STAGING_ALEMBIC_REVISION=b19c0f82d4a6"

    if ($runDatasetImport) {
        [void](Invoke-StagingPython -Label "Insert-only staging sample import" -ArgumentList @("scripts\import_dataset.py", "--no-migrate", "--staging-only"))
    }

    if (-not (Test-LoopbackPortAvailable -Port $ApiPort)) {
        throw "Staging API port $ApiPort became unavailable before Uvicorn startup."
    }

    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $apiStdout = Join-Path $pgData "staging-api-$stamp.out.log"
    $apiStderr = Join-Path $pgData "staging-api-$stamp.err.log"
    $apiProcess = Start-Process -FilePath $python `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", [string]$ApiPort) `
        -WorkingDirectory $backendRoot `
        -WindowStyle Hidden `
        -PassThru `
        -RedirectStandardOutput $apiStdout `
        -RedirectStandardError $apiStderr

    $healthDeadline = (Get-Date).AddSeconds(45)
    $healthReady = $false
    while ((Get-Date) -lt $healthDeadline -and -not $healthReady) {
        if ($apiProcess.HasExited) {
            throw "Staging FastAPI exited before its health check passed. Logs: $apiStdout ; $apiStderr"
        }
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:$ApiPort/health" -TimeoutSec 2
            $healthReady = $health.status -eq "ok"
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $healthReady) {
        Stop-OwnedApiProcess -Process $apiProcess
        throw "Staging FastAPI did not pass its local health check."
    }
    Write-Host "STAGING_FASTAPI=PASS pid=$($apiProcess.Id)"

    $metadata = Invoke-RestMethod `
        -Uri "http://127.0.0.1:$ApiPort/.well-known/oauth-protected-resource/mcp" `
        -TimeoutSec 5
    $expectedScopes = @(
        "restaurants:read", "cart:read", "cart:write", "orders:preview",
        "orders:approve", "orders:place", "orders:track", "orders:cancel"
    )
    $actualScopes = @($metadata.scopes_supported | ForEach-Object { [string]$_ })
    $scopeDifference = Compare-Object -ReferenceObject $expectedScopes -DifferenceObject $actualScopes
    $metadataOk = (
        $metadata.resource -eq "https://twiggy-backend-n1g5.onrender.com/mcp" -and
        @($metadata.authorization_servers) -contains "https://c9neye.logto.app/oidc" -and
        $scopeDifference.Count -eq 0
    )
    if (-not $metadataOk) {
        Stop-OwnedApiProcess -Process $apiProcess
        throw "Protected-resource metadata did not match the expected staging resource, issuer, and scopes."
    }
    Write-Host "PROTECTED_RESOURCE_METADATA=PASS"

    $mcpChallenge = Invoke-McpAuthenticationChallengeCheck `
        -Uri "http://127.0.0.1:$ApiPort/mcp" `
        -ExpectedResourceMetadataUrl "https://twiggy-backend-n1g5.onrender.com/.well-known/oauth-protected-resource/mcp" `
        -TimeoutSeconds 5
    if (-not $mcpChallenge.IsValid) {
        Stop-OwnedApiProcess -Process $apiProcess
        throw "The non-mutating MCP tools/list request did not return the expected unauthenticated OAuth challenge."
    }
    Write-Host "MCP_NONMUTATING_TOOLS_LIST_CHALLENGE=PASS"
    Write-Host "STAGING_API_PID=$($apiProcess.Id)"
    Write-Host "STAGING_API_BIND=127.0.0.1:$ApiPort"
    Write-Host "STAGING_API_LOGS=$apiStdout ; $apiStderr"
    Write-Host "Local only: this does not expose MCP to ChatGPT. An approved HTTPS staging endpoint is still required."
    $stagingReady = $true
}
finally {
    if (-not $stagingReady -and $null -ne $apiProcess -and -not $apiProcess.HasExited) {
        Stop-OwnedApiProcess -Process $apiProcess
        Write-Host "Unverified staging FastAPI process was stopped."
    }
    if ($startedPostgresHere -and -not $stagingReady) {
        & $pgCtl stop -D $pgData -m fast -w *> $null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "PostgreSQL started by this script was safely stopped because staging verification did not complete."
        }
        else {
            Write-Host "ERROR: PostgreSQL safe shutdown did not complete; inspect the PostgreSQL log before retrying."
        }
    }
    foreach ($name in $scopedVariables.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousVariables[$name], "Process")
    }
    Set-Location $originalLocation
}
