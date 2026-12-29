#Requires -RunAsAdministrator
# Windows PowerShell 5.1. The build pins the service and hardware manifest.
param([ValidateSet('Install','Restore')][string]$Action='Install')
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$old='NekoDropService'
$name='PodDeskWireless'
$base=Join-Path $env:ProgramFiles 'nekodrop'
$dest=Join-Path $env:ProgramFiles $name
$store=Join-Path $env:ProgramData $name
$legacy=Join-Path $env:ProgramData 'nekodrop'
$file='poddesk-wireless.exe'
$exe=Join-Path $dest $file
$log=Join-Path $dest 'setup.log'
$sc=Join-Path $env:SystemRoot 'System32\sc.exe'
$binaryHash='@BINARY_SHA256@'
$manifestHash='@MANIFEST_SHA256@'

function Write-Stage([string]$message) {
    Add-Content -LiteralPath $log -Encoding ASCII -Value ("{0:s} {1}" -f [DateTime]::Now,$message)
}
function Assert-Plain([string]$path) {
    if ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Unexpected reparse point'
    }
}
function Assert-Digest([string]$path,[string]$expected) {
    Assert-Plain $path
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $expected) {throw 'Hash mismatch'}
}
function Get-OwnerService([string]$serviceName) {
    Get-CimInstance Win32_Service -Filter "Name='$serviceName'"
}
function Read-RadioState([string]$endpoint) {
    $pipe=[IO.Pipes.NamedPipeClientStream]::new('.', $endpoint, [IO.Pipes.PipeDirection]::InOut,
        [IO.Pipes.PipeOptions]::Asynchronous, [Security.Principal.TokenImpersonationLevel]::Anonymous)
    try {
        $pipe.Connect(1200)
        $reader=[IO.StreamReader]::new($pipe,[Text.Encoding]::UTF8)
        $task=$reader.ReadLineAsync()
        if (!$task.Wait(2500)) {throw 'Pipe timeout'}
        $state=$task.Result | ConvertFrom-Json
        if ($state.event -ne 'state') {throw 'Invalid state'}
        return $state
    } finally { $pipe.Dispose() }
}
function Stop-Owner([string]$serviceName) {
    $svc=Get-Service -Name $serviceName
    Set-Service -Name $serviceName -StartupType Disabled
    if ($svc.Status -ne 'Stopped') {
        if ($svc.Status -ne 'StopPending') {$svc.Stop()}
        $svc.WaitForStatus('Stopped',[TimeSpan]::FromSeconds(130))
    }
    if ((Get-OwnerService $serviceName).State -ne 'Stopped') {throw 'Owner still running'}
}
function Get-StationTap {
    $found=@(Get-NetAdapter -IncludeHidden | Where-Object { $_.Name -in 'nekodrop','poddesk' })
    if ($found.Count -ne 1 -or $found[0].ComponentID -ne 'tap0901') {
        throw 'Missing, conflicting or unexpected station TAP'
    }
    $found[0]
}
function Set-StationAlias([string]$aliasName) {
    $nic=Get-StationTap
    if ($nic.InterfaceGuid -ne $tapGuid) {throw 'Station adapter changed'}
    if ($nic.Name -cne $aliasName) {
        Write-Stage "Changing station alias to $aliasName"
        Rename-NetAdapter -InputObject $nic -NewName $aliasName -Confirm:$false
    }
    $after=Get-StationTap
    if ($after.InterfaceGuid -ne $tapGuid -or $after.Name -cne $aliasName) {throw 'TAP rename not confirmed'}
}
function Assert-StationLookup {
    $id=([guid]$tapGuid).ToString()
    $line=(& $exe --status | Select-String '^station TAP: ').Line
    if ($LASTEXITCODE -ne 0 -or $line -notlike "station TAP: poddesk $id (*)") {
        throw 'Service did not recognize the renamed TAP'
    }
    Write-Stage 'Verified poddesk station by GUID and driver'
}
function Wait-Radio([string]$endpoint,[int]$minimum,[string]$station='poddesk') {
    $deadline=[datetime]::UtcNow.AddSeconds(85)
    $last=''
    $ready=0
    do {
        Start-Sleep -Milliseconds 1200
        try { $s=Read-RadioState $endpoint } catch { $ready=0; continue }
        $count=@($s.known).Count
        $phase='pending'
        if ($s.radio -in 'on','off','starting','error') {$phase=$s.radio}
        $report="radio=$phase profiles=$count concurrent=$($s.effectiveMode -eq 'concurrent')"
        if ($last -ne $report) { Write-Stage $report; $last=$report }
        if ($phase -eq 'on' -and $s.mode -eq 'concurrent' -and $s.effectiveMode -eq 'concurrent' -and
            !$s.modeChanging -and $count -ge $minimum -and
            (Get-NetAdapter -Name 'awdl0' -ErrorAction SilentlyContinue).Status -eq 'Up' -and
            (Get-NetAdapter -Name $station -ErrorAction SilentlyContinue).Status -in 'Disconnected','Up') {
            $ready++
            if ($ready -ge 3) {return}
        } else {$ready=0}
    } while ([datetime]::UtcNow -lt $deadline)
    throw 'Radio health check failed'
}
function Restore-Owner {
    if (Get-OwnerService $name) {Stop-Owner $name}
    Set-StationAlias 'nekodrop'
    Set-Service -Name $old -StartupType Automatic
    Start-Service -Name $old
    Wait-Radio 'nekodrop' 0 'nekodrop'
    Write-Stage 'Previous wireless service restored'
}
function Initialize-Store {
    if (!(Test-Path -LiteralPath $store)) {
        $acl=[Security.AccessControl.DirectorySecurity]::new()
        $acl.SetSecurityDescriptorSddlForm('O:BAG:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)')
        [void][IO.Directory]::CreateDirectory($store,$acl)
    }
    Assert-Plain $store
    $security=Get-Acl -LiteralPath $store
    $admins=@('S-1-5-18','S-1-5-32-544')
    if (!$security.AreAccessRulesProtected -or $security.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin $admins) {
        throw 'Untrusted data directory'
    }
    foreach ($entry in $security.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($entry.IdentityReference.Value -notin $admins) {throw 'Unexpected access to service settings'}
    }
    Assert-Plain $legacy
    foreach ($leaf in 'service.json','networks.dat') {
        $from=Join-Path $legacy $leaf
        $to=Join-Path $store $leaf
        if (Test-Path -LiteralPath $to) { Assert-Plain $to; continue }
        if (!(Test-Path -LiteralPath $from)) { Write-Stage "No legacy $leaf"; continue }
        Assert-Plain $from
        [IO.File]::Copy($from,$to,$false)
        Assert-Digest $to (Get-FileHash -LiteralPath $from).Hash
        Write-Stage "Migrated $leaf"
    }
}

