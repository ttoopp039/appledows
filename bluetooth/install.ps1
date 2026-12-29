param(
    [string]$Binary = "$PSScriptRoot\poddesk-bluetooth.exe",
    [string]$Usbip = "$PSScriptRoot\USBip-0.9.8.1-x64.exe",
    [string]$ExpectedHash,
    [switch]$Restore
)
# Run from a 64-bit administrator PowerShell. No reboot or boot-policy changes.
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -or ![Environment]::Is64BitProcess) {
    throw "Use a 64-bit administrator PowerShell."
}
$folder = Join-Path $env:ProgramFiles 'PodDeskBluetooth'
$exe = Join-Path $folder 'poddesk-bluetooth.exe'
if ($Restore) {
    & $exe --uninstall
    if ($LASTEXITCODE -ne 0) { throw 'Restore incomplete. Check the service log.' }
    return
}
if (Get-Service -Name WPodsService,PodDeskBluetooth -ErrorAction SilentlyContinue) {
    throw 'An adapter service already exists. Uninstall it before changing ownership.'
}
if (!$ExpectedHash -or (Get-FileHash -LiteralPath $Binary).Hash -ne $ExpectedHash) {
    throw 'Unexpected service build.'
}
if (Test-Path -LiteralPath $folder) {
    if ((Get-Item -LiteralPath $folder).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Unexpected service directory.'
    }
} else {
    New-Item -Path $folder -ItemType Directory | Out-Null
}
Set-Location -LiteralPath $folder
Start-Transcript -LiteralPath "$folder\install.log" -Append
try {
    Copy-Item -LiteralPath $Binary -Destination $exe
    if ((Get-FileHash -LiteralPath $exe).Hash -ne $ExpectedHash) { throw 'Service copy failed.' }
    $client = Join-Path $env:ProgramFiles 'USBip\usbip.exe'
    if (!(Test-Path -LiteralPath $client)) {
        $installer = Join-Path $folder 'USBip-0.9.8.1-x64.exe'
        Copy-Item -LiteralPath $Usbip -Destination $installer
        if ((Get-FileHash -LiteralPath $installer).Hash -ne '38CAD6D4432B52D5BB9409D9AD03B72FDFFC4ADA4CD3A48FBECA1A2752A8518A' -or
            (Get-AuthenticodeSignature -LiteralPath $installer).Status -ne 'Valid') {
            throw 'USBip installer verification failed.'
        }
        $argsList = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS="!desktopicon" /LOG="' + $folder + '\usbip-install.log"'
        $process = Start-Process -FilePath $installer -ArgumentList $argsList -PassThru -Wait -WindowStyle Hidden
        if ($process.ExitCode -ne 0 -or !(Test-Path -LiteralPath $client)) {
            throw "USBip setup returned $($process.ExitCode). Check usbip-install.log before continuing."
        }
        Remove-Item -LiteralPath $installer
    }
    & $exe --install
    if ($LASTEXITCODE -ne 0) {
        & $exe --uninstall
        throw 'Service failed to start. Native driver restoration requested.'
    }
    & $exe --status
} finally {
    Stop-Transcript
}
