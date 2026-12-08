# Shared Windows Podman Machine lifecycle helper, dot-sourced by
# launcher/windows/core.ps1. Manages the shared dedicated 'hull' Podman
# Machine via podman.exe (inspect, init, set --import-native-ca, start, stop),
# persists host machine configuration in %USERPROFILE%\.config\hull\machine.json,
# refuses conflicts when another Podman Machine is running, and coordinates
# multi-session start/stop with kernel-released exclusive FileStream locks under
# %LOCALAPPDATA%\hull.
# ASCII only: Windows PowerShell 5.1 reads files without a BOM as ANSI.

$script:DefaultWindowsMachine = 'hull'
$script:MachineSchemaVersion = 1
$script:MachineNamePattern = '^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}\z'
$script:Utf8NoBom = New-Object Text.UTF8Encoding($false)

function Get-UserProfileFolder {
    $profileDir = Get-Setting 'USERPROFILE'
    if ($null -eq $profileDir) { $profileDir = [Environment]::GetFolderPath('UserProfile') }
    if ([string]::IsNullOrEmpty($profileDir)) { return $null }
    return $profileDir
}

function Get-SandboxConfigRoot {
    $profileDir = Get-UserProfileFolder
    if ($null -eq $profileDir) { return $null }
    if (-not $onWindows -and $profileDir -cmatch '^[A-Za-z]:[\\/]') { return $null }
    return [IO.Path]::GetFullPath([IO.Path]::Combine($profileDir, '.config', 'hull'))
}

function Get-SandboxStateRoot {
    if ([string]::IsNullOrEmpty($localData)) { return $null }
    return [IO.Path]::GetFullPath([IO.Path]::Combine($localData, 'hull'))
}