if (![Environment]::Is64BitProcess) {throw 'Use Windows PowerShell x64'}
$prior=Get-OwnerService $old
$current=Get-OwnerService $name
if ($prior.PathName -ne ('"'+$base+'\nekodrop-engine.exe" service') -or $prior.StartName -ne 'LocalSystem') {
    throw 'Unexpected previous service'
}
if ($current -and ($current.PathName -ne ('"'+$exe+'"') -or $current.StartName -ne 'LocalSystem')) {
    throw 'Service path or account mismatch'
}
if (!(Test-Path -LiteralPath $dest)) { [void][IO.Directory]::CreateDirectory($dest) }
Assert-Plain $dest
if (Test-Path -LiteralPath $log) {Assert-Plain $log}
$guard=[IO.File]::Open((Join-Path $dest 'setup.lock'),'OpenOrCreate','ReadWrite','None')
$changed=$false
try {
    Write-Stage "$Action preflight"
    if (Get-Process -Name 'nekodrop','nekodrop-gpui','PodDesk','appledows' -ErrorAction SilentlyContinue) {
        Write-Stage 'Close desktop clients before changing wireless service'
        exit 11
    }
    $other=Get-Process -Name 'nekodrop-engine' -ErrorAction SilentlyContinue | Where-Object Id -ne $prior.ProcessId
    if ($other) { Write-Stage 'Transfer process is active'; exit 12 }
    $tap=Get-StationTap
    $tapGuid=$tap.InterfaceGuid
    $initialAlias=$tap.Name
    if ($Action -eq 'Restore') {
        if (!$current) {throw 'appledows Wireless not installed'}
        Restore-Owner
        exit 0
    }
    $upgrade=$current.State -eq 'Running'
    if ($upgrade) {
        if ($prior.State -ne 'Stopped' -or $prior.StartMode -ne 'Disabled') {throw 'Legacy owner must stay disabled'}
        Assert-Plain $exe
        $previousHash=(Get-FileHash -LiteralPath $exe).Hash
        if ($previousHash -eq $binaryHash -and $initialAlias -ceq 'poddesk') {
            Assert-StationLookup
            Wait-Radio $name 0
            Write-Stage 'Already active'
            exit 0
        }
        $before=Read-RadioState $name
    } else {
        if ($prior.StartMode -ne 'Auto' -or $prior.State -ne 'Running') {throw 'Expected running previous service'}
        $before=Read-RadioState 'nekodrop'
    }
    if (!(Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' -and $_.MediaType -eq '802.3' })) {
        Write-Stage 'No active Ethernet link'; exit 13
    }
    if ($before.mode -ne 'concurrent' -or $before.effectiveMode -ne 'concurrent' -or $before.radio -ne 'on' -or
        $before.modeChanging -or $before.wifi -in 'connecting','connected') { throw 'Expected idle concurrent radio' }
    $minimum=@($before.known).Count
    Write-Stage "Checking components. Saved profiles=$minimum"
    $manifest=Join-Path $PSScriptRoot 'components.sha256'
    Assert-Digest $manifest $manifestHash
    Assert-Digest (Join-Path $PSScriptRoot $file) $binaryHash
    foreach ($row in Get-Content -LiteralPath $manifest -Encoding ASCII) {
        if ($row -notmatch '^([a-f0-9]{64})  ((?:awdl|driver|licenses|radio|radio\\firmware)\\[a-z0-9_+.-]+)$') {throw 'Invalid manifest'}
        $digest=$Matches[1]
        $relative=$Matches[2]
        $src=Join-Path $base $relative
        $out=Join-Path $dest $relative
        if ($upgrade) {
            Assert-Digest $out $digest
            continue
        }
        Assert-Digest $src $digest
        $parent=Split-Path -Parent $out
        [void][IO.Directory]::CreateDirectory($parent)
        Assert-Plain $parent
        if (Test-Path -LiteralPath $out) {Assert-Plain $out}
        [IO.File]::Copy($src,$out,$true)
        Assert-Digest $out $digest
    }
    $staged=Join-Path $dest ("update-"+[guid]::NewGuid().ToString()+".exe")
    $backup=Join-Path $dest ("previous-"+[guid]::NewGuid().ToString()+".exe")
    [IO.File]::Copy((Join-Path $PSScriptRoot $file),$staged,$false)
    Assert-Digest $staged $binaryHash
    & $staged --selftest | Out-Null
    if ($LASTEXITCODE -ne 0) {throw 'Selftest failed'}
    Write-Stage 'Verified. Stopping previous owner'
    $changed=$true
    if ($upgrade) {
        Stop-Owner $name
        [IO.File]::Replace($staged,$exe,$backup)
    } else {
        Stop-Owner $old
        Write-Stage 'Previous owner stopped. Migrating settings'
        Initialize-Store
        if ($minimum -gt 0 -and !(Test-Path -LiteralPath (Join-Path $store 'networks.dat'))) {throw 'Missing encrypted profiles'}
        if (Test-Path -LiteralPath $exe) {Assert-Plain $exe}
        [IO.File]::Copy($staged,$exe,$true)
        [IO.File]::Delete($staged)
    }
    Assert-Digest $exe $binaryHash
    Set-StationAlias 'poddesk'
    Assert-StationLookup
    if (!$current) {
        New-Service -Name $name -BinaryPathName ('"'+$exe+'"') -DisplayName 'appledows Wireless' -StartupType Automatic -Description 'appledows Wi-Fi station and AWDL virtual adapter service' | Out-Null
    } else { Set-Service -Name $name -StartupType Automatic }
    & $sc failure $name reset= 86400 actions= restart/5000/restart/30000 | Out-Null
    if ($LASTEXITCODE -ne 0) {throw 'SCM recovery configuration failed'}
    Write-Stage 'Starting appledows Wireless'
    Start-Service -Name $name
    Wait-Radio $name $minimum
    if ((Get-OwnerService $old).StartMode -ne 'Disabled') {throw 'Legacy owner was re-enabled'}
    Write-Stage 'appledows Wireless ready'
    exit 0
} catch {
    $line=$_.InvocationInfo.ScriptLineNumber
    $kind=$_.Exception.GetType().Name
    if ($changed) {
        try {
            if ($upgrade) {
                Stop-Owner $name
                Set-StationAlias $initialAlias
                if (Test-Path -LiteralPath $backup) {
                    Assert-Digest $backup $previousHash
                    [IO.File]::Copy($backup,$exe,$true)
                }
                Assert-Digest $exe $previousHash
                Set-Service -Name $name -StartupType Automatic
                Start-Service -Name $name
                Wait-Radio $name $minimum $initialAlias
                Write-Stage 'Previous service build restored'
            } else { Restore-Owner }
        } catch {
            Write-Stage "Recovery requires attention at line $($_.InvocationInfo.ScriptLineNumber)"
            exit 21
        }
    }
    Write-Stage "Failed at line $line ($kind)"
    exit 20
} finally { $guard.Dispose() }

