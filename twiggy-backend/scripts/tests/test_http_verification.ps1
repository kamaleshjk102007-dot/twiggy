$ErrorActionPreference = "Stop"
$backendRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$python = Join-Path $backendRoot ".venv\Scripts\python.exe"
. (Join-Path $backendRoot "scripts\http_verification.ps1")

$expectedMetadata = "https://twiggy-backend-n1g5.onrender.com/.well-known/oauth-protected-resource/mcp"
$client = New-StagingHttpClient -TimeoutSeconds 3
try {
    if ($client.GetType().FullName -ne "System.Net.Http.HttpClient") {
        throw "Explicit System.Net.Http assembly loading did not provide HttpClient."
    }
    if ($client.Timeout -ne [TimeSpan]::FromSeconds(3)) {
        throw "The configured HTTP timeout was not applied."
    }
}
finally {
    $client.Dispose()
}

$valid = Test-McpAuthenticationChallengeResponse `
    -StatusCode 401 `
    -WwwAuthenticateValues @("Bearer resource_metadata=`"$expectedMetadata`"") `
    -ExpectedResourceMetadataUrl $expectedMetadata
if (-not $valid.IsValid) {
    throw "A valid 401 OAuth resource challenge was rejected."
}

$wrongStatus = Test-McpAuthenticationChallengeResponse `
    -StatusCode 200 `
    -WwwAuthenticateValues @("Bearer resource_metadata=`"$expectedMetadata`"") `
    -ExpectedResourceMetadataUrl $expectedMetadata
if ($wrongStatus.IsValid) {
    throw "A non-401 response passed the OAuth challenge check."
}

$missingChallenge = Test-McpAuthenticationChallengeResponse `
    -StatusCode 401 `
    -ExpectedResourceMetadataUrl $expectedMetadata
if ($missingChallenge.IsValid) {
    throw "A 401 response without WWW-Authenticate passed the check."
}

$wrongResource = Test-McpAuthenticationChallengeResponse `
    -StatusCode 401 `
    -WwwAuthenticateValues @("Bearer resource_metadata=`"https://other.example/resource`"") `
    -ExpectedResourceMetadataUrl $expectedMetadata
if ($wrongResource.IsValid) {
    throw "A challenge advertising a different resource passed the check."
}

$suffix = [Guid]::NewGuid().ToString("N")
$portFileName = ".http-test-$suffix.port"
$stdoutPath = Join-Path $backendRoot ".http-test-$suffix.stdout.log"
$stderrPath = Join-Path $backendRoot ".http-test-$suffix.stderr.log"
$serverProcess = $null
try {
    $serverProcess = Start-Process -FilePath $python `
        -ArgumentList @("scripts\tests\mock_mcp_challenge_server.py", $portFileName) `
        -WorkingDirectory $backendRoot `
        -WindowStyle Hidden `
        -PassThru `
        -RedirectStandardOutput $stdoutPath `
        -RedirectStandardError $stderrPath

    $portFile = Join-Path $backendRoot $portFileName
    $deadline = (Get-Date).AddSeconds(5)
    while (-not (Test-Path -LiteralPath $portFile) -and (Get-Date) -lt $deadline) {
        if ($serverProcess.HasExited) {
            throw "Loopback HTTP test server exited before publishing its port."
        }
        Start-Sleep -Milliseconds 50
    }
    if (-not (Test-Path -LiteralPath $portFile)) {
        throw "Loopback HTTP test server did not become ready."
    }

    $port = [int](Get-Content -LiteralPath $portFile -Raw)
    $httpResult = Invoke-McpAuthenticationChallengeCheck `
        -Uri "http://127.0.0.1:$port/mcp" `
        -ExpectedResourceMetadataUrl $expectedMetadata `
        -TimeoutSeconds 3
    if (-not $httpResult.IsValid -or $httpResult.StatusCode -ne 401) {
        throw "The live loopback MCP challenge request failed verification."
    }
    if (-not $serverProcess.WaitForExit(5000)) {
        throw "Loopback HTTP test server did not finish after one request."
    }
}
finally {
    if ($null -ne $serverProcess -and -not $serverProcess.HasExited) {
        $serverProcess.Kill()
        [void]$serverProcess.WaitForExit(5000)
    }
    foreach ($path in @(
        (Join-Path $backendRoot $portFileName),
        $stdoutPath,
        $stderrPath
    )) {
        if (Test-Path -LiteralPath $path) {
            Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        }
    }
}

Write-Output "HTTP_VERIFICATION_TESTS=PASS"
