$ErrorActionPreference = 'Stop'
$workspace = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $workspace
docker compose -f compose.test.yaml build migrate web e2e
if ($LASTEXITCODE -ne 0) { throw 'Test image build failed.' }
docker compose -f compose.test.yaml run --rm backend-tests
if ($LASTEXITCODE -ne 0) { throw 'Backend tests failed.' }
# Recreate the isolated tmpfs database for the independent browser scenario.
docker compose -f compose.test.yaml down
docker compose -f compose.test.yaml run --rm e2e
$testExit = $LASTEXITCODE
docker compose -f compose.test.yaml down
if ($testExit -ne 0) { throw 'Frontend tests failed. Review local-data/test-results.' }
Write-Host 'Backend, frontend and browser workflow tests passed.'
