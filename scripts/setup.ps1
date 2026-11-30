$ErrorActionPreference = 'Stop'
$workspace = Split-Path $PSScriptRoot -Parent
$envPath = Join-Path $workspace '.env'
if (-not (Test-Path -LiteralPath $envPath)) {
    Copy-Item -LiteralPath (Join-Path $workspace '.env.example') -Destination $envPath
}
$content = [System.IO.File]::ReadAllText($envPath)
foreach ($key in @('POSTGRES_PASSWORD', 'POSTGRES_APP_PASSWORD', 'INTERNAL_API_TOKEN')) {
    if ($content -match "(?m)^$key=[ \t]*\r?$") {
        $randomBytes = New-Object byte[] 32
        $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        $generator.GetBytes($randomBytes)
        $generator.Dispose()
        $value = [System.BitConverter]::ToString($randomBytes).Replace('-', '').ToLowerInvariant()
        $content = [regex]::Replace($content, "(?m)^$key=[ \t]*\r?$", "$key=$value")
    }
}
[System.IO.File]::WriteAllText($envPath, $content, (New-Object System.Text.UTF8Encoding $false))
Write-Host 'Local credentials generated without displaying them. Edit .env to set OPENAI_API_KEY if desired.'
Write-Host 'Start with: docker compose up -d --build'
