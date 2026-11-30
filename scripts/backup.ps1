param([string]$Name = ('stock-advisor-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.dump'))
$ErrorActionPreference = 'Stop'
$workspace = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $workspace
if ([System.IO.Path]::GetFileName($Name) -ne $Name -or -not $Name.EndsWith('.dump')) { throw 'Use a plain .dump filename.' }
$backupDirectory = Join-Path $workspace 'local-backups\database'
New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null
# pg_dump writes binary output inside the container; PowerShell never transcodes it.
docker compose exec -T postgres pg_dump -U postgres -d stock_advisor -Fc -f /tmp/stock-advisor-backup.dump
if ($LASTEXITCODE -ne 0) { throw 'Database backup failed.' }
docker compose cp postgres:/tmp/stock-advisor-backup.dump (Join-Path $backupDirectory $Name)
if ($LASTEXITCODE -ne 0) { throw 'Backup copy failed.' }
Get-FileHash -LiteralPath (Join-Path $backupDirectory $Name) -Algorithm SHA256 | Format-List
Write-Host 'Backup is sensitive and ignored by Git. Also retain local-backups source archives and your .env securely.'
