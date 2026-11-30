param(
    [ValidateSet('2y','5y','10y')][string]$Period='5y',
    [ValidatePattern('^[A-Za-z0-9_-]{1,80}$')][string]$ReportName=(Get-Date -Format 'yyyy-MM-dd-HHmmss'),
    [switch]$CacheOnly
)
$ErrorActionPreference='Stop'
$workspace=Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $workspace
$reportPath=Join-Path (Join-Path $workspace 'local-data/backtests') $ReportName
New-Item -ItemType Directory -Path $reportPath -Force | Out-Null
docker compose build api
if($LASTEXITCODE -ne 0){throw 'Backtest image build failed'}
$runArgs=@('compose','run','--rm','--no-deps','-e','OPENAI_API_KEY=','--volume',($reportPath+':/reports'),'api','python','-m','app.backtest_cli','--period',$Period,'--output','/reports')
if($CacheOnly){$runArgs+='--cache-only'}
& docker @runArgs
if($LASTEXITCODE -ne 0){throw 'Backtest failed; inspect the source/data errors above'}
Write-Host ('Report: '+(Join-Path $reportPath 'report.html'))
Write-Host ('Local app: http://localhost:3000/api/backtests/'+$ReportName+'/report')
