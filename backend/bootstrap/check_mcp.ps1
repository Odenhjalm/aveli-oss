# Validate only declared MCP bindings. Do not start a server or contact a provider.
param(
    [Parameter(Mandatory = $true, ValueFromRemainingArguments = $true)]
    [string[]] $RequiredCapability
)
$ErrorActionPreference = 'Stop'
function Reject-Binding([string] $Message) {
    [Console]::Error.WriteLine($Message)
    exit 1
}
foreach ($capability in $RequiredCapability) {
    if ($capability -cnotmatch '^mcp:[a-z0-9][a-z0-9._-]*$') {
        Reject-Binding 'invalid MCP capability declaration'
    }
}
try {
    $root = Split-Path -Parent $PSScriptRoot
    $config = Get-Content -LiteralPath (Join-Path $root '.vscode/mcp.json') -Raw | ConvertFrom-Json
} catch {
    Reject-Binding 'missing or malformed MCP configuration'
}
foreach ($capability in $RequiredCapability) {
    $name = $capability.Substring(4)
    $binding = $config.servers.PSObject.Properties | Where-Object { $_.Name -ceq $name }
    if ($null -eq $binding -or $null -eq $binding.Value) {
        Reject-Binding "missing required MCP server binding: $name"
    }
    $server = $binding.Value
    if ($server.type -cne 'http' -or [string]::IsNullOrWhiteSpace($server.url) -or
        $server.url -cnotmatch '^https?://') {
        Reject-Binding "invalid MCP server binding: $name"
    }
    $serialized = $server | ConvertTo-Json -Compress -Depth 20
    foreach ($match in [regex]::Matches($serialized, '\$\{([^}]+)\}')) {
        $key = $match.Groups[1].Value
        if ($key -cnotmatch '^[A-Za-z_][A-Za-z_0-9]*$') {
            Reject-Binding 'invalid MCP process binding'
        }
        if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($key, 'Process'))) {
            Reject-Binding "missing required MCP process binding: $key"
        }
    }
}
Write-Output 'MCP_BOOTSTRAP_GATE_OK'
