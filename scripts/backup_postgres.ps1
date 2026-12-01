[CmdletBinding()]
param(
    [string]$OutputDirectory = (Join-Path (Split-Path -Parent $PSScriptRoot) "backups"),
    [string]$PostgresUrl = $env:POSTGRES_URL
)

$ErrorActionPreference = "Stop"
if (-not $PostgresUrl) {
    throw "Configure POSTGRES_URL or pass -PostgresUrl."
}
if (-not (Get-Command pg_dump -ErrorAction SilentlyContinue)) {
    throw "pg_dump is required and must be available on PATH."
}

New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backup = Join-Path $OutputDirectory ("bda-p2-postgres-{0}.backup" -f $timestamp)

pg_dump --dbname=$PostgresUrl --format=custom --no-owner --no-acl --file=$backup
if ($LASTEXITCODE -ne 0) {
    throw "pg_dump failed."
}

Write-Output $backup
