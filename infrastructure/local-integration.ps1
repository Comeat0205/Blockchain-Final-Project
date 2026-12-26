[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Demo', 'Eval')][string]$Profile,
    [ValidateSet('Start', 'Fabric', 'Backend', 'Check', 'Stop')][string]$Action = 'Start',
    [ValidateSet('Full', 'HippoRAG', 'FabricMock', 'Mock')][string]$Mode = 'Full',
    [string]$Python,
    [string]$ModelConfig,
    [string]$FrontendOrigins,
    [string]$Subnet,
    [ValidateRange(1, 65535)][int]$BackendPort
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$profileName = $Profile.ToLowerInvariant()
$projectName = "tracerag-$profileName"
$defaultBackendPort, $gatewayPort, $defaultSubnet = if ($Profile -eq 'Demo') {
    8000, 8181, '10.252.231.16/28'
} else {
    8002, 8281, '10.252.231.32/28'
}
if (!$PSBoundParameters.ContainsKey('BackendPort')) { $BackendPort = $defaultBackendPort }
$backendUrl = "http://127.0.0.1:$backendPort"
$gatewayUrl = "http://127.0.0.1:$gatewayPort"
$runtime = Join-Path $root "runtime/$profileName"
$entrypoints = @{
    Full = 'apps.backend.hipporag_app:create_full_app'
    HippoRAG = 'apps.backend.hipporag_app:create_hipporag_app'
    FabricMock = 'apps.backend.fabric_app:create_fabric_app'
    Mock = 'apps.backend.mock_app:create_mock_app'
}
$networkDir = Join-Path $root 'services/blockchain_service/network'
$base = Join-Path $networkDir 'compose.yaml'
$overlay = Join-Path $PSScriptRoot 'compose.local-integration.yaml'
if (!$Subnet) { $Subnet = $defaultSubnet }
if (!$PSBoundParameters.ContainsKey('FrontendOrigins')) {
    $FrontendOrigins = if ($Profile -eq 'Demo') { 'http://127.0.0.1:5173,http://localhost:5173' } else { '' }
}
$separator = [IO.Path]::PathSeparator
$settings = @{
    COMPOSE_PROJECT_NAME = $projectName
    COMPOSE_PATH_SEPARATOR = [string]$separator
    COMPOSE_FILE = "$base$separator$overlay"
    TRACERAG_LOCAL_GATEWAY_PORT = [string]$gatewayPort
    TRACERAG_LOCAL_FABRIC_SUBNET = $Subnet
    TRACERAG_GATEWAY_URL = $gatewayUrl
    TRACERAG_GATEWAY_TOKEN = $null
    TRACERAG_RUNTIME_DIR = $runtime
    TRACERAG_FRONTEND_ORIGINS = $FrontendOrigins
    TRACERAG_HIPPO_CONFIG = Join-Path $root 'infrastructure/hipporag.example.json'
}

if ($Action -in 'Start', 'Backend') {
    if (!$Python) { $Python = Join-Path $root 'runtime/.hipporag-venv/Scripts/python.exe' }
    $Python = (Get-Command $Python -CommandType Application).Source
    if ($Mode -in 'Full', 'HippoRAG') {
        if (!$ModelConfig) { $ModelConfig = $env:TRACERAG_HIPPO_CONFIG }
        if (!$ModelConfig) { $ModelConfig = Join-Path $root 'runtime/hipporag.bailian.json' }
        $settings.TRACERAG_HIPPO_CONFIG = (Resolve-Path -LiteralPath $ModelConfig).Path
        if ([string]::IsNullOrWhiteSpace($env:OPENAI_API_KEY)) {
            throw 'Set OPENAI_API_KEY using your Bailian key in this PowerShell session.'
        }
    }
    if ($Mode -eq 'Mock') { $settings.TRACERAG_RUNTIME_DIR = "$runtime-mock" }
}

$needsFabric = $Action -in 'Fabric', 'Stop' -or $Mode -ne 'Mock'
if ($needsFabric) {
    $tokenPath = Join-Path $runtime 'gateway.token'
    if (!(Test-Path -LiteralPath $tokenPath -PathType Leaf)) {
        if ($Action -notin 'Fabric', 'Start') { throw "Start Fabric for $Profile first." }
        New-Item -ItemType Directory -Path $runtime -Force | Out-Null
        New-Item -ItemType File -Path $tokenPath -Value ([guid]::NewGuid().ToString('N')) | Out-Null
    }
    $token = (Get-Content -LiteralPath $tokenPath -Raw).Trim()
    if ($token -cnotmatch '^[0-9a-f]{32}$') { throw "Invalid local gateway token for $Profile." }
    $settings.TRACERAG_GATEWAY_TOKEN = $token
}

function Get-GatewaySnapshot {
    $request = @{
        Method = 'Post'
        Uri = "$gatewayUrl/internal/v1/versions/resolve"
        Headers = @{ Authorization = "Bearer $($settings.TRACERAG_GATEWAY_TOKEN)" }
        ContentType = 'application/json'
        Body = '{"as_of_revision":null}'
        TimeoutSec = 12
    }
    $view = Invoke-RestMethod @request
    if ($view.mode -ne 'fabric' -or $null -eq $view.ledger_revision) {
        throw "Unexpected gateway response for $Profile."
    }
    return $view
}

$previous = @{}
Push-Location $root
try {
    foreach ($name in $settings.Keys) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $settings[$name], 'Process')
    }
    if ($Action -eq 'Stop') {
        docker compose stop
        if ($LASTEXITCODE -ne 0) { throw "Docker stop failed for $Profile." }
        return
    }
    if ($Action -eq 'Fabric' -or ($Action -eq 'Start' -and $needsFabric)) {
        & (Join-Path $networkDir 'start.ps1') -GatewayPort $gatewayPort
        if ($Action -eq 'Fabric') { return }
    }
    if ($Action -eq 'Check') {
        if ($needsFabric) {
            $view = Get-GatewaySnapshot
            Write-Host "$projectName gateway at $gatewayUrl is ready, revision $($view.ledger_revision)."
        }
        $health = Invoke-RestMethod -Uri "$backendUrl/api/v1/health" -TimeoutSec 12
        $docs = Invoke-RestMethod -Uri "$backendUrl/api/v1/documents" -TimeoutSec 12
        $expectedMode = if ($Mode -eq 'Mock') { 'mock' } else { 'fabric' }
        if ($health.status -ne 'ready' -or $health.mode -ne $expectedMode -or $docs.mode -ne $expectedMode) {
            throw "Unexpected backend mode or health status for $Profile."
        }
        Write-Host "$projectName backend at $backendUrl is ready, mode $expectedMode, revision $($docs.ledger_revision)."
        return
    }
    if ($needsFabric -and $Action -eq 'Backend') { $null = Get-GatewaySnapshot }
    Write-Host "$projectName $Mode backend at $backendUrl, runtime $($settings.TRACERAG_RUNTIME_DIR)."
    & $Python -B -m uvicorn $entrypoints[$Mode] --factory --host 127.0.0.1 --port $backendPort
    if ($LASTEXITCODE -ne 0) { throw "Backend exited with status $LASTEXITCODE." }
} finally {
    foreach ($name in $previous.Keys) {
        if ($null -eq $previous[$name]) {
            Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
        } else {
            [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
        }
    }
    Pop-Location
}
