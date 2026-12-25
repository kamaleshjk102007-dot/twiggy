function Invoke-CapturedNativeProcess {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [string[]]$ArgumentList = @(),
        [string]$SourceText
    )

    $suffix = [Guid]::NewGuid().ToString("N")
    $stdoutPath = Join-Path $WorkingDirectory ".native-$suffix.stdout.log"
    $stderrPath = Join-Path $WorkingDirectory ".native-$suffix.stderr.log"
    $sourcePath = $null
    $arguments = @($ArgumentList)

    try {
        if ($PSBoundParameters.ContainsKey("SourceText")) {
            $sourceName = ".native-$suffix.py"
            $sourcePath = Join-Path $WorkingDirectory $sourceName
            [System.IO.File]::WriteAllText(
                $sourcePath,
                $SourceText,
                [System.Text.UTF8Encoding]::new($false)
            )
            $arguments = @($sourceName) + $arguments
        }

        $process = Start-Process -FilePath $FilePath `
            -ArgumentList $arguments `
            -WorkingDirectory $WorkingDirectory `
            -NoNewWindow `
            -PassThru `
            -Wait `
            -RedirectStandardOutput $stdoutPath `
            -RedirectStandardError $stderrPath

        $standardOutput = if (Test-Path -LiteralPath $stdoutPath) {
            [System.IO.File]::ReadAllText($stdoutPath)
        }
        else {
            ""
        }
        $standardError = if (Test-Path -LiteralPath $stderrPath) {
            [System.IO.File]::ReadAllText($stderrPath)
        }
        else {
            ""
        }

        return [pscustomobject]@{
            ExitCode = [int]$process.ExitCode
            StandardOutput = $standardOutput
            StandardError = $standardError
        }
    }
    finally {
        foreach ($path in @($sourcePath, $stdoutPath, $stderrPath)) {
            if ($path -and (Test-Path -LiteralPath $path)) {
                Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
            }
        }
    }
}
