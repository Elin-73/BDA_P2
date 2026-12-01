[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = "High")]
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [Parameter(Mandatory = $true)]
    [string]$VolumeName
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path -LiteralPath $BackupFile)) {
    throw "Backup file not found: $BackupFile"
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is required for the local Memgraph volume restore."
}
if (-not $PSCmdlet.ShouldProcess($VolumeName, "Restore Memgraph volume backup")) {
    return
}

$backupDirectory = Split-Path -Parent (Resolve-Path $BackupFile)
$backupName = Split-Path -Leaf $BackupFile

docker volume inspect $VolumeName | Out-Null
if ($LASTEXITCODE -ne 0) {
    docker volume create $VolumeName | Out-Null
}

docker run --rm `
    --volume "${VolumeName}:/target" `
    --volume "${backupDirectory}:/backup:ro" `
    alpine sh -c "find /target -mindepth 1 -delete && tar xzf /backup/$backupName -C /target"

if ($LASTEXITCODE -ne 0) {
    throw "Memgraph volume restore failed."
}