function Test-MachineReparsePoint([string]$Path) {
    try {
        $attributes = [IO.File]::GetAttributes($Path)
    } catch {
        return $false
    }
    return (($attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)
}

function Assert-TrustedMachinePath([string]$Path) {
    $current = [IO.Path]::GetFullPath($Path)
    while (-not [string]::IsNullOrEmpty($current)) {
        if ([IO.Directory]::Exists($current) -or [IO.File]::Exists($current)) {
            if (Test-MachineReparsePoint $current) {
                Exit-Entry ($current + ' is a link (reparse point); machine state does not use links')
            }
        }
        $parent = [IO.Path]::GetDirectoryName($current)
        if ([string]::IsNullOrEmpty($parent) -or $parent -ceq $current) { break }
        $current = $parent
    }
    if ($onWindows -and ([IO.Directory]::Exists($Path) -or [IO.File]::Exists($Path))) {
        $owner = (Get-Acl -LiteralPath $Path).GetOwner([Security.Principal.SecurityIdentifier])
        $administrators = New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')
        if ($owner -ne [Security.Principal.WindowsIdentity]::GetCurrent().User -and $owner -ne $administrators) {
            Exit-Entry ($Path + ' belongs to another account (' + $owner + '); remove it or ask its owner')
        }
    }
}

function Test-SandboxConfigAclRule([string]$OwnerSid, [bool]$AreAccessRulesProtected, [object[]]$AccessRules, [string]$CurrentUserSid) {
    $systemSid = 'S-1-5-18'
    $adminsSid = 'S-1-5-32-544'
    $allowedOwners = @($CurrentUserSid, $adminsSid)
    if ($allowedOwners -notcontains $OwnerSid) {
        return ('owner is ' + $OwnerSid + ', not the current user or Administrators')
    }
    if (-not $AreAccessRulesProtected) {
        return 'NTFS permission inheritance is enabled'
    }
    $allowedPrincipals = @($CurrentUserSid, $systemSid, $adminsSid)
    $hasCurrentUserAllow = $false
    foreach ($rule in @($AccessRules)) {
        if ($null -eq $rule) { continue }
        $accessType = [string]$rule.AccessControlType
        if ($accessType -cne 'Allow') { continue }
        $sidValue = $null
        if ($rule.IdentityReference -is [string]) {
            $sidValue = $rule.IdentityReference
        } elseif ($null -ne $rule.IdentityReference) {
            try {
                $sidValue = $rule.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
            } catch {
                $sidValue = [string]$rule.IdentityReference
            }
        }
        if ([string]::IsNullOrEmpty($sidValue) -or ($allowedPrincipals -notcontains $sidValue)) {
            return ('grants access to unauthorized principal ' + $sidValue)
        }
        if ($sidValue -ceq $CurrentUserSid) {
            $hasCurrentUserAllow = $true
        }
    }
    if (-not $hasCurrentUserAllow) {
        return 'current user SID has no Allow rule'
    }
    return $null
}

function Write-PrivateSandboxConfigAcl([string]$Path) {
    $currentUser = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $systemSid = New-Object Security.Principal.SecurityIdentifier('S-1-5-18')
    $adminsSid = New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')
    $acl = Get-Acl -LiteralPath $Path
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($existing in @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))) {
        [void]$acl.RemoveAccessRule($existing)
    }
    $inherit = [Security.AccessControl.InheritanceFlags]::ContainerInherit -bor
        [Security.AccessControl.InheritanceFlags]::ObjectInherit
    $prop = [Security.AccessControl.PropagationFlags]::None
    $allow = [Security.AccessControl.AccessControlType]::Allow
    $full = [Security.AccessControl.FileSystemRights]::FullControl
    foreach ($principal in @($currentUser, $systemSid, $adminsSid)) {
        $rule = New-Object Security.AccessControl.FileSystemAccessRule($principal, $full, $inherit, $prop, $allow)
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function Confirm-PrivateSandboxConfigRoot([switch]$Create) {
    $root = Get-SandboxConfigRoot
    if ($null -eq $root) { return $null }
    Assert-TrustedMachinePath $root
    if ([IO.File]::Exists($root)) {
        Exit-Entry ($root + ' must be a directory, not a file')
    }
    $existed = [IO.Directory]::Exists($root)
    if (-not $existed) {
        if (-not $Create) { return $root }
        [void][IO.Directory]::CreateDirectory($root)
        Assert-TrustedMachinePath $root
        if ($onWindows) {
            try {
                Write-PrivateSandboxConfigAcl $root
            } catch {
                Exit-Entry ('cannot set private NTFS permissions on ' + $root + ': ' + $_.Exception.Message)
            }
        }
    }
    if ($onWindows -and [IO.Directory]::Exists($root)) {
        try {
            $acl = Get-Acl -LiteralPath $root
            $ownerSid = $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
            $currentSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
            $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
            $problem = Test-SandboxConfigAclRule $ownerSid ([bool]$acl.AreAccessRulesProtected) $rules $currentSid
        } catch {
            Exit-Entry ('cannot inspect NTFS permissions on ' + $root + ': ' + $_.Exception.Message)
        }
        if ($null -ne $problem) {
            Exit-Entry ($root + ' has unsafe Windows NTFS permissions (' + $problem + '); existing permissions were ' +
                'not changed. Restrict it to your account, SYSTEM, and Administrators with: ' +
                'icacls "' + $root + '" /inheritance:r /grant:r "%USERNAME%:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F"')
        }
    }
    return $root
}

function Test-PodmanExecutable {
    return ($null -ne (Get-Command -Name 'podman.exe' -CommandType Application -ErrorAction SilentlyContinue))
}

function Invoke-PodmanProbe([string[]]$PodmanArguments) {
    $podman = Get-Command -Name 'podman.exe' -CommandType Application -ErrorAction SilentlyContinue
    if ($null -eq $podman) { Exit-Entry 'podman.exe was not found on PATH' }

    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $podman.Path
    $info.WorkingDirectory = $ExecutionContext.SessionState.Path.CurrentFileSystemLocation.ProviderPath
    # The arguments are fixed switches and validated machine names, all single tokens.
    $info.Arguments = $PodmanArguments -join ' '
    $info.UseShellExecute = $false
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    foreach ($varName in @('CONTAINER_HOST', 'CONTAINER_CONNECTION', 'DOCKER_HOST')) {
        $info.EnvironmentVariables.Remove($varName)
    }
    try {
        $process = [System.Diagnostics.Process]::Start($info)
    } catch {
        Exit-Entry ('cannot run podman.exe: ' + $_.Exception.Message)
    }
    try {
        # A terminal stdin can make machine start prompt to change the default connection.
        $process.StandardInput.Close()
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        return [pscustomobject]@{
            Code = $process.ExitCode
            Stdout = ($stdout.Result -replace "`0", '').Replace("`r`n", "`n").TrimEnd()
            Stderr = ($stderr.Result -replace "`0", '').Replace("`r`n", "`n").TrimEnd()
        }
    } finally {
        $process.Dispose()
    }
}

function Assert-ImportCaSupported([string]$StderrText) {
    $lower = if ($null -ne $StderrText) { $StderrText.ToLowerInvariant() } else { '' }
    if ($lower.Contains('import-native-ca') -and
        ($lower.Contains('unknown flag') -or $lower.Contains('flag provided but not defined'))) {
        Exit-Entry ('this Podman version does not support --import-native-ca; upgrade Podman to 6.0+ ' +
            'or disable host CA trust')
    }
}

function Get-PodmanMachineList {
    $result = Invoke-PodmanProbe @('machine', 'list', '--format', 'json')
    if ($result.Code -ne 0) {
        $detail = if ($result.Stderr) { $result.Stderr.Trim() } else { $result.Stdout.Trim() }
        Exit-Entry ('cannot list Podman machines' + $(if ($detail) { ': ' + $detail } else { '' }))
    }
    $text = $result.Stdout.Trim()
    if ([string]::IsNullOrEmpty($text) -or $text -ceq 'null') { return , @() }
    try {
        $parsed = $text | ConvertFrom-Json
    } catch {
        Exit-Entry ('podman machine list returned invalid JSON: ' + $_.Exception.Message)
    }
    $items = New-Object 'System.Collections.Generic.List[object]'
    foreach ($entry in @($parsed)) {
        if ($null -eq $entry) { continue }
        $nameProp = $entry.PSObject.Properties['Name']
        if ($null -eq $nameProp -or -not ($nameProp.Value -is [string])) { continue }
        $runningProp = $entry.PSObject.Properties['Running']
        $startingProp = $entry.PSObject.Properties['Starting']
        $vmTypeProp = $entry.PSObject.Properties['VMType']
        $items.Add([pscustomobject]@{
            Name = $nameProp.Value.TrimEnd('*')
            Running = ($null -ne $runningProp -and [bool]$runningProp.Value)
            Starting = ($null -ne $startingProp -and [bool]$startingProp.Value)
            VMType = if ($null -ne $vmTypeProp -and $null -ne $vmTypeProp.Value) { [string]$vmTypeProp.Value } else { '' }
        })
    }
    return , $items.ToArray()
}

function Get-PodmanMachineInspect([string]$MachineName) {
    $result = Invoke-PodmanProbe @('machine', 'inspect', $MachineName)
    if ($result.Code -ne 0) { return $null }
    $text = $result.Stdout.Trim()
    if ([string]::IsNullOrEmpty($text)) { return $null }
    try {
        $parsed = $text | ConvertFrom-Json
    } catch {
        Exit-Entry ('podman machine inspect returned invalid JSON: ' + $_.Exception.Message)
    }
    $records = @($parsed)
    if ($records.Count -ne 1 -or $null -eq $records[0]) {
        Exit-Entry ('podman machine inspect returned unexpected metadata for ''' + $MachineName + '''')
    }
    $record = $records[0]
    $nameProp = $record.PSObject.Properties['Name']
    if ($null -eq $nameProp -or [string]$nameProp.Value -cne $MachineName) {
        Exit-Entry ('podman machine inspect returned metadata for an unexpected machine')
    }
    return $record
}

function Find-PodmanMachineConflict([string]$TargetName, [object[]]$MachineList) {
    $target = $null
    foreach ($item in @($MachineList)) {
        if ($item.Name -ceq $TargetName) {
            $target = $item
        } elseif ($item.Running -or $item.Starting) {
            Exit-Entry ('another Podman machine (''' + $item.Name + ''') is currently running; ' +
                'stop it with podman machine stop ' + $item.Name + ' and retry')
        }
    }
    return $target
}

function Resolve-MachineName([string]$MachineOverride, [string]$DistroOverride) {
    if (-not [string]::IsNullOrEmpty($MachineOverride)) { return $MachineOverride }
    if (-not [string]::IsNullOrEmpty($DistroOverride)) {
        if ($DistroOverride -ceq 'podman-machine-default') { return 'podman-machine-default' }
        if ($DistroOverride.StartsWith('podman-', [StringComparison]::Ordinal) -and $DistroOverride.Length -gt 7) {
            return $DistroOverride.Substring(7)
        }
        return $DistroOverride
    }
    return $script:DefaultWindowsMachine
}

function Resolve-MachineDistro([string]$MachineName, [string]$DistroOverride, $InspectInfo, [string[]]$RegisteredDistros) {
    if (-not [string]::IsNullOrEmpty($DistroOverride)) { return $DistroOverride }
    if ($null -ne $InspectInfo) {
        $wslProp = $InspectInfo.PSObject.Properties['WSLConfig']
        if ($null -ne $wslProp -and $null -ne $wslProp.Value) {
            $distProp = $wslProp.Value.PSObject.Properties['DistributionName']
            if ($null -ne $distProp -and -not [string]::IsNullOrEmpty([string]$distProp.Value)) {
                return [string]$distProp.Value
            }
        }
    }
    $defaultDistro = if ($MachineName -ceq 'podman-machine-default') {
        'podman-machine-default'
    } else {
        'podman-' + $MachineName
    }
    if ($null -ne $RegisteredDistros -and $RegisteredDistros.Count -gt 0) {
        if ($RegisteredDistros -contains $defaultDistro) { return $defaultDistro }
        if ($RegisteredDistros -contains $MachineName) { return $MachineName }
    }
    return $defaultDistro
}

function Resolve-MachineUser([string]$UserOverride, $InspectInfo) {
    if (-not [string]::IsNullOrEmpty($UserOverride)) { return $UserOverride }
    if ($null -ne $InspectInfo) {
        $sshProp = $InspectInfo.PSObject.Properties['SSHConfig']
        if ($null -ne $sshProp -and $null -ne $sshProp.Value) {
            $remoteProp = $sshProp.Value.PSObject.Properties['RemoteUsername']
            if ($null -ne $remoteProp -and $remoteProp.Value -is [string] -and
                $remoteProp.Value -cmatch '^[A-Za-z0-9._-]+\z' -and $remoteProp.Value -cne 'root') {
                return $remoteProp.Value
            }
        }
    }
    return 'user'
}

function Read-MachineConfig {
    $root = Get-SandboxConfigRoot
    if ($null -eq $root) { return $null }
    $path = [IO.Path]::Combine($root, 'machine.json')
    if (-not [IO.File]::Exists($path)) {
        if ([IO.Directory]::Exists($path) -or (Test-MachineReparsePoint $path)) {
            Exit-Entry ('unsafe machine configuration path: ' + $path)
        }
        return $null
    }
    Assert-TrustedMachinePath $root
    Assert-TrustedMachinePath $path
    try {
        $data = [IO.File]::ReadAllText($path, $script:Utf8NoBom) | ConvertFrom-Json
    } catch {
        Exit-Entry ('cannot read machine configuration ' + $path + ': ' + $_.Exception.Message)
    }
    if ($null -eq $data) { Exit-Entry ('invalid machine configuration in ' + $path) }
    $expectedKeys = @('import_native_ca', 'machine', 'schema_version')
    $actualKeys = @($data.PSObject.Properties | ForEach-Object { $_.Name } | Sort-Object -CaseSensitive)
    if (($actualKeys -join ',') -cne ($expectedKeys -join ',')) {
        Exit-Entry ('invalid or unsupported fields in machine configuration ' + $path)
    }
    $version = $data.PSObject.Properties['schema_version'].Value
    if (-not ($version -is [int] -or $version -is [long]) -or [int]$version -ne $script:MachineSchemaVersion) {
        Exit-Entry ('unsupported schema_version in ' + $path)
    }
    $machineValue = $data.PSObject.Properties['machine'].Value
    if (-not ($machineValue -is [string]) -or $machineValue -cnotmatch $script:MachineNamePattern) {
        Exit-Entry ('invalid machine name in ' + $path)
    }
    $importCa = $data.PSObject.Properties['import_native_ca'].Value
    if (-not ($importCa -is [bool])) {
        Exit-Entry ('import_native_ca must be a boolean in ' + $path)
    }
    return [pscustomobject]@{
        schema_version = [int]$version
        machine = $machineValue
        import_native_ca = [bool]$importCa
    }
}

function Write-MachineConfig([string]$MachineName, [bool]$ImportNativeCa) {
    $root = Confirm-PrivateSandboxConfigRoot -Create
    if ($null -eq $root) { Exit-Entry 'USERPROFILE is not set, so machine.json cannot be saved' }
    $path = [IO.Path]::Combine($root, 'machine.json')
    if ([IO.Directory]::Exists($path) -or (Test-MachineReparsePoint $path)) {
        Exit-Entry ('unsafe machine configuration path: ' + $path)
    }
    $payload = [ordered]@{
        schema_version = $script:MachineSchemaVersion
        machine = $MachineName
        import_native_ca = $ImportNativeCa
    }
    $text = ($payload | ConvertTo-Json -Depth 3) + "`n"
    $bytes = $script:Utf8NoBom.GetBytes($text)
    $temporary = $path + '.' + [guid]::NewGuid().ToString('N') + '.new'
    try {
        [IO.File]::WriteAllBytes($temporary, $bytes)
        if ([IO.File]::Exists($path)) {
            [void][IO.File]::Replace($temporary, $path, [NullString]::Value)
        } else {
            [IO.File]::Move($temporary, $path)
        }
    } catch {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
        Exit-Entry ('cannot write machine configuration ' + $path + ': ' + $_.Exception.Message)
    }
}

function Initialize-PodmanMachine([string]$MachineName, [bool]$ImportNativeCa) {
    $argsList = New-Object 'System.Collections.Generic.List[string]'
    $argsList.Add('machine')
    $argsList.Add('init')
    if ($ImportNativeCa) { $argsList.Add('--import-native-ca') }
    $argsList.Add($MachineName)
    $result = Invoke-PodmanProbe $argsList.ToArray()
    if ($result.Code -ne 0) {
        Assert-ImportCaSupported $result.Stderr
        $detail = if ($result.Stderr) { $result.Stderr.Trim() } else { $result.Stdout.Trim() }
        Exit-Entry ('failed to initialize Podman machine ''' + $MachineName + '''' +
            $(if ($detail) { ': ' + $detail } else { '' }))
    }
}

function Invoke-PodmanMachineCaUpdate([string]$MachineName, [bool]$ImportNativeCa) {
    $flag = '--import-native-ca=' + $(if ($ImportNativeCa) { 'true' } else { 'false' })
    $result = Invoke-PodmanProbe @('machine', 'set', $flag, $MachineName)
    if ($result.Code -ne 0) {
        Assert-ImportCaSupported $result.Stderr
        $detail = if ($result.Stderr) { $result.Stderr.Trim() } else { $result.Stdout.Trim() }
        Exit-Entry ('failed to update Podman machine ''' + $MachineName + '''' +
            $(if ($detail) { ': ' + $detail } else { '' }))
    }
}

function Invoke-PodmanMachineStart([string]$MachineName) {
    $result = Invoke-PodmanProbe @('machine', 'start', $MachineName)
    if ($result.Code -ne 0) {
        $lower = $result.Stderr.ToLowerInvariant()
        if ($lower.Contains('already running')) { return }
        $detail = if ($result.Stderr) { $result.Stderr.Trim() } else { $result.Stdout.Trim() }
        Exit-Entry ('failed to start Podman machine ''' + $MachineName + '''' +
            $(if ($detail) { ': ' + $detail } else { '' }))
    }
}

function Invoke-PodmanMachineStop([string]$MachineName) {
    $result = Invoke-PodmanProbe @('machine', 'stop', $MachineName)
    if ($result.Code -ne 0) {
        $lower = $result.Stderr.ToLowerInvariant()
        if ($lower.Contains('already stopped') -or $lower.Contains('not running')) { return }
        $detail = if ($result.Stderr) { $result.Stderr.Trim() } else { $result.Stdout.Trim() }
        [Console]::Error.WriteLine($script:Prefix + ': warning: failed to stop Podman machine ''' +
            $MachineName + '''' + $(if ($detail) { ': ' + $detail } else { '' }))
    }
}

function Get-MachineLockFolder([string]$MachineName) {
    $stateRoot = Get-SandboxStateRoot
    if ($null -eq $stateRoot) { Exit-Entry 'LOCALAPPDATA is not set, so session lock state cannot be created' }
    $machineDir = [IO.Path]::Combine($stateRoot, 'machines', $MachineName)
    $sessionsDir = [IO.Path]::Combine($machineDir, 'sessions')
    Assert-TrustedMachinePath $sessionsDir
    [void][IO.Directory]::CreateDirectory($sessionsDir)
    Assert-TrustedMachinePath $machineDir
    Assert-TrustedMachinePath $sessionsDir
    return [pscustomobject]@{ Base = $machineDir; Sessions = $sessionsDir }
}

function Open-LifecycleLock([string]$MachineName) {
    $folders = Get-MachineLockFolder $MachineName
    $lockPath = [IO.Path]::Combine($folders.Base, 'lifecycle.lock')
    if ([IO.Directory]::Exists($lockPath) -or (Test-MachineReparsePoint $lockPath)) {
        Exit-Entry ('unsafe lifecycle lock path: ' + $lockPath)
    }
    for ($attempt = 0; $attempt -lt 100; $attempt++) {
        try {
            $stream = New-Object IO.FileStream($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite,
                [IO.FileShare]::None)
            return [pscustomobject]@{ Stream = $stream; Folders = $folders }
        } catch [IO.IOException] {
            Start-Sleep -Milliseconds 100
        }
    }
    Exit-Entry ('timed out waiting for Podman machine lifecycle lock (' + $lockPath + ')')
}

function Test-OtherSessionLock([string]$SessionsDir, [string]$IgnorePath) {
    $live = $false
    $compare = if ($onWindows) { [StringComparison]::OrdinalIgnoreCase } else { [StringComparison]::Ordinal }
    foreach ($candidate in @([IO.Directory]::GetFiles($SessionsDir, '*.lock'))) {
        if (-not [string]::IsNullOrEmpty($IgnorePath) -and [string]::Equals($candidate, $IgnorePath, $compare)) {
            continue
        }
        if (Test-MachineReparsePoint $candidate) { continue }
        try {
            $probe = New-Object IO.FileStream($candidate, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite,
                [IO.FileShare]::None, 1, [IO.FileOptions]::DeleteOnClose)
            $probe.Dispose()
            if ([IO.File]::Exists($candidate)) {
                try { [IO.File]::Delete($candidate) } catch { $null = $_ }
            }
        } catch [IO.FileNotFoundException] {
            continue
        } catch {
            $live = $true
        }
    }
    return $live
}

function Enter-MachineSession([string]$MachineName) {
    $lifecycle = Open-LifecycleLock $MachineName
    try {
        $list = Get-PodmanMachineList
        $target = Find-PodmanMachineConflict $MachineName $list
        if ($null -eq $target) {
            Exit-Entry ('Podman machine ''' + $MachineName + ''' does not exist; run .\' + $entryName +
                ' --hull-setup to initialize it')
        }
        $sessionPath = [IO.Path]::Combine($lifecycle.Folders.Sessions,
            ([string]$PID + '-' + [guid]::NewGuid().ToString('N') + '.lock'))
        $sessionStream = New-Object IO.FileStream($sessionPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::ReadWrite,
            [IO.FileShare]::None, 1, [IO.FileOptions]::DeleteOnClose)
        $started = $false
        try {
            if (-not $target.Running) { Invoke-PodmanMachineStart $MachineName }
            $started = $true
        } finally {
            if (-not $started) {
                $sessionStream.Dispose()
                if ([IO.File]::Exists($sessionPath)) { [IO.File]::Delete($sessionPath) }
            }
        }
        return [pscustomobject]@{
            Machine = $MachineName
            Path = $sessionPath
            Stream = $sessionStream
        }
    } finally {
        $lifecycle.Stream.Dispose()
    }
}

function Exit-MachineSession($Lease) {
    if ($null -eq $Lease) { return }
    $lifecycle = Open-LifecycleLock $Lease.Machine
    try {
        try {
            $Lease.Stream.Dispose()
        } catch {
            $null = $_
        }
        if ([IO.File]::Exists($Lease.Path)) {
            try { [IO.File]::Delete($Lease.Path) } catch { $null = $_ }
        }
        if (-not (Test-OtherSessionLock $lifecycle.Folders.Sessions $null)) {
            Invoke-PodmanMachineStop $Lease.Machine
        }
    } finally {
        $lifecycle.Stream.Dispose()
    }
}

function Read-HostYesNo([string]$Question, [bool]$Default) {
    $hint = if ($Default) { 'yes' } else { 'no' }
    while ($true) {
        [Console]::Out.Write($Question + ' (yes/no) [' + $hint + ']: ')
        $line = [Console]::In.ReadLine()
        if ($null -eq $line) { return $Default }
        $answer = $line.Trim().ToLowerInvariant()
        if ([string]::IsNullOrEmpty($answer)) { return $Default }
        if ($answer -ceq 'y' -or $answer -ceq 'yes') { return $true }
        if ($answer -ceq 'n' -or $answer -ceq 'no') { return $false }
        [Console]::Out.WriteLine('Please answer yes or no.')
    }
}

function Invoke-MachinePreSetup([string]$MachineName) {
    $lifecycle = Open-LifecycleLock $MachineName
    try {
        $list = Get-PodmanMachineList
        $null = Find-PodmanMachineConflict $MachineName $list
    } finally {
        $lifecycle.Stream.Dispose()
    }
    $saved = Read-MachineConfig
    $sameSaved = if ($null -ne $saved -and $saved.machine -ceq $MachineName) { $saved } else { $null }
    $defaultCa = if ($null -ne $sameSaved) { [bool]$sameSaved.import_native_ca } else { $false }
    $importCa = Read-HostYesNo 'Import Windows host CA certificates into the dedicated Podman machine?' $defaultCa

    $lifecycle = Open-LifecycleLock $MachineName
    try {
        $list = Get-PodmanMachineList
        $target = Find-PodmanMachineConflict $MachineName $list
        if ($null -eq $target) {
            [Console]::Out.WriteLine($script:Prefix + ': initializing dedicated rootless Podman machine ''' +
                $MachineName + ''' (WSL manages CPU, memory and drive mounts)')
            Initialize-PodmanMachine $MachineName $importCa
            Write-MachineConfig $MachineName $importCa
            return [pscustomobject]@{ Machine = $MachineName; ImportNativeCa = $importCa }
        }
        $info = Get-PodmanMachineInspect $MachineName
        if ($null -ne $info) {
            $rootfulProp = $info.PSObject.Properties['Rootful']
            if ($null -ne $rootfulProp -and $rootfulProp.Value -ne $false) {
                Exit-Entry ('Podman machine ''' + $MachineName + ''' must use rootless Podman')
            }
        }
        $prevCa = if ($null -ne $sameSaved) { [bool]$sameSaved.import_native_ca } else { $false }
        if ($importCa -ne $prevCa) {
            if (Test-OtherSessionLock $lifecycle.Folders.Sessions $null) {
                Exit-Entry ('another sandbox wrapper session is currently using Podman machine ''' + $MachineName +
                    '''; close active wrapper sessions before changing host CA import')
            }
            if ($target.Running) { Invoke-PodmanMachineStop $MachineName }
            Invoke-PodmanMachineCaUpdate $MachineName $importCa
            Write-MachineConfig $MachineName $importCa
        } elseif ($null -eq $sameSaved) {
            Write-MachineConfig $MachineName $importCa
        }
    } finally {
        $lifecycle.Stream.Dispose()
    }
    return [pscustomobject]@{ Machine = $MachineName; ImportNativeCa = $importCa }
}

function Test-PathOverlap([string]$Left, [string]$Right) {
    $compare = if ($onWindows) { [StringComparison]::OrdinalIgnoreCase } else { [StringComparison]::Ordinal }
    $sep = [IO.Path]::DirectorySeparatorChar
    $a = [IO.Path]::GetFullPath($Left).TrimEnd('\', '/')
    $b = [IO.Path]::GetFullPath($Right).TrimEnd('\', '/')
    return ([string]::Equals($a, $b, $compare) -or
        $a.StartsWith($b + $sep, $compare) -or
        $b.StartsWith($a + $sep, $compare))
}

function Assert-ProtectedWindowsHostPath([string]$LocationPath, [bool]$WorktreeScope) {
    $scope = $LocationPath
    if ($WorktreeScope) {
        $parent = [IO.Path]::GetDirectoryName($scope.TrimEnd('\', '/'))
        if (-not [string]::IsNullOrEmpty($parent)) { $scope = $parent }
    }
    foreach ($protected in @((Get-SandboxConfigRoot), (Get-SandboxStateRoot))) {
        if ([string]::IsNullOrEmpty($protected)) { continue }
        # Skip synthetic Windows-drive USERPROFILE values during Linux unit runs.
        if (-not $onWindows -and $protected -cmatch '^[A-Za-z]:\\') { continue }
        if (Test-PathOverlap $scope $protected) {
            Exit-Entry ('the workspace overlaps protected sandbox machine state (' + $protected +
                '); launch from a project directory outside it')
        }
    }
}
