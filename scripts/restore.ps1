param([Parameter(Mandatory=$true)][string]$Backup)
$ErrorActionPreference = 'Stop'
$workspace = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $workspace
$source = (Resolve-Path -LiteralPath $Backup).Path
if (-not $source.EndsWith('.dump')) { throw 'Expected a pg_dump custom-format .dump file.' }
# Restore into a NEW database for inspection. Never drop or overwrite the live database.
$database = 'restore_' + (Get-Date -Format 'yyyyMMddHHmmss')
docker compose cp $source postgres:/tmp/stock-advisor-restore.dump
if ($LASTEXITCODE -ne 0) { throw 'Backup copy failed.' }
docker compose exec -T postgres createdb -U postgres $database
if ($LASTEXITCODE -ne 0) { throw 'Could not create a separate restore database.' }
docker compose exec -T postgres pg_restore -U postgres --exit-on-error --no-owner --dbname $database /tmp/stock-advisor-restore.dump
if ($LASTEXITCODE -ne 0) { throw 'Restore failed; the live database was not changed.' }
Write-Host "Restored into separate database $database. Inspect with:"
Write-Host "docker compose exec postgres psql -U postgres -d $database"
Write-Host 'The live stock_advisor database was not overwritten. Follow docs/operations.md to switch after verification.'
