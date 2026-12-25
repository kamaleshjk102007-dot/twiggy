$ErrorActionPreference = "Stop"
$backendRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$python = Join-Path $backendRoot ".venv\Scripts\python.exe"
. (Join-Path $backendRoot "scripts\native_process.ps1")

if (-not (Test-Path -LiteralPath $python)) {
    throw "Backend Python environment is missing."
}

$successSource = @'
import sys
print("stdout-marker")
print("harmless-stderr-marker", file=sys.stderr)
'@
$success = Invoke-CapturedNativeProcess `
    -FilePath $python `
    -WorkingDirectory $backendRoot `
    -SourceText $successSource

if ($success.ExitCode -ne 0) {
    throw "A zero-exit process with stderr was treated as failed."
}
if ($success.StandardOutput -notmatch "stdout-marker") {
    throw "Native stdout was not captured separately."
}
if ($success.StandardError -notmatch "harmless-stderr-marker") {
    throw "Native stderr was not captured separately."
}

$failureSource = @'
import sys
print("failure-stdout-marker")
print("failure-stderr-marker", file=sys.stderr)
sys.exit(17)
'@
$failure = Invoke-CapturedNativeProcess `
    -FilePath $python `
    -WorkingDirectory $backendRoot `
    -SourceText $failureSource

if ($failure.ExitCode -ne 17) {
    throw "The native process exit code was not preserved."
}
if ($failure.StandardOutput -notmatch "failure-stdout-marker" -or
    $failure.StandardError -notmatch "failure-stderr-marker") {
    throw "Native diagnostics were not captured for the nonzero exit."
}

Write-Output "NATIVE_PROCESS_CAPTURE_TESTS=PASS"
