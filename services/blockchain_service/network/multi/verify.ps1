[CmdletBinding()]
param([switch]$Faults, [switch]$Benchmark)
$ErrorActionPreference = 'Stop'
Push-Location (Resolve-Path "$PSScriptRoot/../../../..")
try {
    . "$PSScriptRoot/env.ps1"
    $cases = @('permissions','insufficient','evidence')
    if ($Faults) { $cases += 'faults' }
    if ($Benchmark) { $cases += 'benchmark' }
    foreach ($case in $cases) {
        python -u -m services.blockchain_service.tests.consortium $case
        if ($LASTEXITCODE -ne 0) { throw "Failed: $case" }
    }
} finally { Pop-Location }
