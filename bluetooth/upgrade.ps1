# In-place update/rollback for an already installed PodDeskBluetooth service.
# Review the source build and both SHA-256 values before running as administrator.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Binary,
    [Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{64}$')][string]$ExpectedHash,
    [Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{64}$')][string]$InstalledHash
)
$ErrorActionPreference = 'Stop'
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -or ![Environment]::Is64BitProcess) {
    throw 'Use an elevated 64-bit PowerShell.'
}
$folder = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'PodDeskBluetooth'
$exe = Join-Path $folder 'poddesk-bluetooth.exe'
$name = 'PodDeskBluetooth'
$info = Get-CimInstance Win32_Service -Filter "Name='PodDeskBluetooth'"
if ($info.PathName.Trim('"') -ne $exe -or $info.State -ne 'Running' -or $info.StartName -ne 'LocalSystem') {
    throw 'Unexpected service configuration.'
}
$Binary = (Get-Item -LiteralPath $Binary).FullName
foreach ($path in $folder, $exe, $Binary) {
    if ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Unexpected path redirection.'
    }
}
function Assert-BluetoothBinary([string]$Path, [string]$Digest) {
    if ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Digest) {
        throw 'Binary verification failed.'
    }
}
function Test-BluetoothBinding {
    $report = & $exe --status
    return ($LASTEXITCODE -eq 0 -and $report -contains 'guard tripped: False' -and
            ($report -match '\(WinUSB\)$') -and $report -contains 'service: Running')
}
function Stop-BluetoothForUpdate {
    # A normal SCM stop may request restoration of the native driver.
    & $exe --stop
    if ($LASTEXITCODE -ne 0 -or (Get-Service -Name $name).Status -ne 'Stopped') {
        throw 'Service did not stop cleanly.'
    }
}
function Start-BluetoothAfterUpdate {
    Start-Service -Name $name
    (Get-Service -Name $name).WaitForStatus('Running', [TimeSpan]::FromSeconds(30))
    Start-Sleep -Seconds 6
    if (!(Test-BluetoothBinding)) { throw 'Unexpected adapter or guard state.' }
}
Assert-BluetoothBinary $exe $InstalledHash
Assert-BluetoothBinary $Binary $ExpectedHash
if (!(Test-BluetoothBinding) -or $InstalledHash -eq $ExpectedHash) { throw 'Update preconditions failed.' }
$backup = Join-Path $folder ("previous-" + $InstalledHash.ToUpperInvariant() + ".exe")
if (!(Test-Path -LiteralPath $backup)) { [IO.File]::Copy($exe, $backup, $false) }
if ((Get-Item -LiteralPath $backup).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected backup.' }
Assert-BluetoothBinary $backup $InstalledHash
$stage = Join-Path $folder ([guid]::NewGuid().ToString('N') + '.tmp')
[IO.File]::Copy($Binary, $stage, $false)
Assert-BluetoothBinary $stage $ExpectedHash
Set-Location -LiteralPath $folder
try {
    Stop-BluetoothForUpdate
    Assert-BluetoothBinary $exe $InstalledHash
    $prior = $stage + '.previous'
    [IO.File]::Replace($stage, $exe, $prior)
    Assert-BluetoothBinary $prior $InstalledHash
    Remove-Item -LiteralPath $prior
    Assert-BluetoothBinary $exe $ExpectedHash
    Start-BluetoothAfterUpdate
} catch {
    if ((Get-FileHash -LiteralPath $exe).Hash -eq $ExpectedHash) {
        if ((Get-Service -Name $name).Status -ne 'Stopped') { Stop-BluetoothForUpdate }
        Assert-BluetoothBinary $backup $InstalledHash
        [IO.File]::Copy($backup, $exe, $true)
    }
    Assert-BluetoothBinary $exe $InstalledHash
    if ((Get-Service -Name $name).Status -eq 'Stopped') { Start-Service -Name $name }
    throw
} finally {
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage }
}
