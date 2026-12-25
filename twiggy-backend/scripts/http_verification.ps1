function New-StagingHttpClient {
    [CmdletBinding()]
    param(
        [ValidateRange(1, 120)]
        [int]$TimeoutSeconds = 5
    )

    $httpAssembly = @([System.AppDomain]::CurrentDomain.GetAssemblies() | Where-Object {
        $_.GetName().Name -eq "System.Net.Http"
    } | Select-Object -First 1)[0]
    if ($null -eq $httpAssembly) {
        Add-Type -AssemblyName System.Net.Http -ErrorAction Stop
        $httpAssembly = @([System.AppDomain]::CurrentDomain.GetAssemblies() | Where-Object {
            $_.GetName().Name -eq "System.Net.Http"
        } | Select-Object -First 1)[0]
    }
    if ($null -eq $httpAssembly -or $null -eq $httpAssembly.GetType("System.Net.Http.HttpClient", $false)) {
        throw "System.Net.Http.HttpClient could not be loaded."
    }

    $client = [System.Net.Http.HttpClient]::new()
    $client.Timeout = [TimeSpan]::FromSeconds($TimeoutSeconds)
    return $client
}

function Test-McpAuthenticationChallengeResponse {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)][int]$StatusCode,
        [string[]]$WwwAuthenticateValues = @(),
        [Parameter(Mandatory = $true)][string]$ExpectedResourceMetadataUrl
    )

    $challenge = ($WwwAuthenticateValues | ForEach-Object { [string]$_ }) -join ","
    $resourcePattern = 'resource_metadata="?' + [regex]::Escape($ExpectedResourceMetadataUrl) + '"?(?=$|[,;\s])'
    return [pscustomobject]@{
        StatusCode = $StatusCode
        Challenge = $challenge
        IsValid = ($StatusCode -eq 401 -and $challenge -match $resourcePattern)
    }
}

function Invoke-McpAuthenticationChallengeCheck {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)][uri]$Uri,
        [Parameter(Mandatory = $true)][string]$ExpectedResourceMetadataUrl,
        [ValidateRange(1, 120)]
        [int]$TimeoutSeconds = 5
    )

    $client = $null
    $request = $null
    $response = $null
    try {
        $client = New-StagingHttpClient -TimeoutSeconds $TimeoutSeconds
        $request = [System.Net.Http.HttpRequestMessage]::new(
            [System.Net.Http.HttpMethod]::Post,
            $Uri
        )
        $request.Content = [System.Net.Http.StringContent]::new(
            '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}',
            [System.Text.Encoding]::UTF8,
            "application/json"
        )
        $request.Headers.Accept.ParseAdd("application/json, text/event-stream")
        $response = $client.SendAsync($request).GetAwaiter().GetResult()
        $challengeValues = @($response.Headers.WwwAuthenticate | ForEach-Object { $_.ToString() })
        return Test-McpAuthenticationChallengeResponse `
            -StatusCode ([int]$response.StatusCode) `
            -WwwAuthenticateValues $challengeValues `
            -ExpectedResourceMetadataUrl $ExpectedResourceMetadataUrl
    }
    finally {
        if ($null -ne $response) { $response.Dispose() }
        if ($null -ne $request) { $request.Dispose() }
        if ($null -ne $client) { $client.Dispose() }
    }
}
