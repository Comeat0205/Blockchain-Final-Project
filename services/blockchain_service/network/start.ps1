[CmdletBinding()]
param([ValidateRange(1, 65535)][int]$GatewayPort = 8081)

$ErrorActionPreference = 'Stop'
if (!$env:TRACERAG_GATEWAY_TOKEN) { $env:TRACERAG_GATEWAY_TOKEN=[guid]::NewGuid().ToString('N') }
Push-Location $PSScriptRoot
function Invoke-TraceDocker {
    docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker failed: $args" }
}
try {
    Invoke-TraceDocker volume create tracerag-mod
    Invoke-TraceDocker volume create tracerag-build
    Invoke-TraceDocker compose run --rm build
    Invoke-TraceDocker compose run --rm tools bash /config/network.sh init
    Invoke-TraceDocker compose up -d orderer.example.com peer0.org1.example.com
    Invoke-TraceDocker compose run --rm tools
    Invoke-TraceDocker compose up -d --force-recreate chaincode gateway
    $headers = @{ Authorization = "Bearer $env:TRACERAG_GATEWAY_TOKEN" }
    for ($i = 0; $i -lt 20; $i++) {
        try {
            $view = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$GatewayPort/internal/v1/versions/resolve" -Headers $headers -ContentType 'application/json' -Body '{"as_of_revision":null}' -TimeoutSec 12
            if ($view.mode -eq 'fabric') {
                Write-Host "Fabric ready on localhost:${GatewayPort}, revision $($view.ledger_revision)"
                return
            }
        } catch {
            if ($i -eq 19) { throw }
        }
        Start-Sleep -Seconds 1
    }
    throw 'Fabric readiness check failed'
} finally { Pop-Location }
