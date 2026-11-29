# Starts Krov Document Control on this computer (Docker Desktop required).
# First start: creates .env with random passwords, builds the app (5-15 minutes, needs
# internet for the build only) and opens http://localhost:3100 in your browser.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Fail($message) {
    Write-Host ""
    Write-Host "  $message" -ForegroundColor Red
    Write-Host ""
    if ($Host.Name -eq "ConsoleHost") { Read-Host "Press Enter to close" | Out-Null }
    exit 1
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail "Docker is not installed. Install Docker Desktop from https://www.docker.com/products/docker-desktop/, start it, then run this again."
}
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Fail "Docker Desktop is not running. Start Docker Desktop, wait until it says 'Engine running', then run this again."
}

function New-Secret([int]$bytes = 32) {
    $buffer = New-Object byte[] $bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($buffer)
    return ([System.BitConverter]::ToString($buffer) -replace "-", "").ToLower()
}

$envFile = Join-Path $PSScriptRoot ".env"
if (-not (Test-Path -LiteralPath $envFile)) {
    $lines = @(
        "# Created by start.ps1 on $(Get-Date -Format s). Keep this file: it unlocks your data.",
        "KDC_DB_OWNER_PASSWORD=$(New-Secret)",
        "KDC_APP_DB_PASSWORD=$(New-Secret)",
        "KDC_JWT_SECRET=$(New-Secret 48)",
        "KDC_PORT=3100"
    )
    if (Test-Path -LiteralPath (Join-Path $PSScriptRoot "app\Dockerfile")) { $lines += "KDC_SOURCE=./app" }
    [System.IO.File]::WriteAllLines($envFile, $lines)
    Write-Host "Created .env with new random passwords."
}
$port = ((Get-Content -LiteralPath $envFile | Where-Object { $_ -match "^KDC_PORT=" }) -replace "^KDC_PORT=", "")
if (-not $port) { $port = "3100" }

Write-Host "Building and starting Krov Document Control (the first time takes several minutes)..."
docker compose --env-file .env up -d --build
if ($LASTEXITCODE -ne 0) { Fail "Docker could not start the app. See the messages above." }

$url = "http://localhost:$port"
Write-Host "Waiting for $url ..."
$deadline = (Get-Date).AddMinutes(10)
do {
    Start-Sleep -Seconds 3
    try { $ok = (Invoke-WebRequest -Uri "$url/login" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 } catch { $ok = $false }
} until ($ok -or (Get-Date) -gt $deadline)
if (-not $ok) { Fail "The app did not answer within 10 minutes. Run 'docker compose logs' in this folder to see why." }

Write-Host ""
Write-Host "  Krov Document Control is running at $url" -ForegroundColor Green
Write-Host "  First time: choose 'Create an account' to make your company workspace."
Write-Host "  Stop it with stop-windows.cmd; your data is kept until you run reset-windows.cmd."
Write-Host ""
Start-Process $url
