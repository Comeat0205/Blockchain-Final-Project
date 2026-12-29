$env:COMPOSE_PROJECT_NAME = 'tracerag-d-multi'
# A separate random credential per local gateway. Reuse the current shell for tests.
foreach ($i in 1..3) {
    $key = "TRACE_ORG${i}_TOKEN"
    if (![Environment]::GetEnvironmentVariable($key)) {
        [Environment]::SetEnvironmentVariable($key, [guid]::NewGuid().ToString('N'))
    }
}
if (@($env:TRACE_ORG1_TOKEN,$env:TRACE_ORG2_TOKEN,$env:TRACE_ORG3_TOKEN | Sort-Object -Unique).Count -ne 3) {
    throw 'Use distinct organization tokens'
}
