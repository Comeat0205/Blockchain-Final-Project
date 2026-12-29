$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
function Invoke-ConsortiumDocker {
    docker @args
    if ($LASTEXITCODE -ne 0) { throw "Failed: docker $args" }
}
try {
    . ./env.ps1
    Invoke-ConsortiumDocker volume create tracerag-mod
    Invoke-ConsortiumDocker volume create tracerag-build
    Invoke-ConsortiumDocker compose run --rm build
    Invoke-ConsortiumDocker compose run --rm tools bash /config/network.sh init
    Invoke-ConsortiumDocker compose up -d orderer1.example.com orderer2.example.com orderer3.example.com peer0.org1.example.com peer0.org2.example.com peer0.org3.example.com
    Invoke-ConsortiumDocker compose run --rm tools
    Invoke-ConsortiumDocker compose up -d --force-recreate cc1 cc2 cc3 gateway1 gateway2 gateway3
    Invoke-ConsortiumDocker compose run --rm tools bash /config/network.sh bootstrap
    foreach ($n in 1..3) {
        $token = [Environment]::GetEnvironmentVariable("TRACE_ORG${n}_TOKEN")
        $view = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:1808$n/internal/v1/versions/resolve" -Headers @{Authorization="Bearer $token"} -ContentType application/json -Body '{"as_of_revision":null}'
        if ($view.mode -ne 'fabric') { throw 'Expected Fabric' }
        Write-Host "Org$n ready at revision $($view.ledger_revision)"
    }
} finally { Pop-Location }
