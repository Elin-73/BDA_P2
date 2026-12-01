[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$VolumeName,
    [string]$OutputDirectory = (Join-Path (Split-Path -Parent $PSScriptRoot) "backups")
)

$ErrorActionPreference = "Stop"
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is required for the local Memgraph volume backup."
}

$volumes = docker volume ls --format "{{.Name}}"
if ($LASTEXITCODE -ne 0 -or $volumes -notcontains $VolumeName) {
    throw "Docker volume not found: $VolumeName"
}

New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backup = Join-Path $OutputDirectory ("bda-p2-memgraph-{0}.tar.gz" -f $timestamp)

docker run --rm `
    --volume "${VolumeName}:/source:ro" `
    --volume "${OutputDirectory}:/backup" `
    alpine tar czf "/backup/$([System.IO.Path]::GetFileName($backup))" -C /source .

if ($LASTEXITCODE -ne 0) {
    throw "Memgraph volume backup failed."
}
Write-Output $backup
