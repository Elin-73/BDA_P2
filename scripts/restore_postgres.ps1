[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = "High")]
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$PostgresUrl = $env:POSTGRES_URL
)

$ErrorActionPreference = "Stop"
if (-not $PostgresUrl) {
    throw "Configure POSTGRES_URL or pass -PostgresUrl."
}
if (-not (Test-Path -LiteralPath $BackupFile)) {
    throw "Backup file not found: $BackupFile"
}
if (-not (Get-Command pg_restore -ErrorAction SilentlyContinue)) {
    throw "pg_restore is required and must be available on PATH."
}
if (-not $PSCmdlet.ShouldProcess($PostgresUrl, "Restore PostgreSQL backup")) {
    return
}

pg_restore --dbname=$PostgresUrl --clean --if-exists --no-owner --no-privileges $BackupFile
if ($LASTEXITCODE -ne 0) {
    throw "pg_restore failed."
}
