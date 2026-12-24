# Logic tests of the shared Windows shim (launcher/windows/core.ps1) and the
# thin PowerShell entry. tools/powershell.sh runs them on PowerShell 7 in a
# container without network. Each case builds nothing on Windows: a fake
# wsl.exe first on PATH records every call with the variables WSLENV lists,
# and answers like WSL. The synthetic checkout uses the fixture profiles, and
# each case names the windows-launcher scenario it covers. Windows PowerShell
# 5.1 itself is checked on a Windows host with tools/windows-validate.ps1.
Set-StrictMode -Version 3
$ErrorActionPreference = 'Stop'

$source = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
# HULL_TEST_TMPDIR, as in the other shared tests: the fake wsl.exe must be executable.
$tempRoot = if ($env:HULL_TEST_TMPDIR) { $env:HULL_TEST_TMPDIR } else { [IO.Path]::GetTempPath() }
$work = Join-Path $tempRoot ('shim-tests-' + [guid]::NewGuid().ToString('N'))
$bin = Join-Path $work 'bin'
$binNoPodman = Join-Path $work 'bin-no-podman'
$script:Record = Join-Path $work 'record.txt'
$script:PodmanRecord = Join-Path $work 'podman-record.txt'
$script:PodmanState = Join-Path $work 'podman-state'
$project = Join-Path $work 'my project'
$WinEntry = 'C:\Work\checkout'
# Fixture values come from the fixture profiles, never as literals.
$agentProfile = [IO.File]::ReadAllText((Join-Path $source 'tests/fixtures/agent/profile.json')) | ConvertFrom-Json
$shellProfile = [IO.File]::ReadAllText((Join-Path $source 'tests/fixtures/shell-agent/profile.json')) | ConvertFrom-Json
$Name = $agentProfile.name
$Bootstrap = '.local/lib/' + $Name + '/current/launcher/windows/bootstrap.sh'
$Launch = @('-d', 'podman-hull', '-u', 'user', '--exec', '/bin/sh', '-c', ('cd && exec /bin/bash ' + $Bootstrap))

$fakeWsl = @'
#!/bin/sh
# Fake wsl.exe: records each call, then answers like WSL.
encode() { printf '%s' "$1" | base64 | tr -d '\n'; }
{
    printf 'call\n'
    for arg in "$@"; do printf 'arg %s\n' "$(encode "$arg")"; done
    printf 'wslenv %s\n' "$(encode "${WSLENV-}")"
    printf 'utf8 %s\n' "${WSL_UTF8-unset}"
    if [ -n "${WSLENV:-}" ]; then
        old_ifs=$IFS
        IFS=:
        for item in $WSLENV; do
            name=${item%%/*}
            if eval "[ -n \"\${$name+x}\" ]"; then
                eval "value=\${$name}"
                printf 'env %s %s\n' "$name" "$(encode "$value")"
            else
                printf 'unset %s\n' "$name"
            fi
        done
        IFS=$old_ifs
    fi
    printf 'end\n'
} >> "$FAKE_WSL_RECORD"
distros=${FAKE_WSL_DISTROS-}
if [ -z "$distros" ] && [ -f "${FAKE_PODMAN_STATE:-}/wsl-distros" ]; then
    distros=$(cat "$FAKE_PODMAN_STATE/wsl-distros")
fi
[ -n "$distros" ] || distros=podman-hull
if [ "$1" = -l ]; then
    list=$distros
    if [ "$2" = --running ]; then
        if [ -n "${FAKE_WSL_RUNNING+x}" ]; then
            list=$FAKE_WSL_RUNNING
        elif [ -f "${FAKE_PODMAN_STATE:-}/wsl-running" ]; then
            list=$(cat "$FAKE_PODMAN_STATE/wsl-running")
        fi
    fi
    for distro in $list; do
        [ "$distro" != none ] || continue
        if [ "${WSL_UTF8:-}" = 1 ] && [ -z "${FAKE_WSL_UTF16:-}" ]; then
            printf '%s\n' "$distro"
        else
            printf '%s\r\n' "$distro" | iconv -f UTF-8 -t UTF-16LE
        fi
    done
    exit 0
fi
case " $distros " in *" $2 "*) ;; *) echo 'Wsl/Service/WSL_E_DISTRO_NOT_FOUND' >&2; exit 255 ;; esac
case " ${FAKE_WSL_USERS-user} " in *" $4 "*) ;; *) echo 'Wsl/WSL_E_USER_NOT_FOUND' >&2; exit 255 ;; esac
shift 4
[ "$*" != '--exec /bin/true' ] || exit 0
case "$*" in
    '--exec /bin/sh -c cd && test -f '*) exit "${FAKE_WSL_INSTALLED:-0}" ;;
    '--exec /bin/sh -c test -d /run/user/'*) exit "${FAKE_WSL_RUNTIME:-0}" ;;
    '--cd '*' --exec python3 -I -B setup/common.py --manifest')
        # wsl.exe may warn on stderr, in UTF-16 when WSL_UTF8 is unset.
        [ -z "${FAKE_WSL_WARNING:-}" ] || printf 'wsl: warning\n' | iconv -f UTF-8 -t UTF-16LE >&2
        for item in ${FAKE_WSL_MANIFEST-}; do printf '%s\0' "$item"; done
        exit 0 ;;
esac
exit "${FAKE_WSL_EXIT:-0}"
'@

$fakePodman = @'
#!/bin/sh
# Fake podman.exe: records each call and simulates podman machine lifecycle.
encode() { printf '%s' "$1" | base64 | tr -d '\n'; }
{
    printf 'call\n'
    for arg in "$@"; do printf 'arg %s\n' "$(encode "$arg")"; done
    printf 'chost %s\n' "${CONTAINER_HOST-unset}"
    printf 'dhost %s\n' "${DOCKER_HOST-unset}"
    printf 'end\n'
} >> "$FAKE_PODMAN_RECORD"

state_dir=${FAKE_PODMAN_STATE:?}
mkdir -p "$state_dir"
distro_for() {
    if [ "$1" = podman-machine-default ]; then
        printf '%s' podman-machine-default
    else
        printf 'podman-%s' "$1"
    fi
}
read_file() { [ -f "$1" ] && cat "$1" || true; }
add_token() {
    cur=$(read_file "$1")
    case " $cur " in *" $2 "*) ;; *) printf '%s' "${cur:+$cur }$2" > "$1" ;; esac
}
del_token() {
    cur=$(read_file "$1")
    out=''
    for item in $cur; do
        [ "$item" = "$2" ] || out="${out:+$out }$item"
    done
    printf '%s' "$out" > "$1"
}

[ "$1" = machine ] || { echo "unexpected podman command: $*" >&2; exit 1; }
shift
sub=$1
shift
case "$sub" in
    list)
        machines=$(read_file "$state_dir/machines")
        running=$(read_file "$state_dir/running")
        first=1
        printf '['
        for m in $machines; do
            is_run=false
            case " $running " in *" $m "*) is_run=true ;; esac
            [ "$first" -eq 1 ] || printf ','
            first=0
            label=$m
            if [ "$m" = "${FAKE_PODMAN_DEFAULT_CONNECTION:-}" ]; then label="$m*"; fi
            printf '{"Name":"%s","Running":%s,"Starting":false,"VMType":"wsl"}' "$label" "$is_run"
        done
        if [ -n "${FAKE_PODMAN_CONFLICT:-}" ]; then
            [ "$first" -eq 1 ] || printf ','
            printf '{"Name":"%s*","Running":true,"Starting":false,"VMType":"wsl"}' "$FAKE_PODMAN_CONFLICT"
        fi
        printf ']\n'
        exit 0 ;;
    inspect)
        name=$1
        machines=$(read_file "$state_dir/machines")
        case " $machines " in *" $name "*) ;; *) echo "Error: $name: VM does not exist" >&2; exit 125 ;; esac
        running=$(read_file "$state_dir/running")
        vm_state=stopped
        case " $running " in *" $name "*) vm_state=running ;; esac
        rootful=${FAKE_PODMAN_ROOTFUL:-false}
        ruser=${FAKE_PODMAN_INSPECT_USER:-user}
        printf '[{"Name":"%s","Rootful":%s,"State":"%s","SSHConfig":{"RemoteUsername":"%s"}}]\n' \
            "$name" "$rootful" "$vm_state" "$ruser"
        exit 0 ;;
    init)
        import_ca=0
        name=''
        for arg in "$@"; do
            case "$arg" in
                --cpus|--memory|--disk-size|--volume|--rootful)
                    echo "forbidden WSL init flag: $arg" >&2; exit 1 ;;
                --import-native-ca)
                    if [ "${FAKE_PODMAN_NO_IMPORT_CA:-}" = 1 ]; then
                        echo "Error: unknown flag: --import-native-ca" >&2; exit 125
                    fi
                    import_ca=1 ;;
                -*) echo "unexpected flag: $arg" >&2; exit 1 ;;
                *) name=$arg ;;
            esac
        done
        add_token "$state_dir/machines" "$name"
        add_token "$state_dir/wsl-distros" "$(distro_for "$name")"
        printf '%s' "$import_ca" > "$state_dir/ca-$name"
        exit 0 ;;
    set)
        name=''
        for arg in "$@"; do
            case "$arg" in
                --import-native-ca=*)
                    if [ "${FAKE_PODMAN_NO_IMPORT_CA:-}" = 1 ]; then
                        echo "Error: unknown flag: --import-native-ca" >&2; exit 125
                    fi ;;
                -*) echo "unexpected set flag: $arg" >&2; exit 1 ;;
                *) name=$arg ;;
            esac
        done
        exit 0 ;;
    start)
        name=$1
        if [ -n "${FAKE_PODMAN_DEFAULT_CONNECTION:-}" ] && [ "$name" != "$FAKE_PODMAN_DEFAULT_CONNECTION" ]; then
            # The shim suite runs on Linux. A redirected pipe must reach EOF without a reply.
            if [ ! -p /dev/stdin ] || ! bash -c 'IFS= read -r -t 2 reply; [ "$?" -eq 1 ] && [ -z "$reply" ]'; then
                echo 'machine start inherited stdin or waited for a connection choice' >&2
                exit 125
            fi
        fi
        add_token "$state_dir/running" "$name"
        add_token "$state_dir/wsl-running" "$(distro_for "$name")"
        exit 0 ;;
    stop)
        name=$1
        del_token "$state_dir/running" "$name"
        del_token "$state_dir/wsl-running" "$(distro_for "$name")"
        exit 0 ;;
esac
echo "unexpected podman machine subcommand: $sub" >&2
exit 1
'@

$fakeUserPath = @'

# Test store instead of the registry (tests/windows/shim_tests.ps1).
function Read-UserPath {
    $value = ''
    if ([IO.File]::Exists($env:FIXTURE_USER_PATH_FILE)) { $value = [IO.File]::ReadAllText($env:FIXTURE_USER_PATH_FILE) }
    return [pscustomobject]@{ Value = $value; Kind = 'ExpandString' }
}
function Write-UserPath([string]$Value, $Kind) {
    [IO.File]::WriteAllText($env:FIXTURE_USER_PATH_FILE, $Value)
    [IO.File]::WriteAllText($env:FIXTURE_USER_PATH_FILE + '.kind', [string]$Kind)
    return $true
}
'@

# A synthetic checkout: the real entry and shim with a fixture profile.
function Build-Checkout([string]$Root, [string]$Fixture) {
    $profileFile = Join-Path $source ('tests/fixtures/' + $Fixture + '/profile.json')
    $fixtureProfile = [IO.File]::ReadAllText($profileFile) | ConvertFrom-Json
    $entries = @(Get-ChildItem -LiteralPath $source -Filter '*.ps1' -File)
    if ($entries.Count -ne 1) { throw 'expected exactly one PowerShell entry in the checkout root' }
    foreach ($part in @('launcher/windows', 'agent')) {
        [void](New-Item -ItemType Directory -Force -Path (Join-Path $Root $part))
    }
    Copy-Item -LiteralPath $entries[0].FullName -Destination (Join-Path $Root ($fixtureProfile.name + '.ps1'))
    Copy-Item -LiteralPath (Join-Path $source 'launcher/windows/core.ps1') -Destination (Join-Path $Root 'launcher/windows/core.ps1')
    Copy-Item -LiteralPath (Join-Path $source 'launcher/windows/machine.ps1') -Destination (Join-Path $Root 'launcher/windows/machine.ps1')
    Copy-Item -LiteralPath (Join-Path $source 'launcher/windows/install.ps1') -Destination (Join-Path $Root 'launcher/windows/install.ps1')
    # The real string functions, with a file instead of the registry.
    [IO.File]::WriteAllText((Join-Path $Root 'launcher/windows/user-path.ps1'),
        [IO.File]::ReadAllText((Join-Path $source 'launcher/windows/user-path.ps1')) + $fakeUserPath)
    Copy-Item -LiteralPath $profileFile -Destination (Join-Path $Root 'agent/profile.json')
    [IO.File]::WriteAllText((Join-Path $Root 'VERSION'), "1.0.0`n")
    foreach ($file in @($fixtureProfile.wrapper, 'launcher/core.sh', 'agent/launcher.sh', 'launcher/windows/enter.sh')) {
        [IO.File]::WriteAllText((Join-Path $Root $file), "#!/usr/bin/env bash`n:`n")
    }
    # The rendered help files of the checkout, with a marker per topic.
    [void](New-Item -ItemType Directory -Force -Path (Join-Path $Root 'help'))
    foreach ($topic in @('main', 'toolchain', 'mirror', 'acl', 'netlog', 'cache')) {
        [IO.File]::WriteAllText((Join-Path $Root ('help/' + $topic + '.txt')), ('HELP-' + $topic.ToUpperInvariant() + "`nsecond line`n"))
    }
    return (Join-Path $Root ($fixtureProfile.name + '.ps1'))
}

function ConvertFrom-Base64([string]$Value) {
    return [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Value))
}

function ConvertFrom-Payload([string]$Value) {
    $bytes = [Convert]::FromBase64String($Value)
    $items = New-Object System.Collections.Generic.List[string]
    $start = 0
    for ($i = 0; $i -lt $bytes.Length; $i++) {
        if ($bytes[$i] -eq 0) {
            $items.Add([Text.Encoding]::UTF8.GetString($bytes, $start, $i - $start))
            $start = $i + 1
        }
    }
    return , $items.ToArray()
}

function Get-Call {
    $calls = New-Object System.Collections.Generic.List[object]
    if (-not [IO.File]::Exists($script:Record)) { return , $calls.ToArray() }
    $current = $null
    foreach ($line in [IO.File]::ReadAllLines($script:Record)) {
        $parts = $line.Split(' ', 3)
        switch ($parts[0]) {
            'call' {
                $current = [pscustomobject]@{ Arguments = (New-Object System.Collections.Generic.List[string])
                    Env = @{}; Unset = (New-Object System.Collections.Generic.List[string]); WslEnv = ''; Utf8 = '' }
            }
            'arg' { $current.Arguments.Add((ConvertFrom-Base64 $parts[1])) }
            'wslenv' { $current.WslEnv = ConvertFrom-Base64 $parts[1] }
            'utf8' { $current.Utf8 = $parts[1] }
            'env' { $current.Env[$parts[1]] = ConvertFrom-Base64 $parts[2] }
            'unset' { $current.Unset.Add($parts[1]) }
            'end' { $calls.Add($current) }
        }
    }
    return , $calls.ToArray()
}

function Get-PodmanCall {
    $calls = New-Object System.Collections.Generic.List[object]
    if (-not [IO.File]::Exists($script:PodmanRecord)) { return , $calls.ToArray() }
    $current = $null
    foreach ($line in [IO.File]::ReadAllLines($script:PodmanRecord)) {
        $parts = $line.Split(' ', 3)
        switch ($parts[0]) {
            'call' {
                $current = [pscustomobject]@{ Arguments = (New-Object System.Collections.Generic.List[string])
                    ContainerHost = ''; DockerHost = '' }
            }
            'arg' { $current.Arguments.Add((ConvertFrom-Base64 $parts[1])) }
            'chost' { $current.ContainerHost = $parts[1] }
            'dhost' { $current.DockerHost = $parts[1] }
            'end' { $calls.Add($current) }
        }
    }
    return , $calls.ToArray()
}

# Runs a call of the entry or shim in this process, capturing the console.
function Invoke-Entry([scriptblock]$Call, [string]$InputText = "`n") {
    if ([IO.File]::Exists($script:Record)) { [IO.File]::Delete($script:Record) }
    if ([IO.File]::Exists($script:PodmanRecord)) { [IO.File]::Delete($script:PodmanRecord) }
    $out = New-Object System.IO.StringWriter
    $err = New-Object System.IO.StringWriter
    $inReader = New-Object System.IO.StringReader($InputText)
    $oldOut = [Console]::Out
    $oldErr = [Console]::Error
    $oldIn = [Console]::In
    [Console]::SetOut($out)
    [Console]::SetError($err)
    [Console]::SetIn($inReader)
    try {
        $null = & $Call
        $code = $LASTEXITCODE
    } finally {
        [Console]::SetOut($oldOut)
        [Console]::SetError($oldErr)
        [Console]::SetIn($oldIn)
        $inReader.Dispose()
    }
    return [pscustomobject]@{ Code = $code; Out = $out.ToString(); Err = $err.ToString()
        Calls = (Get-Call); PodmanCalls = (Get-PodmanCall) }
}

function Format-Value($Value) {
    return (ConvertTo-Json -InputObject $Value -Compress -Depth 4)
}

function Assert-Equal($Expected, $Actual, [string]$What) {
    if ((Format-Value $Expected) -cne (Format-Value $Actual)) {
        throw ($What + ': expected ' + (Format-Value $Expected) + ', got ' + (Format-Value $Actual))
    }
}

function Assert-True([bool]$Condition, [string]$What) {
    if (-not $Condition) { throw $What }
}

function Assert-Text([string]$Expected, [string]$Text, [string]$What) {
    if (-not $Text.Contains($Expected)) { throw ($What + ': ' + (Format-Value $Expected) + ' not in ' + (Format-Value $Text)) }
}

# A refused call: status 1, the message, and no wsl.exe call at all.
function Assert-Refused($Result, [string]$Message, [int]$Calls = 0) {
    Assert-Equal 1 $Result.Code 'status'
    Assert-Text $Message $Result.Err 'message'
    Assert-Equal $Calls $Result.Calls.Count 'wsl.exe calls'
}

function Get-LaunchCall($Result) {
    Assert-Equal 3 $Result.Calls.Count 'wsl.exe calls (distro list, running list, launch)'
    Assert-Equal @('-l', '-q') $Result.Calls[0].Arguments.ToArray() 'registered list call'
    Assert-Equal @('-l', '--running', '-q') $Result.Calls[1].Arguments.ToArray() 'running list call'
    return $Result.Calls[2]
}

function Get-Argument($Result) {
    $call = Get-LaunchCall $Result
    if (-not $call.Env.ContainsKey('WRAPPER_WINDOWS_ARGS')) { return , @() }
    return , (ConvertFrom-Payload $call.Env['WRAPPER_WINDOWS_ARGS'])
}

function Clear-Setting([string]$Name) {
    if (Test-Path -LiteralPath ('Env:' + $Name)) { Remove-Item -LiteralPath ('Env:' + $Name) }
}

function Write-FakeMachineState([string]$Machines, [string]$Running, [string]$WslDistros, [string]$WslRunning) {
    if ([IO.Directory]::Exists($script:PodmanState)) { [IO.Directory]::Delete($script:PodmanState, $true) }
    [void][IO.Directory]::CreateDirectory($script:PodmanState)
    [IO.File]::WriteAllText((Join-Path $script:PodmanState 'machines'), $Machines)
    [IO.File]::WriteAllText((Join-Path $script:PodmanState 'running'), $Running)
    [IO.File]::WriteAllText((Join-Path $script:PodmanState 'wsl-distros'), $WslDistros)
    [IO.File]::WriteAllText((Join-Path $script:PodmanState 'wsl-running'), $WslRunning)
}

function Initialize-Case {
    foreach ($key in @([Environment]::GetEnvironmentVariables().Keys)) {
        if ([string]$key -cmatch '^(FAKE_WSL_|FAKE_PODMAN_|FIXTURE_|WRAPPER_WINDOWS_|WRAPPER_HOST_|WSL)|^(GH_TOKEN|USERPROFILE|CONTAINER_HOST|DOCKER_HOST)$') {
            Clear-Setting ([string]$key)
        }
    }
    $env:PATH = $script:BasePath
    $env:FAKE_WSL_RECORD = $script:Record
    $env:FAKE_PODMAN_RECORD = $script:PodmanRecord
    $env:FAKE_PODMAN_STATE = $script:PodmanState
    Write-FakeMachineState 'hull' 'hull' 'podman-hull' 'podman-hull'
    [IO.File]::WriteAllText((Join-Path $script:Checkout 'VERSION'), "1.0.0`n")
    [IO.File]::WriteAllText((Join-Path $script:Checkout 'launcher/core.sh'), "#!/usr/bin/env bash`n:`n")
    # A fresh per-user folder, profile folder and user PATH for every case.
    $local = Join-Path $work 'local'
    if ([IO.Directory]::Exists($local)) { [IO.Directory]::Delete($local, $true) }
    $profileRoot = Join-Path $work 'profile'
    if ([IO.Directory]::Exists($profileRoot)) { [IO.Directory]::Delete($profileRoot, $true) }
    [void][IO.Directory]::CreateDirectory($profileRoot)
    $env:LOCALAPPDATA = $local
    $env:USERPROFILE = $profileRoot
    $env:FIXTURE_USER_PATH_FILE = Join-Path $work 'user-path.txt'
    foreach ($file in @($env:FIXTURE_USER_PATH_FILE, ($env:FIXTURE_USER_PATH_FILE + '.kind'))) {
        if ([IO.File]::Exists($file)) { [IO.File]::Delete($file) }
    }
    Set-Location -LiteralPath $project
}

# Installer helpers: the payload of the synthetic checkout and the installed copy.
$Payload = @($agentProfile.wrapper, 'VERSION', 'launcher/core.sh', 'agent/launcher.sh', 'launcher/windows/enter.sh', 'agent/profile.json',
    'help/main.txt', 'help/toolchain.txt', 'help/mirror.txt', 'help/acl.txt', 'help/netlog.txt', 'help/cache.txt')
function Get-Target { return (Join-Path (Join-Path $env:LOCALAPPDATA 'Programs') $Name) }
function Invoke-Install([string]$InputText = "`n") {
    $env:FAKE_WSL_MANIFEST = $Payload -join ' '
    return (Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-install') } $InputText)
}
function Get-InstallState { return ([IO.File]::ReadAllText((Join-Path (Get-Target) 'install.json')) | ConvertFrom-Json) }
# The stored value, followed by '|' and its kind once the installer wrote it.
function Get-UserPathFile {
    $value = ''
    if ([IO.File]::Exists($env:FIXTURE_USER_PATH_FILE)) { $value = [IO.File]::ReadAllText($env:FIXTURE_USER_PATH_FILE) }
    if ([IO.File]::Exists($env:FIXTURE_USER_PATH_FILE + '.kind')) {
        $value += '|' + [IO.File]::ReadAllText($env:FIXTURE_USER_PATH_FILE + '.kind')
    }
    return $value
}

$script:Results = New-Object System.Collections.Generic.List[string]
$script:Failures = 0
function Test-Case([string]$Scenario, [scriptblock]$Body) {
    Initialize-Case
    try {
        & $Body
        $script:Results.Add('PASS ' + $Scenario)
    } catch {
        $script:Failures++
        $script:Results.Add('FAIL ' + $Scenario + ': ' + $_.Exception.Message)
    }
}

[void](New-Item -ItemType Directory -Force -Path $bin, $binNoPodman, $project)
$fakePath = Join-Path $bin 'wsl.exe'
[IO.File]::WriteAllText($fakePath, $fakeWsl)
& chmod 700 $fakePath
$fakeNoPodmanWsl = Join-Path $binNoPodman 'wsl.exe'
[IO.File]::WriteAllText($fakeNoPodmanWsl, $fakeWsl)
& chmod 700 $fakeNoPodmanWsl
$fakePodmanPath = Join-Path $bin 'podman.exe'
[IO.File]::WriteAllText($fakePodmanPath, $fakePodman)
& chmod 700 $fakePodmanPath
$script:OrigPath = $env:PATH
$script:BasePath = $bin + [IO.Path]::PathSeparator + $script:OrigPath
$script:NoPodmanPath = $binNoPodman + [IO.Path]::PathSeparator + $script:OrigPath
$env:PATH = $script:BasePath
$script:Checkout = Join-Path $work 'checkout'
$Entry = Build-Checkout $script:Checkout 'agent'
$Core = Join-Path $script:Checkout 'launcher/windows/core.ps1'
$shellCheckout = Join-Path $work 'shell-checkout'
$ShellEntry = Build-Checkout $shellCheckout 'shell-agent'
$e = [string][char]0x00E8
$emoji = [char]::ConvertFromUtf32(0x1F600)
$location = Get-Location

try {
    Test-Case 'Ordinary launches / Release bootstrap only; Default machine' {
        $env:CONTAINER_HOST = 'ssh://unrelated'
        $env:DOCKER_HOST = 'tcp://unrelated'
        $r = Invoke-Entry { & $Entry -c true }
        Assert-Equal 0 $r.Code ('status: ' + $r.Err)
        $call = Get-LaunchCall $r
        Assert-Equal '1' $r.Calls[0].Utf8 'WSL_UTF8 for the list'
        Assert-Equal $Launch $call.Arguments.ToArray() 'launch call'
        Assert-Equal 'unset' $call.Utf8 'WSL_UTF8 for the launch'
        Assert-Equal $project $call.Env['WRAPPER_WINDOWS_CWD'] 'working directory'
        Assert-Equal $script:Checkout $call.Env['WRAPPER_WINDOWS_ENTRY'] 'entry directory'
        Assert-Equal @('-c', 'true') (Get-Argument $r) 'arguments'
        Assert-True (-not $call.WslEnv.Contains('WRAPPER_WINDOWS_SETUP')) 'no setup marker for a launch'
        Assert-True ($r.PodmanCalls.Count -ge 2) 'podman list/inspect/stop ran'
        Assert-Equal 'unset' $r.PodmanCalls[0].ContainerHost 'CONTAINER_HOST stripped from podman probe'
        Assert-Equal 'unset' $r.PodmanCalls[0].DockerHost 'DOCKER_HOST stripped from podman probe'
        Assert-Equal @('machine', 'stop', 'hull') $r.PodmanCalls[$r.PodmanCalls.Count - 1].Arguments.ToArray() 'last session stops machine'
    }
    Test-Case 'Machine distribution and user selection / Default machine (older WSL writes UTF-16)' {
        $env:FAKE_WSL_UTF16 = '1'
        $r = Invoke-Entry { & $Entry }
        Assert-Equal 0 $r.Code 'status'
        Assert-Equal $Launch (Get-LaunchCall $r).Arguments.ToArray() 'launch call'
    }
    Test-Case 'Machine distribution and user selection / Other distribution and user' {
        Write-FakeMachineState 'other-machine' 'other-machine' 'Ubuntu other-machine' 'Ubuntu other-machine'
        $env:FIXTURE_AGENT_WSL_DISTRO = 'other-machine'
        $env:FIXTURE_AGENT_WSL_USER = 'dev'
        $env:FAKE_WSL_USERS = 'dev'
        $r = Invoke-Entry { & $Entry }
        Assert-Equal 0 $r.Code ('status: ' + $r.Err)
        Assert-Equal @('-d', 'other-machine', '-u', 'dev') (Get-LaunchCall $r).Arguments.GetRange(0, 4).ToArray() 'selection'
        Assert-True (-not ((Get-LaunchCall $r).WslEnv -match 'WSL_DISTRO')) '<P>_WSL_* is not forwarded'
    }
    Test-Case 'Machine distribution and user selection / Invalid name' {
        $env:FIXTURE_AGENT_WINDOWS_MACHINE = 'bad name'
        Assert-Refused (Invoke-Entry { & $Entry }) 'FIXTURE_AGENT_WINDOWS_MACHINE must start with a letter or digit, contain only letters'
        Clear-Setting 'FIXTURE_AGENT_WINDOWS_MACHINE'
        $env:FIXTURE_AGENT_WSL_DISTRO = 'bad name'
        Assert-Refused (Invoke-Entry { & $Entry }) 'FIXTURE_AGENT_WSL_DISTRO must start with a letter or digit, contain only letters'
        $env:FIXTURE_AGENT_WSL_DISTRO = 'podman-hull'
        $env:FIXTURE_AGENT_WSL_USER = 'us"er'
        Assert-Refused (Invoke-Entry { & $Entry }) 'FIXTURE_AGENT_WSL_USER must start with a letter or digit, contain only letters'
    }
    Test-Case 'Machine distribution and user selection / Missing distribution' {
        Write-FakeMachineState '' '' 'Ubuntu' 'Ubuntu'
        $r = Invoke-Entry { & $Entry -c true }
        Assert-Refused $r 'Podman machine ''hull'' does not exist' 0
        Assert-Text '--hull-setup' $r.Err 'setup guidance'
        Assert-True (-not (@($r.PodmanCalls | Where-Object { $_.Arguments[1] -ceq 'init' }).Count -gt 0)) 'ordinary launch never runs init'
    }
    Test-Case 'Machine distribution and user selection / Missing podman executable' {
        $env:PATH = $script:NoPodmanPath
        Assert-Refused (Invoke-Entry { & $Entry -c true }) 'podman.exe was not found on PATH' 0
        Assert-Refused (Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-setup') }) 'podman.exe was not found on PATH' 0
        $r = Invoke-Install
        Assert-Refused $r 'podman.exe was not found on PATH' 0
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'nothing copied without podman.exe'
    }
    Test-Case 'Machine distribution and user selection / Missing user' {
        $env:FIXTURE_AGENT_WSL_USER = 'nobody'
        $r = Invoke-Entry { & $Entry -c true }
        Assert-Refused $r 'the user ''nobody'' does not exist in the WSL distribution ''podman-hull''' 4
        Assert-Equal @('-d', 'podman-hull', '-u', 'nobody', '--exec', '/bin/true') $r.Calls[3].Arguments.ToArray() 'user probe'
    }
    Test-Case 'Exit status, terminal and interruption / Exit status (255 from the session)' {
        $env:FAKE_WSL_EXIT = '255'
        $r = Invoke-Entry { & $Entry -c 'exit 255' }
        Assert-Equal 255 $r.Code 'status'
        Assert-Equal 4 $r.Calls.Count 'user probe after 255'
    }
    Test-Case 'Installation location and missing installation / Custom installation directory' {
        $env:FIXTURE_AGENT_WSL_INSTALLATION = '/home/user/sandbox'
        $r = Invoke-Entry { & $Entry }
        Assert-Text 'readlink -f -- /home/user/sandbox' (Get-LaunchCall $r).Arguments[7] 'native path check'
        Assert-Text 'exec /bin/bash /home/user/sandbox/current/launcher/windows/bootstrap.sh' (Get-LaunchCall $r).Arguments[7] 'bootstrap'
        $env:FIXTURE_AGENT_WSL_INSTALLATION = 'home/user/sandbox'
        Assert-Refused (Invoke-Entry { & $Entry }) 'FIXTURE_AGENT_WSL_INSTALLATION must be a native Linux absolute distribution path'
    }
    Test-Case 'Installation location and missing installation / Machine reset' {
        $env:FAKE_WSL_EXIT = '127'
        $env:FAKE_WSL_INSTALLED = '1'
        $r = Invoke-Entry { & $Entry }
        Assert-Refused $r ('run .\' + $Name + '.ps1 --hull-setup') 4
        Assert-Equal @('-d', 'podman-hull', '-u', 'user', '--exec', '/bin/sh', '-c', ('cd && test -f ' + $Bootstrap)) $r.Calls[3].Arguments.ToArray() 'installation probe'
        $env:FAKE_WSL_INSTALLED = '0'
        Assert-Equal 127 (Invoke-Entry { & $Entry }).Code '127 from the session'
    }
    Test-Case 'Arguments reach the session unchanged / Quotes and empty values' {
        $r = Invoke-Entry { & $Entry -c 'printf "<%s>" "$@"' x '' 'a "b" c\' '\\server\x' ('tab' + "`t" + 'nl' + "`n" + 'end') }
        Assert-Equal @('-c', 'printf "<%s>" "$@"', 'x', '', 'a "b" c\', '\\server\x', ('tab' + "`t" + 'nl' + "`n" + 'end')) (Get-Argument $r) 'arguments'
        Assert-True (-not ($r.Calls[2].Arguments -contains 'x')) 'no argument value on the wsl.exe command line'
    }
    Test-Case 'Arguments reach the session unchanged / Non-ASCII argument' {
        Assert-Equal @(($e + $emoji)) (Get-Argument (Invoke-Entry { & $Entry ($e + $emoji) })) 'arguments'
    }
    Test-Case 'Arguments reach the session unchanged / No arguments and one empty argument differ' {
        $r = Invoke-Entry { & $Entry }
        Assert-True (-not ((Get-LaunchCall $r).WslEnv -match 'WRAPPER_WINDOWS_ARGS')) 'no transport variable without arguments'
        Assert-Equal @('') (Get-Argument (Invoke-Entry { & $Entry '' })) 'one empty argument'
    }
    Test-Case 'Arguments reach the session unchanged / PowerShell binding of --, numbers and -x:y' {
        Assert-Equal @('x') (Get-Argument (Invoke-Entry { & $Entry -- x })) 'bare -- is consumed by PowerShell'
        Assert-Equal @('--', 'x', '5', '-x:', 'y') (Get-Argument (Invoke-Entry { & $Entry '--' x 5 -x:y })) 'quoted --, number, -x:y'
    }
    Test-Case 'Arguments reach the session unchanged / Oversized arguments' {
        Assert-Equal 1 (Get-Argument (Invoke-Entry { & $Entry ('a' * 24572) })).Count 'largest accepted argument'
        Assert-Refused (Invoke-Entry { & $Entry ('a' * 24573) }) 'more than the 32766'
    }
    Test-Case 'Arguments reach the session unchanged / Host data commands' {
        foreach ($arguments in @(@('--hull-mirror', 'list'), @('--hull-acl', 'add', 'github.com/octo-org/docs-site'),
                @('--hull-acl', 'add', '--tunnel', 'github.com'),
                @('--hull-acl', 'remove', '4985b2a3'), @('--hull-netlog', '--follow'),
                @('--hull-netlog', '--session', '2', '--json'), @('--hull-netlog', '--denied', '--json'),
                @('--hull-cache', 'list', '--json'),
                @('--hull-cache', 'prune', '--project', '--dry-run'))) {
            Assert-Equal $arguments (Get-Argument (Invoke-Entry { & $Entry @arguments })) ('arguments ' + $arguments[0])
        }
    }
    Test-Case 'Arguments reach the session unchanged / Unquoted comma' {
        Assert-Refused (Invoke-Entry { & $Entry -c true a,b }) 'argument 3 is a list'
    }
    Test-Case 'Environment forwarded by name / Launch settings from PowerShell; Listed variable; Name reserved; Unrelated variable' {
        $env:FIXTURE_AGENT_MEMORY_LIMIT = '2g'
        $env:FIXTURE_AGENT_YOLO = '1'
        $env:FIXTURE_AGENT_ENGINE = '0'
        $env:FIXTURE_CONFIG_DIR = '/home/user/.fixture'
        $env:FIXTURE_AGENT_WSL_USER = 'user'
        $env:FIXTURE_AGENT_WINDOWS_MACHINE = 'hull'
        $env:FIXTURE_AGENT_ENV_VARS = 'GH_TOKEN PATH  LD_PRELOAD PATH bad-name'
        $env:GH_TOKEN = 'secret'
        $env:USERPROFILE = 'C:\Users\me'
        $env:WSLENV = 'USERPROFILE/p'
        $r = Invoke-Entry { & $Entry }
        $call = Get-LaunchCall $r
        foreach ($pair in @(@('FIXTURE_AGENT_MEMORY_LIMIT', '2g'), @('FIXTURE_AGENT_YOLO', '1'),
                @('FIXTURE_AGENT_ENGINE', '0'),
                @('FIXTURE_CONFIG_DIR', '/home/user/.fixture'), @('GH_TOKEN', 'secret'),
                @('FIXTURE_AGENT_ENV_VARS', 'GH_TOKEN PATH  LD_PRELOAD PATH bad-name'))) {
            Assert-Equal $pair[1] $call.Env[$pair[0]] $pair[0]
        }
        foreach ($name in @('PATH', 'LD_PRELOAD', 'USERPROFILE', 'FIXTURE_AGENT_WSL_USER',
                'FIXTURE_AGENT_WINDOWS_MACHINE', 'bad-name')) {
            Assert-True (-not (($call.WslEnv -split ':') -contains ($name + '/u'))) ($name + ' is not forwarded')
        }
        Assert-True (-not $call.WslEnv.Contains('/p')) 'the user WSLENV is replaced'
        Assert-Equal 1 ([regex]::Matches($r.Err, 'PATH is not forwarded')).Count 'one notice for PATH'
        Assert-Text 'LD_PRELOAD is not forwarded' $r.Err 'notice for LD_PRELOAD'
    }
    Test-Case 'Environment forwarded by name / Name that would split WSLENV' {
        [Environment]::SetEnvironmentVariable('FIXTURE_AGENT_X:BASH_ENV/u', '/tmp/x')
        try {
            $r = Invoke-Entry { & $Entry }
            $call = Get-LaunchCall $r
            Assert-True (-not $call.WslEnv.Contains('BASH_ENV')) 'no BASH_ENV in WSLENV'
            Assert-Text 'FIXTURE_AGENT_X:BASH_ENV/u is not forwarded: not a valid variable name' $r.Err 'notice'
        } finally {
            [Environment]::SetEnvironmentVariable('FIXTURE_AGENT_X:BASH_ENV/u', $null)
        }
    }
    Test-Case 'Environment forwarded by name / Credential variable of an authentication method; Credential variable not set' {
        $env:FIXTURE_API_KEY = 'key value'
        $env:WSLENV = 'USERPROFILE/p'
        $r = Invoke-Entry { & $Entry -c true }
        $call = Get-LaunchCall $r
        Assert-True (($call.WslEnv -split ':') -contains 'FIXTURE_API_KEY/u') 'FIXTURE_API_KEY in WSLENV'
        Assert-Equal 'key value' $call.Env['FIXTURE_API_KEY'] 'FIXTURE_API_KEY value'
        Assert-Equal 'USERPROFILE/p' $env:WSLENV 'WSLENV restored'
        Assert-Equal 'key value' $env:FIXTURE_API_KEY 'PowerShell value kept'
        foreach ($value in @($null, '')) {
            [Environment]::SetEnvironmentVariable('FIXTURE_API_KEY', $value)
            $call = Get-LaunchCall (Invoke-Entry { & $Entry -c true })
            Assert-True (-not $call.WslEnv.Contains('FIXTURE_API_KEY')) ('key ' + (Format-Value $value) + ' is not forwarded')
        }
        $env:FIXTURE_API_KEY = 'key value'
        $call = Get-LaunchCall (Invoke-Entry { & $ShellEntry -c true })
        Assert-True (-not $call.WslEnv.Contains('FIXTURE_API_KEY')) 'a profile without methods forwards no key'
        $shellCore = Join-Path $shellCheckout 'launcher/windows/core.ps1'
        $r = Invoke-Entry { & $shellCore -EntryDirectory $WinEntry -Arguments @('--hull-help') }
        Assert-Equal 0 $r.Code ('help status: ' + $r.Err)
        Assert-Text 'Windows entry (fixture-shell.ps1' $r.Out 'shell Windows part'
        Assert-Text 'HELP-MAIN' $r.Out 'common help after the Windows part'
        Assert-True (-not $r.Out.Contains('Authentication keys')) 'no key line in the help of a profile without methods'
    }
    Test-Case 'Environment forwarded by name / Windows path in the configuration-directory variable' {
        $env:FIXTURE_CONFIG_DIR = 'C:\Users\me\.fixture'
        $r = Invoke-Entry { & $Entry }
        $call = Get-LaunchCall $r
        Assert-True (-not (($call.WslEnv -split ':') -contains 'FIXTURE_CONFIG_DIR/u')) 'Windows path not forwarded'
        Assert-Text 'FIXTURE_CONFIG_DIR is not forwarded: C:\Users\me\.fixture is not a path in the distribution' $r.Err 'notice'
    }
    Test-Case 'Empty Windows variables count as unset / Empty value in PowerShell 7' {
        [Environment]::SetEnvironmentVariable('FIXTURE_AGENT_MEMORY_LIMIT', '')
        $call = Get-LaunchCall (Invoke-Entry { & $Entry })
        Assert-True (-not $call.WslEnv.Contains('FIXTURE_AGENT_MEMORY_LIMIT')) 'empty value is not forwarded'
    }
    Test-Case 'Environment forwarded by name / Session environment restored' {
        $env:WSLENV = 'USERPROFILE/p'
        $env:WRAPPER_WINDOWS_CWD = 'previous'
        foreach ($status in @('0', '7')) {
            $env:FAKE_WSL_EXIT = $status
            $r = Invoke-Entry { & $Entry -c true }
            Assert-Equal ([int]$status) $r.Code 'status'
            Assert-Equal 'USERPROFILE/p' $env:WSLENV 'WSLENV'
            Assert-Equal 'previous' $env:WRAPPER_WINDOWS_CWD 'WRAPPER_WINDOWS_CWD'
            foreach ($name in @('WRAPPER_WINDOWS_ARGS', 'WRAPPER_WINDOWS_ENTRY', 'WSL_UTF8')) {
                Assert-True (-not (Test-Path -LiteralPath ('Env:' + $name))) ($name + ' stays absent')
            }
        }
    }
    Test-Case 'Windows working directory translation / Drive path with spaces (raw location passed on)' {
        Assert-Equal $project (Get-LaunchCall (Invoke-Entry { & $Entry })).Env['WRAPPER_WINDOWS_CWD'] 'raw location'
    }
    Test-Case 'Windows working directory translation / Registry location' {
        Set-Location -LiteralPath 'Env:'
        Assert-Refused (Invoke-Entry { & $Entry }) 'is not a file system path'
    }
    Test-Case 'Network modes from setup, without delegation / Offline session; Provider session' {
        foreach ($mode in @('offline', 'provider')) {
            $env:FIXTURE_AGENT_NETWORK = $mode
            $call = Get-LaunchCall (Invoke-Entry { & $Entry })
            Assert-Equal $mode $call.Env['FIXTURE_AGENT_NETWORK'] ('forwarded ' + $mode)
            Assert-Text 'FIXTURE_AGENT_NETWORK/u' $call.WslEnv ('WSLENV names ' + $mode)
        }
    }
    Test-Case 'Network modes from setup, without delegation / Qualification' {
        Assert-Equal @('--hull-qualify') (Get-Argument (Invoke-Entry { & $Entry --hull-qualify })) 'arguments'
    }
    Test-Case 'Network modes from setup, without delegation / Delegation requested' {
        $env:FIXTURE_AGENT_PODMAN = '1'
        Assert-Refused (Invoke-Entry { & $Entry }) 'FIXTURE_AGENT_PODMAN=1: host Podman delegation was removed; add the images your tests need with --hull-toolchain add'
        $env:FIXTURE_AGENT_NETWORK = 'offline'
        Assert-Refused (Invoke-Entry { & $Entry --hull-qualify }) 'FIXTURE_AGENT_PODMAN=1: host Podman delegation was removed'
    }
    Test-Case 'Network modes from setup, without delegation / Mode from setup; explicit unrestricted' {
        $env:FIXTURE_AGENT_PODMAN = '0'
        Assert-Equal 0 (Invoke-Entry { & $Entry }).Code 'delegation disabled'
        $env:FIXTURE_AGENT_NETWORK = 'unrestricted'
        Assert-Equal 'unrestricted' (Get-LaunchCall (Invoke-Entry { & $Entry })).Env['FIXTURE_AGENT_NETWORK'] 'forwarded mode'
    }
    Test-Case 'Pipeline input refused, redirected input unchanged / Pipeline input' {
        Assert-Refused (Invoke-Entry { 'text' | & $Entry -c cat }) 'pipeline input is unsupported'
        $entryFile = Join-Path $script:Checkout ($Name + '.ps1')
        foreach ($line in @(@('pwsh', '-File', (Join-Path $work 'other.ps1')), @('powershell.exe', '-Command', '& x', '-File', $entryFile),
                @('powershell.exe', '-co', '& x', '-File', $entryFile), @('powershell.exe', '-E', 'eAA=', '-File', $entryFile))) {
            Assert-Refused (Invoke-Entry { & $Core -EntryDirectory $script:Checkout -Arguments @('-c', 'cat') -PipelineInput -CommandLine $line }) 'pipeline input is unsupported'
        }
    }
    Test-Case 'Pipeline input refused, redirected input unchanged / Redirected input (Windows PowerShell 5.1 -File)' {
        # 5.1 reports stdin redirected to powershell -File <entry> as pipeline input; no pipeline can feed that script.
        $line = @('powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-fil', (Join-Path $script:Checkout ($Name + '.ps1')).ToUpperInvariant(), '-c', 'cat')
        $r = Invoke-Entry { & $Core -EntryDirectory $script:Checkout -Arguments @('-c', 'cat') -PipelineInput -CommandLine $line }
        if ([Console]::IsInputRedirected) {
            Assert-Equal 0 $r.Code 'status'
            Assert-Equal @('-c', 'cat') (Get-Argument $r) 'arguments'
        } else {
            Assert-Refused $r 'pipeline input is unsupported'
        }
    }
    Test-Case 'Exit status, terminal and interruption / Exit status' {
        $env:FAKE_WSL_EXIT = '7'
        Assert-Equal 7 (Invoke-Entry { & $Entry -c 'exit 7' }).Code 'status'
    }
    Test-Case 'Windows entry help / Help with a machine (precedence over every other argument)' {
        $env:FIXTURE_AGENT_NETWORK = 'offline'
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('x', @('a', 'b'), '--hull-help') -PipelineInput }
        Assert-Equal 0 $r.Code 'status'
        foreach ($text in @('FIXTURE_AGENT_WINDOWS_MACHINE', 'FIXTURE_AGENT_WSL_DISTRO', 'FIXTURE_AGENT_WSL_USER',
                'FIXTURE_AGENT_WSL_INSTALLATION',
                'FIXTURE_AGENT_NETWORK           unrestricted, offline, mirror or provider (default: the mode setup saved)',
                'Host Podman delegation was removed: FIXTURE_AGENT_PODMAN=1 is refused.', 'pipeline input', '--hull-install', '--hull-uninstall',
                'Authentication keys forwarded when set: FIXTURE_API_KEY.')) {
            Assert-Text $text $r.Out 'Windows part'
        }
        Assert-True ($r.Out.EndsWith("`nHELP-MAIN`nsecond line`n")) 'the common help follows the Windows part unchanged'
        Assert-Equal 0 (@($r.Calls)).Count 'help runs no wsl.exe'
        Assert-Equal 0 (@($r.PodmanCalls)).Count 'help runs no podman.exe'
    }
    Test-Case 'Windows entry help / Same output with the machine running, stopped, missing and Podman absent' {
        $outputs = New-Object 'System.Collections.Generic.List[string]'
        foreach ($state in @(@('hull', 'hull', 'podman-hull', 'podman-hull'), @('hull', '', 'podman-hull', ''),
                @('', '', '', ''), @('', '', 'Ubuntu', 'Ubuntu'))) {
            Write-FakeMachineState $state[0] $state[1] $state[2] $state[3]
            $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-help') }
            Assert-Equal 0 $r.Code 'status'
            Assert-Equal 0 (@($r.Calls)).Count 'help runs no wsl.exe'
            Assert-Equal 0 (@($r.PodmanCalls)).Count 'help runs no podman.exe'
            $outputs.Add($r.Out)
        }
        $env:PATH = $script:NoPodmanPath
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-help') }
        Assert-Equal 0 $r.Code 'status without podman.exe'
        $outputs.Add($r.Out)
        foreach ($text in $outputs) {
            Assert-Equal $outputs[0] $text 'help is the same in every machine state'
        }
        Assert-Text 'FIXTURE_AGENT_WINDOWS_MACHINE' $outputs[0] 'Windows part'
        Assert-Text '--hull-advanced-setup' $outputs[0] 'advanced setup'
        Assert-True (-not $outputs[0].Contains('is stopped')) 'help reports no machine state'
    }
    Test-Case 'Windows entry help / Management command help is local' {
        Write-FakeMachineState 'hull' '' 'podman-hull' ''
        foreach ($topic in @('toolchain', 'mirror', 'acl', 'netlog', 'cache')) {
            foreach ($form in @('help', '--help')) {
                $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @(('--hull-' + $topic), $form) }
                Assert-Equal 0 $r.Code ($topic + ' ' + $form + ' status')
                Assert-Equal ('HELP-' + $topic.ToUpperInvariant() + "`nsecond line`n") $r.Out ($topic + ' ' + $form + ' output')
                Assert-Equal 0 (@($r.Calls)).Count 'topic help runs no wsl.exe'
                Assert-Equal 0 (@($r.PodmanCalls)).Count 'topic help runs no podman.exe'
            }
        }
        $env:PATH = $script:NoPodmanPath
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-toolchain', 'help') }
        Assert-Equal 0 $r.Code 'status without podman.exe'
        Assert-Text 'HELP-TOOLCHAIN' $r.Out 'help without podman.exe'
    }
    Test-Case 'Windows entry help / Help forms with other arguments are ordinary invocations' {
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-mirror', 'help', 'npm') }
        Assert-True (-not $r.Out.Contains('HELP-MIRROR')) 'no local help for extra arguments'
        Assert-True ((@($r.Calls).Count + @($r.PodmanCalls).Count) -gt 0) 'the invocation takes the machine path'
    }
    Test-Case 'Windows entry help / A missing help file stops the entry' {
        [IO.File]::Delete((Join-Path $script:Checkout 'help/acl.txt'))
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-acl', 'help') }
        Assert-Equal 1 $r.Code 'status'
        Assert-Text 'help file missing:' $r.Err 'message'
        Assert-Text 'reinstall or run setup' $r.Err 'guidance'
        [IO.File]::WriteAllText((Join-Path $script:Checkout 'help/acl.txt'), "HELP-ACL`nsecond line`n")
    }
    Test-Case 'Windows entry version / Prints product version without WSL or Podman' {
        $env:PATH = $script:NoPodmanPath
        $r = Invoke-Entry { & $Entry --hull-version }
        Assert-Equal 0 $r.Code ('version status: ' + $r.Err)
        Assert-Equal ($Name + ' 1.0.0') $r.Out.Trim() 'checkout version output'
        Assert-Equal 0 $r.Calls.Count 'no wsl.exe calls for --hull-version'
        Assert-Equal 0 (@($r.PodmanCalls)).Count 'no podman.exe calls for --hull-version'
        $env:PATH = $script:BasePath
        Assert-Equal 0 (Invoke-Install).Code 'install with VERSION'
        $installedEntry = Join-Path (Get-Target) ($Name + '.ps1')
        $r2 = Invoke-Entry { & $installedEntry --hull-version }
        Assert-Equal 0 $r2.Code ('installed version status: ' + $r2.Err)
        Assert-Equal ($Name + ' 1.0.0') $r2.Out.Trim() 'installed version output'
        Assert-Equal 0 $r2.Calls.Count 'no wsl.exe calls for installed --hull-version'
        Assert-Equal 0 $r2.PodmanCalls.Count 'no podman.exe calls for installed --hull-version'
    }
    Test-Case 'Windows entry version / Fails closed when VERSION is missing or malformed' {
        $versionFile = Join-Path $script:Checkout 'VERSION'
        [IO.File]::Delete($versionFile)
        $rMissing = Invoke-Entry { & $Entry --hull-version }
        Assert-Refused $rMissing 'missing or unreadable VERSION file' 0
        Assert-Equal 0 $rMissing.PodmanCalls.Count 'no podman.exe calls on missing VERSION'
        [IO.File]::WriteAllText($versionFile, "1.0.0`r`n")
        Assert-Refused (Invoke-Entry { & $Entry --hull-version }) 'LF line endings' 0
        [IO.File]::WriteAllText($versionFile, "1.0.0`n2.0.0`n")
        Assert-Refused (Invoke-Entry { & $Entry --hull-version }) 'single semantic version line' 0
        [IO.File]::WriteAllText($versionFile, "invalid`n")
        Assert-Refused (Invoke-Entry { & $Entry --hull-version }) 'single semantic version line' 0
    }
    Test-Case 'Machine started by Podman / Stopped machine auto-starts and stops on exit' {
        Write-FakeMachineState 'hull' '' 'podman-hull' ''
        $r = Invoke-Entry { & $Entry -c true }
        Assert-Equal 0 $r.Code ('status: ' + $r.Err)
        Assert-True ((@($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine start hull' })).Count -eq 1) 'started stopped machine'
        Assert-True ((@($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine stop hull' })).Count -eq 1) 'stopped machine on exit'
    }
    Test-Case 'Shared Windows machine start and stop / Terminal launch with a different default Podman connection' {
        $env:FAKE_PODMAN_DEFAULT_CONNECTION = 'podman-machine-default'
        foreach ($option in @('', '--hull-setup', '--hull-advanced-setup', '--hull-install')) {
            Write-FakeMachineState 'podman-machine-default hull' '' 'podman-machine-default podman-hull' ''
            if ($option -eq '') {
                $r = Invoke-Entry { & $Entry -c true }
                $null = Get-LaunchCall $r
            } elseif ($option -eq '--hull-install') {
                $r = Invoke-Install "yes`n"
            } else {
                $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @($option) } "yes`n"
            }
            Assert-Equal 0 $r.Code ('status for ' + $option + ': ' + $r.Err)
            $starts = @($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine start hull' })
            Assert-Equal 1 $starts.Count ('dedicated machine starts for ' + $option)
            if ($option) {
                Assert-Equal '1' $r.Calls[-1].Env['WRAPPER_HOST_CA_TRUST'] ('host questionnaire input for ' + $option)
            }
        }
    }
    Test-Case 'Machine started by Podman / Another Podman Machine is running' {
        $env:FAKE_PODMAN_CONFLICT = 'podman-machine-default'
        $r = Invoke-Entry { & $Entry -c true }
        Assert-Refused $r 'another Podman machine (''podman-machine-default'') is currently running' 0
        Assert-Text 'podman machine stop podman-machine-default' $r.Err 'stop guidance'
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-setup') }
        Assert-Refused $r 'another Podman machine (''podman-machine-default'') is currently running' 0
        $r = Invoke-Install
        Assert-Refused $r 'another Podman machine (''podman-machine-default'') is currently running' 0
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'nothing copied when another machine is running'
        Assert-Equal 0 (@($r.PodmanCalls | Where-Object { $_.Arguments[1] -ceq 'stop' })).Count 'conflicting machine not stopped'
    }
    Test-Case 'Shared Windows machine start and stop across sessions / Concurrent sessions and stale lock cleanup' {
        $sessionsDir = Join-Path (Join-Path (Join-Path (Join-Path $env:LOCALAPPDATA 'hull') 'machines') 'hull') 'sessions'
        [void][IO.Directory]::CreateDirectory($sessionsDir)
        $otherLock = Join-Path $sessionsDir 'other-session.lock'
        $held = New-Object IO.FileStream($otherLock, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::ReadWrite)
        try {
            $r = Invoke-Entry { & $Entry -c true }
            Assert-Equal 0 $r.Code ('status: ' + $r.Err)
            Assert-Equal 0 (@($r.PodmanCalls | Where-Object { $_.Arguments[1] -ceq 'stop' })).Count 'keeps machine running while sibling holds lock'
        } finally {
            $held.Dispose()
        }
        # Stale unlocked file remains; next exit cleans it and stops the machine.
        Assert-True ([IO.File]::Exists($otherLock)) 'stale lock file present'
        $r = Invoke-Entry { & $Entry -c true }
        Assert-Equal 0 $r.Code ('status: ' + $r.Err)
        Assert-True (-not [IO.File]::Exists($otherLock)) 'stale lock file cleaned up'
        Assert-Equal 1 (@($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine stop hull' })).Count 'last exiting session stops machine'
    }
    Test-Case 'Entry directory stays outside writable mounts / Writable mount reaches shared machine configuration' {
        $cfgDir = Join-Path (Join-Path $env:USERPROFILE '.config') 'hull'
        $stateDir = Join-Path $env:LOCALAPPDATA 'hull'
        [void][IO.Directory]::CreateDirectory($cfgDir)
        [void][IO.Directory]::CreateDirectory($stateDir)
        Set-Location -LiteralPath $cfgDir
        Assert-Refused (Invoke-Entry { & $Entry -c true }) 'overlaps protected sandbox machine state' 0
        Set-Location -LiteralPath $stateDir
        Assert-Refused (Invoke-Entry { & $Entry -c true }) 'overlaps protected sandbox machine state' 0
        $sibling = Join-Path (Join-Path $env:USERPROFILE '.config') 'other-app'
        [void][IO.Directory]::CreateDirectory($sibling)
        Set-Location -LiteralPath $sibling
        Assert-Refused (Invoke-Entry { & $Entry --hull-git-worktree -c true }) 'overlaps protected sandbox machine state' 0
    }
    Test-Case 'Machine started by Podman / Distribution started by WSL alone (setup)' {
        $env:FAKE_WSL_RUNTIME = '1'
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-setup') }
        Assert-Refused $r 'the WSL distribution ''podman-hull'' runs without the Podman machine' 3
        Assert-Text 'Run wsl --terminate podman-hull' $r.Err 'restart guidance'
        Assert-Equal @('-d', 'podman-hull', '-u', 'user', '--exec', '/bin/sh', '-c', 'test -d /run/user/$(id -u) -a -w /run/user/$(id -u)') $r.Calls[2].Arguments.ToArray() 'runtime probe'
        $env:FIXTURE_AGENT_WSL_USER = 'nobody'
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-setup') }
        Assert-Refused $r 'the user ''nobody'' does not exist' 4
    }
    Test-Case 'Machine started by Podman / Help with a stopped machine' {
        Write-FakeMachineState 'hull' '' 'podman-hull' ''
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-help') }
        Assert-Equal 0 $r.Code 'status'
        Assert-Text 'FIXTURE_AGENT_WINDOWS_MACHINE' $r.Out 'Windows part'
        Assert-Text 'HELP-MAIN' $r.Out 'common help without a running machine'
        Assert-Text '--hull-advanced-setup' $r.Out 'advanced setup help without a running machine'
        Assert-Equal 0 (@($r.PodmanCalls | Where-Object { $_.Arguments[1] -in @('init', 'set', 'start', 'stop') })).Count 'help leaves machine stopped'
        Assert-Equal 0 (@($r.Calls)).Count 'help runs no wsl.exe'
    }
    Test-Case 'Setup from the Windows checkout / First setup initializes dedicated machine with CA opt-in' {
        Write-FakeMachineState '' '' '' ''
        $env:WSLENV = 'USERPROFILE/p'
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-setup') } "yes`n"
        Assert-Equal 0 $r.Code ('status: ' + $r.Err)
        Assert-Equal 4 $r.Calls.Count 'distro list, running list, runtime probe, setup'
        Assert-Equal @('-d', 'podman-hull', '-u', 'user', '--cd', $WinEntry, '--exec', '/bin/bash', 'launcher/windows/enter.sh', $Name, '/bin/bash', $agentProfile.wrapper, '--hull-setup') $r.Calls[3].Arguments.ToArray() 'setup call through the namespace helper'
        Assert-Equal 'WRAPPER_WINDOWS_SETUP/u:WRAPPER_HOST_CA_TRUST/u' $r.Calls[3].WslEnv 'Windows setup and CA handoff markers'
        Assert-Equal '1' $r.Calls[3].Env['WRAPPER_WINDOWS_SETUP'] 'marker value'
        Assert-Equal '1' $r.Calls[3].Env['WRAPPER_HOST_CA_TRUST'] 'host CA handoff enabled'
        Assert-True (-not (Test-Path -LiteralPath 'Env:WRAPPER_WINDOWS_SETUP')) 'marker removed from the session'
        Assert-Text ('start sessions with .\' + $Name + '.ps1 from a project directory') $r.Out 'next step'
        Assert-Equal 'USERPROFILE/p' $env:WSLENV 'WSLENV restored'
        Assert-True ((@($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine init --import-native-ca hull' })).Count -eq 1) 'initialized with --import-native-ca and no WSL resource flags'
        Assert-True ((@($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine stop hull' })).Count -eq 1) 'stopped machine after setup'
        $cfgFile = Join-Path (Join-Path (Join-Path $env:USERPROFILE '.config') 'hull') 'machine.json'
        Assert-True ([IO.File]::Exists($cfgFile)) 'machine.json saved'
        $cfg = [IO.File]::ReadAllText($cfgFile) | ConvertFrom-Json
        Assert-Equal 1 ([int]$cfg.schema_version) 'schema_version'
        Assert-Equal 'hull' $cfg.machine 'saved machine name'
        Assert-Equal $true ([bool]$cfg.import_native_ca) 'saved import_native_ca'
    }
    Test-Case 'Setup from the Windows checkout / Advanced setup updates CA import, busy guard, and custom guest path' {
        $env:FIXTURE_AGENT_WSL_INSTALLATION = '/home/user/custom'
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-advanced-setup') } "no`n"
        Assert-Equal 0 $r.Code ('status: ' + $r.Err)
        Assert-Equal 4 $r.Calls.Count 'distro list, running list, runtime probe, setup'
        Assert-Equal '--hull-advanced-setup' $r.Calls[3].Arguments[-1] 'setup workflow in the distribution'
        Assert-Equal '/home/user/custom' $r.Calls[3].Env['WRAPPER_WINDOWS_INSTALLATION'] 'custom guest path'
        Assert-Equal '0' $r.Calls[3].Env['WRAPPER_HOST_CA_TRUST'] 'host CA handoff disabled'

        # Active sibling lock blocks toggling CA import on the shared machine.
        $sessionsDir = Join-Path (Join-Path (Join-Path (Join-Path $env:LOCALAPPDATA 'hull') 'machines') 'hull') 'sessions'
        [void][IO.Directory]::CreateDirectory($sessionsDir)
        $held = New-Object IO.FileStream((Join-Path $sessionsDir 'active.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::ReadWrite)
        try {
            $busy = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-advanced-setup') } "yes`n"
            Assert-Refused $busy 'another sandbox wrapper session is currently using Podman machine' 0
        } finally {
            $held.Dispose()
        }
        # Once idle, toggling CA import runs podman machine set --import-native-ca=true.
        $updated = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-advanced-setup') } "yes`n"
        Assert-Equal 0 $updated.Code ('status: ' + $updated.Err)
        Assert-True ((@($updated.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine set --import-native-ca=true hull' })).Count -eq 1) 'updated --import-native-ca'

        # Podman < 6.0 lacking --import-native-ca gives upgrade guidance.
        $env:FAKE_PODMAN_NO_IMPORT_CA = '1'
        $oldPodman = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-advanced-setup') } "no`n"
        Assert-Refused $oldPodman 'upgrade Podman to 6.0+' 0
    }
    Test-Case 'Setup from the Windows checkout / Setup with other arguments' {
        Assert-Refused (Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-advanced-setup', '--hull-setup') }) '--hull-setup must be used alone'
        Assert-Refused (Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-advanced-setup', '--hull-shell') }) '--hull-advanced-setup must be used alone'
        Assert-Refused (Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-setup', '--hull-shell') }) '--hull-setup must be used alone'
        Assert-Refused (Invoke-Entry { & $Core -EntryDirectory '\\server\share\checkout' -Arguments @('--hull-setup') }) 'is not a folder on a Windows drive'
    }
    Test-Case 'Sessions and setup in the machine''s systemd namespaces / Checkout without the namespace helper' {
        $helper = Join-Path $script:Checkout 'launcher/windows/enter.sh'
        [IO.File]::Delete($helper)
        try {
            $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-setup') }
            Assert-Refused $r 'the checkout is incomplete: launcher/windows/enter.sh cannot be read'
        } finally {
            [IO.File]::WriteAllText($helper, "#!/usr/bin/env bash`n:`n")
        }
    }
    Test-Case 'Checkout line endings checked before setup / Checkout converted to CRLF' {
        [IO.File]::WriteAllText((Join-Path $script:Checkout 'launcher/core.sh'), "#!/usr/bin/env bash`r`n:`r`n")
        $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-setup') }
        Assert-Refused $r 'the checkout has CRLF line endings: launcher/core.sh'
        Assert-Text 'git rm -r -q --cached . and then git reset --hard' $r.Err 'renormalization step'
    }
    Test-Case 'Environment forwarded by name / Profile without an approval-bypass variable' {
        $env:FIXTURE_SHELL_CONFIG_DIR = '/home/user/.config/fixture-shell'
        $r = Invoke-Entry { & $ShellEntry -c true }
        Assert-Equal 0 $r.Code 'status'
        $call = Get-LaunchCall $r
        Assert-Equal '/home/user/.config/fixture-shell' $call.Env['FIXTURE_SHELL_CONFIG_DIR'] 'configuration directory'
        Assert-Equal ('cd && exec /bin/bash .local/lib/' + $shellProfile.name + '/current/launcher/windows/bootstrap.sh') $call.Arguments[7] 'bootstrap'
    }
    Test-Case 'Command on the user PATH / Existing PATH entries (string rules)' {
        . (Join-Path $source 'launcher/windows/user-path.ps1')
        $env:FIXTURE_PATH_ROOT = 'C:\Users\me\AppData\Local'
        $folder = 'C:\Users\me\AppData\Local\Programs\tool'
        foreach ($case in @(
                @('', $folder),
                @('A;B', ('A;B;' + $folder)),
                @('A;', ('A;' + $folder + ';')),
                @('A;;B', ('A;;B;' + $folder)),
                @('A;c:\users\ME\appdata\local\programs\TOOL\;B', 'A;c:\users\ME\appdata\local\programs\TOOL\;B'),
                @('%FIXTURE_PATH_ROOT%\Programs\tool;A', '%FIXTURE_PATH_ROOT%\Programs\tool;A'),
                @('%FIXTURE_PATH_ROOT%\Microsoft\WindowsApps', ('%FIXTURE_PATH_ROOT%\Microsoft\WindowsApps;' + $folder)))) {
            Assert-Equal $case[1] (Get-PathWithEntry $case[0] $folder) ('add to ' + $case[0])
        }
        foreach ($case in @(
                @('', ''),
                @($folder, ''),
                @(('A;' + $folder + ';B'), 'A;B'),
                @(('A;;c:\users\me\appdata\local\programs\tool\;B;' + $folder), 'A;;B'),
                @('%FIXTURE_PATH_ROOT%\Programs\tool;%OTHER%\bin', '%OTHER%\bin'),
                @('A;B', 'A;B'))) {
            Assert-Equal $case[1] (Get-PathWithoutEntry $case[0] $folder) ('remove from ' + $case[0])
        }
        # Uninstall restores the value the install found, byte for byte (round 9).
        foreach ($value in @('', 'A', 'A;', 'A;B;', 'A;;B', ';A', '%FIXTURE_PATH_ROOT%\bin;')) {
            Assert-Equal $value (Get-PathWithoutEntry (Get-PathWithEntry $value $folder) $folder) ('round trip of ' + $value)
        }
    }
    Test-Case 'Self-contained installed copy / Install from a checkout; Command on the user PATH; First install' {
        $r = Invoke-Install
        Assert-Equal 0 $r.Code ('status: ' + $r.Err)
        $target = Get-Target
        $state = Get-InstallState
        Assert-Equal 'complete' $state.state 'install.json state'
        [string[]]$expected = @($Payload + @(($Name + '.ps1'), 'launcher/windows/core.ps1', 'launcher/windows/install.ps1', 'launcher/windows/machine.ps1', 'launcher/windows/user-path.ps1'))
        $expectedComparer = if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { [StringComparer]::OrdinalIgnoreCase } else { [StringComparer]::Ordinal }
        [Array]::Sort($expected, $expectedComparer)
        Assert-Equal $expected @($state.files) 'installed files'
        foreach ($file in $expected) {
            $a = [IO.File]::ReadAllBytes((Join-Path $script:Checkout $file)); $b = [IO.File]::ReadAllBytes((Join-Path $target $file))
            Assert-True ([Convert]::ToBase64String($a) -ceq [Convert]::ToBase64String($b)) ($file + ' has the source bytes')
        }
        Assert-Equal ($target + '|ExpandString') (Get-UserPathFile) 'user PATH'
        Assert-Text ('adding ' + $target + ' to your user PATH') $r.Out 'announcement'
        Assert-Text ('installed in ' + $target) $r.Out 'next step'
        $setup = $r.Calls[$r.Calls.Count - 1]
        Assert-Equal @('-d', 'podman-hull', '-u', 'user', '--cd', $target, '--exec', '/bin/bash', 'launcher/windows/enter.sh', $Name, '/bin/bash', $agentProfile.wrapper, '--hull-setup') $setup.Arguments.ToArray() 'setup from the installed copy'
        Assert-Equal '1' $setup.Env['WRAPPER_WINDOWS_SETUP'] 'Windows setup marker'
        Assert-Equal '0' $setup.Env['WRAPPER_HOST_CA_TRUST'] 'host CA handoff marker'
        Assert-True (-not [IO.File]::Exists($target + '.lock')) 'lock released'
    }
    Test-Case 'Self-contained installed copy / Source deleted after install; Setup from the installed copy' {
        $env:FAKE_WSL_WARNING = '1'
        Assert-Equal 0 (Invoke-Install).Code 'install despite a wsl.exe warning on stderr'
        $target = Get-Target
        $away = $script:Checkout + '-away'
        [IO.Directory]::Move($script:Checkout, $away)
        try {
            $r = Invoke-Entry { & (Join-Path $target ($Name + '.ps1')) -c true }
            Assert-Equal 0 $r.Code ('launch from the installed copy: ' + $r.Err)
            Assert-Equal $target (Get-LaunchCall $r).Env['WRAPPER_WINDOWS_ENTRY'] 'entry directory'
            $r = Invoke-Entry { & (Join-Path $target 'launcher/windows/core.ps1') -EntryDirectory 'C:\Users\me\AppData\Local\Programs\fixture' -Arguments @('--hull-advanced-setup') }
            Assert-Equal 0 $r.Code ('setup from the installed copy: ' + $r.Err)
            Assert-Equal '--hull-advanced-setup' $r.Calls[-1].Arguments[-1] 'installed workflow'
            Assert-Text ('start sessions with ' + $Name + ' from a project directory') $r.Out 'next step without .\'
        } finally {
            [IO.Directory]::Move($away, $script:Checkout)
        }
    }
    Test-Case 'Self-contained installed copy / Help comes from the installed copy without the checkout' {
        Assert-Equal 0 (Invoke-Install).Code 'install'
        $target = Get-Target
        [IO.File]::WriteAllText((Join-Path $target 'help/main.txt'), "INSTALLED-MAIN`n")
        [IO.File]::WriteAllText((Join-Path $target 'help/netlog.txt'), "INSTALLED-NETLOG`n")
        $away = $script:Checkout + '-away'
        [IO.Directory]::Move($script:Checkout, $away)
        try {
            $r = Invoke-Entry { & (Join-Path $target ($Name + '.ps1')) --hull-help }
            Assert-Equal 0 $r.Code ('help from the installed copy: ' + $r.Err)
            Assert-True ($r.Out.EndsWith("`nINSTALLED-MAIN`n")) 'common help of the installed copy'
            $r = Invoke-Entry { & (Join-Path $target ($Name + '.ps1')) --hull-netlog help }
            Assert-Equal 0 $r.Code ('topic help from the installed copy: ' + $r.Err)
            Assert-Equal "INSTALLED-NETLOG`n" $r.Out 'topic help of the installed copy'
            Assert-Equal 0 (@($r.Calls)).Count 'no wsl.exe call'
        } finally {
            [IO.Directory]::Move($away, $script:Checkout)
        }
    }
    Test-Case 'Self-contained installed copy / Only exact Windows script names' {
        $extra = Join-Path $script:Checkout 'launcher/windows/Backup Copy.ps1'
        [IO.File]::WriteAllText($extra, '# not a shared script')
        try {
            Assert-Equal 0 (Invoke-Install).Code 'install'
        } finally {
            [IO.File]::Delete($extra)
        }
        Assert-True (-not [IO.File]::Exists((Join-Path (Get-Target) 'launcher/windows/Backup Copy.ps1'))) 'not installed'
    }
    Test-Case 'Interrupted or concurrent install / Unexpected error' {
        [void][IO.Directory]::CreateDirectory($env:FIXTURE_USER_PATH_FILE)
        try {
            $r = Invoke-Install
        } finally {
            [IO.Directory]::Delete($env:FIXTURE_USER_PATH_FILE)
        }
        Assert-Equal 1 $r.Code 'status'
        Assert-Text ($Name + ': the install stopped: ') $r.Err 'message with the prefix'
    }
    Test-Case 'Command on the user PATH / Existing PATH entries (install)' {
        [IO.File]::WriteAllText($env:FIXTURE_USER_PATH_FILE, '%FIXTURE_X%\bin;' + (Get-Target).ToUpperInvariant() + '\')
        Assert-Equal 0 (Invoke-Install).Code 'install'
        Assert-Equal ('%FIXTURE_X%\bin;' + (Get-Target).ToUpperInvariant() + '\') (Get-UserPathFile) 'PATH unchanged when already listed'
    }
    Test-Case 'Update from a newer source / Newer checkout' {
        $extra = Join-Path $script:Checkout 'extra'
        [void](New-Item -ItemType Directory -Force -Path $extra)
        [IO.File]::WriteAllText((Join-Path $extra 'old.txt'), "old`n")
        try {
            $env:FAKE_WSL_MANIFEST = ($Payload + 'extra/old.txt') -join ' '
            Assert-Equal 0 (Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-install') }).Code 'first install'
            Assert-True ([IO.File]::Exists((Join-Path (Get-Target) 'extra/old.txt'))) 'extra file installed'
            [IO.File]::WriteAllText((Join-Path $script:Checkout 'agent/launcher.sh'), "#!/usr/bin/env bash`n: newer`n")
            $r = Invoke-Install
            Assert-Equal 0 $r.Code ('update: ' + $r.Err)
            Assert-Equal "#!/usr/bin/env bash`n: newer`n" ([IO.File]::ReadAllText((Join-Path (Get-Target) 'agent/launcher.sh'))) 'updated file'
            Assert-True (-not [IO.Directory]::Exists((Join-Path (Get-Target) 'extra'))) 'dropped file and folder removed'
            Assert-True (-not (@((Get-InstallState).files) -contains 'extra/old.txt')) 'dropped file unlisted'
        } finally {
            [IO.Directory]::Delete($extra, $true)
            [IO.File]::WriteAllText((Join-Path $script:Checkout 'agent/launcher.sh'), "#!/usr/bin/env bash`n:`n")
        }
    }
    Test-Case 'Update from a newer source / Install from the installed copy' {
        Assert-Equal 0 (Invoke-Install).Code 'install'
        $r = Invoke-Entry { & (Join-Path (Get-Target) ($Name + '.ps1')) --hull-install }
        Assert-Refused $r 'this is the installed copy'
    }
    Test-Case 'Interrupted or concurrent install / Copy interrupted' {
        Assert-Equal 0 (Invoke-Install).Code 'install'
        $blocked = Join-Path (Get-Target) 'agent/launcher.sh'
        [IO.File]::Delete($blocked)
        [void](New-Item -ItemType Directory -Path $blocked)
        $r = Invoke-Install
        Assert-Equal 1 $r.Code 'interrupted install'
        Assert-Text 'cannot write agent/launcher.sh' $r.Err 'message'
        Assert-Equal 'incomplete' (Get-InstallState).state 'marker'
        Assert-Refused (Invoke-Entry { & (Join-Path (Get-Target) ($Name + '.ps1')) -c true }) 'is incomplete; run --hull-install again'
        [IO.Directory]::Delete($blocked)
        Assert-Equal 0 (Invoke-Install).Code 'repairing install'
        Assert-Equal 'complete' (Get-InstallState).state 'marker after repair'
    }
    Test-Case 'Interrupted or concurrent install / Two installs at once' {
        [void][IO.Directory]::CreateDirectory((Join-Path $env:LOCALAPPDATA 'Programs'))
        # Held in shared mode: the installer's own exclusive open must be what fails.
        $held = New-Object IO.FileStream(((Get-Target) + '.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::ReadWrite)
        try {
            $r = Invoke-Install
        } finally {
            $held.Dispose()
        }
        Assert-Equal 1 $r.Code 'second install'
        Assert-Text 'another install or uninstall' $r.Err 'message'
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'nothing copied'
    }
    Test-Case 'Checks before an install / CRLF source' {
        $data = Join-Path $script:Checkout 'agent/data.txt'
        [IO.File]::WriteAllText($data, "a`r`nb`r`n")
        try {
            $env:FAKE_WSL_MANIFEST = ($Payload + 'agent/data.txt') -join ' '
            $r = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-install') }
        } finally {
            [IO.File]::Delete($data)
        }
        Assert-Equal 1 $r.Code 'status'
        Assert-Text 'installation input has CRLF line endings: agent/data.txt' $r.Err 'message'
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'nothing copied'
    }
    Test-Case 'Checks before an install / Junction as install folder' {
        $elsewhere = Join-Path $work 'elsewhere'
        [void][IO.Directory]::CreateDirectory($elsewhere)
        [void][IO.Directory]::CreateDirectory((Join-Path $env:LOCALAPPDATA 'Programs'))
        [void](New-Item -ItemType SymbolicLink -Path (Get-Target) -Target $elsewhere)
        try {
            $r = Invoke-Install
            Assert-Equal 1 $r.Code 'status'
            Assert-Text 'is a link (reparse point)' $r.Err 'message'
            Assert-Equal 0 @([IO.Directory]::GetFileSystemEntries($elsewhere)).Count 'nothing written through the link'
        } finally {
            [IO.File]::Delete((Get-Target))
            [IO.Directory]::Delete($elsewhere, $true)
        }
    }
    Test-Case 'Checks before an install / Stopped or absent machine is initialized and started' {
        Write-FakeMachineState '' '' '' ''
        $r = Invoke-Install "no`n"
        Assert-Equal 0 $r.Code ('install initializes and starts machine: ' + $r.Err)
        Assert-True ((@($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine init hull' })).Count -eq 1) 'initialized dedicated machine'
        Assert-True ((@($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine start hull' })).Count -eq 1) 'started dedicated machine'
        Assert-True ((@($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine stop hull' })).Count -eq 1) 'stopped machine after install'
        Assert-Equal 'complete' (Get-InstallState).state 'install completed'
    }
    Test-Case 'Checkout line endings checked before setup / Install from a CRLF checkout; Checks before an install (distribution started by WSL alone)' {
        [IO.File]::WriteAllText((Join-Path $script:Checkout 'launcher/core.sh'), "#!/usr/bin/env bash`r`n:`r`n")
        $r = Invoke-Install
        Assert-Refused $r 'the checkout has CRLF line endings: launcher/core.sh'
        [IO.File]::WriteAllText((Join-Path $script:Checkout 'launcher/core.sh'), "#!/usr/bin/env bash`n:`n")
        $env:FAKE_WSL_RUNTIME = '1'
        Assert-Refused (Invoke-Install) 'runs without the Podman machine' 3
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'nothing copied'
    }
    Test-Case 'Install and uninstall options used alone / Install with other arguments' {
        Assert-Refused (Invoke-Entry { & $Entry --hull-install -c true }) '--hull-install must be used alone'
        Assert-Refused (Invoke-Entry { & $Entry --hull-uninstall x }) '--hull-uninstall must be used alone'
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'nothing copied'
    }
    Test-Case 'Setup runs from the installed copy / Setup declined after the copy' {
        $env:FAKE_WSL_EXIT = '1'
        $r = Invoke-Install
        Assert-Equal 1 $r.Code 'status'
        Assert-Text ('run ' + $Name + ' --hull-setup to finish') $r.Err 'message'
        Assert-Equal 'complete' (Get-InstallState).state 'copy stays'
        Assert-Equal ((Get-Target) + '|ExpandString') (Get-UserPathFile) 'PATH entry stays'
        Assert-True ((@($r.PodmanCalls | Where-Object { ($_.Arguments -join ' ') -ceq 'machine stop hull' })).Count -eq 1) 'machine stopped on failed setup exit'
    }
    Test-Case 'Uninstall / Uninstall leaves dedicated machine and machine.json untouched' {
        [IO.File]::WriteAllText($env:FIXTURE_USER_PATH_FILE, 'C:\keep')
        Assert-Equal 0 (Invoke-Install).Code 'install'
        $cfgFile = Join-Path (Join-Path (Join-Path $env:USERPROFILE '.config') 'hull') 'machine.json'
        Assert-True ([IO.File]::Exists($cfgFile)) 'machine.json present before uninstall'
        # Setup runs Python from the installed copy, which caches bytecode there.
        $cache = Join-Path (Get-Target) 'agent/__pycache__'
        [void][IO.Directory]::CreateDirectory($cache)
        [IO.File]::WriteAllText((Join-Path $cache 'module.cpython-314.pyc'), 'bytecode')
        [IO.File]::WriteAllText((Join-Path $cache 'other.cpython-314.pyc.140245'), 'partial bytecode')
        $env:FIXTURE_AGENT_WSL_DISTRO = 'bad name'
        $r = Invoke-Entry { & (Join-Path (Get-Target) ($Name + '.ps1')) --hull-uninstall }
        Assert-Equal 0 $r.Code ('uninstall: ' + $r.Err)
        Assert-Equal 'C:\keep|ExpandString' (Get-UserPathFile) 'PATH entry removed, others kept'
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'folder removed'
        Assert-Text 'the shared dedicated Podman machine ''hull'' and the installation inside it stay' $r.Out 'machine note'
        Assert-Equal 0 $r.Calls.Count 'no wsl.exe call'
        Assert-Equal 0 (@($r.PodmanCalls)).Count 'no podman.exe call'
        Assert-True ([IO.File]::Exists($cfgFile)) 'machine.json untouched by uninstall'
    }
    Test-Case 'Install and uninstall options used alone / Uninstall from a checkout; missing installation' {
        Assert-Equal 0 (Invoke-Install).Code 'install'
        $r = Invoke-Entry { & $Entry --hull-uninstall }
        Assert-Equal 0 $r.Code ('uninstall: ' + $r.Err)
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'folder removed'
        $r = Invoke-Entry { & $Entry --hull-uninstall }
        Assert-Equal 0 $r.Code 'nothing installed'
        Assert-Text 'nothing is installed in' $r.Out 'message'
    }
    Test-Case 'Uninstall / Files the installer did not create' {
        Assert-Equal 0 (Invoke-Install).Code 'install'
        $own = Join-Path (Get-Target) 'agent/notes.txt'
        [IO.File]::WriteAllText($own, 'kept')
        $r = Invoke-Entry { & $Entry --hull-uninstall }
        Assert-Equal 1 $r.Code 'status'
        Assert-Text 'still holds files that the installer did not create' $r.Err 'message'
        Assert-Text ('not removed: ' + (Join-Path (Get-Target) 'agent')) $r.Err 'folder with the foreign file named'
        Assert-True ([IO.File]::Exists($own)) 'the foreign file is kept'
        Assert-True ([IO.File]::Exists((Join-Path (Get-Target) 'install.json'))) 'install.json kept for the next uninstall'
        [IO.File]::Delete($own)
        $r = Invoke-Entry { & $Entry --hull-uninstall }
        Assert-Equal 0 $r.Code ('second uninstall: ' + $r.Err)
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'folder removed'
    }
    Test-Case 'Uninstall / Names in install.json stay inside the folder' {
        Assert-Equal 0 (Invoke-Install).Code 'install'
        $outside = Join-Path (Join-Path $env:LOCALAPPDATA 'Programs') 'outside.txt'
        [IO.File]::WriteAllText($outside, 'keep')
        $marker = Join-Path (Get-Target) 'install.json'
        $state = Get-InstallState
        $state.files = @($state.files) + @('../outside.txt', 'install.json')
        [IO.File]::WriteAllText($marker, ($state | ConvertTo-Json -Depth 3))
        $r = Invoke-Entry { & $Entry --hull-uninstall }
        Assert-Equal 0 $r.Code ('uninstall: ' + $r.Err)
        Assert-True ([IO.File]::Exists($outside)) 'the file outside the folder is kept'
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'folder removed'
    }
    Test-Case 'Uninstall / Empty folder left by an interrupted uninstall' {
        [void][IO.Directory]::CreateDirectory((Get-Target))
        $r = Invoke-Entry { & $Entry --hull-uninstall }
        Assert-Equal 0 $r.Code ('uninstall: ' + $r.Err)
        Assert-True (-not [IO.Directory]::Exists((Get-Target))) 'empty folder removed'
    }
    Test-Case 'Uninstall / Folder in use' {
        Assert-Equal 0 (Invoke-Install).Code 'install'
        $blocked = Join-Path (Get-Target) 'agent/launcher.sh'
        [IO.File]::Delete($blocked)
        [void](New-Item -ItemType Directory -Path $blocked)
        $r = Invoke-Entry { & $Entry --hull-uninstall }
        Assert-Equal 1 $r.Code 'status'
        Assert-Text 'wsl --shutdown' $r.Err 'release hint'
        Assert-Text ('not removed: ' + $blocked) $r.Err 'remaining item'
        Assert-Equal '|ExpandString' (Get-UserPathFile) 'PATH entry removed'
        [IO.Directory]::Delete((Get-Target), $true)
    }
    Test-Case 'Host-verified Windows NTFS sandbox data directory / Pure ACL rule validation' {
        $machineScript = Join-Path $script:Checkout 'launcher/windows/machine.ps1'
        $userSid = 'S-1-5-21-1000-2000-3000-1001'
        $helperProbe = & {
            . $machineScript
            $goodRules = @(
                [pscustomobject]@{ AccessControlType = 'Allow'; IdentityReference = $userSid },
                [pscustomobject]@{ AccessControlType = 'Allow'; IdentityReference = 'S-1-5-18' },
                [pscustomobject]@{ AccessControlType = 'Allow'; IdentityReference = 'S-1-5-32-544' }
            )
            $inheritedErr = Test-SandboxConfigAclRule $userSid $false $goodRules $userSid
            $foreignRules = @($goodRules) + @([pscustomobject]@{ AccessControlType = 'Allow'; IdentityReference = 'S-1-5-32-545' })
            $foreignErr = Test-SandboxConfigAclRule $userSid $true $foreignRules $userSid
            $ownerErr = Test-SandboxConfigAclRule 'S-1-5-21-999-999-999-5000' $true $goodRules $userSid
            $missingUserRules = @([pscustomobject]@{ AccessControlType = 'Allow'; IdentityReference = 'S-1-5-18' })
            $missingUserErr = Test-SandboxConfigAclRule $userSid $true $missingUserRules $userSid
            $okErr = Test-SandboxConfigAclRule $userSid $true $goodRules $userSid
            $adminOwnerOk = Test-SandboxConfigAclRule 'S-1-5-32-544' $true $goodRules $userSid
            [pscustomobject]@{
                Ok = $okErr
                AdminOwnerOk = $adminOwnerOk
                Inherited = $inheritedErr
                Foreign = $foreignErr
                Owner = $ownerErr
                MissingUser = $missingUserErr
            }
        }
        Assert-Equal $null $helperProbe.Ok 'valid protected user+SYSTEM+Admins DACL accepted'
        Assert-Equal $null $helperProbe.AdminOwnerOk 'Administrators owner accepted'
        Assert-Text 'inheritance is enabled' $helperProbe.Inherited 'inherited ACL rejected'
        Assert-Text 'S-1-5-32-545' $helperProbe.Foreign 'foreign Users principal rejected'
        Assert-Text 'owner is' $helperProbe.Owner 'foreign owner rejected'
        Assert-Text 'current user SID' $helperProbe.MissingUser 'missing current user rule rejected'
    }
    Test-Case 'Host-verified Windows NTFS sandbox data directory / Trusted markers forwarded and caller spoof stripped' {
        $env:WRAPPER_HOST_SANDBOX_DIR = '/spoof'
        $env:WRAPPER_HOST_SANDBOX_DRVFS = '1'
        $env:WRAPPER_WINDOWS_SANDBOX_TRUSTED = '1'
        try {
            $s = Invoke-Entry { & $Core -EntryDirectory $WinEntry -Arguments @('--hull-setup') } "no`n"
            Assert-Equal 0 $s.Code ('setup status: ' + $s.Err)
            $setupCall = @($s.Calls | Where-Object { $_.WslEnv -match 'WRAPPER_WINDOWS_SETUP/u' })[-1]
            if ($env:USERPROFILE -cmatch '^[A-Za-z]:\\') {
                Assert-True (($setupCall.WslEnv -split ':') -contains 'WRAPPER_WINDOWS_SANDBOX_CONFIG/u') 'config root forwarded on setup'
                Assert-True (($setupCall.WslEnv -split ':') -contains 'WRAPPER_WINDOWS_SANDBOX_TRUSTED/u') 'trusted marker forwarded on setup'
                Assert-Equal '1' $setupCall.Env['WRAPPER_WINDOWS_SANDBOX_TRUSTED'] 'trusted marker value on setup'
            }
            $r = Invoke-Entry { & $Entry -c true }
            Assert-Equal 0 $r.Code ('launch status: ' + $r.Err)
            $call = Get-LaunchCall $r
            if ($env:USERPROFILE -cmatch '^[A-Za-z]:\\') {
                Assert-True (($call.WslEnv -split ':') -contains 'WRAPPER_WINDOWS_SANDBOX_CONFIG/u') 'config root forwarded on launch'
                Assert-True (($call.WslEnv -split ':') -contains 'WRAPPER_WINDOWS_SANDBOX_TRUSTED/u') 'trusted marker forwarded on launch'
                Assert-Equal '1' $call.Env['WRAPPER_WINDOWS_SANDBOX_TRUSTED'] 'trusted marker value on launch'
            }
            Assert-True (-not (($call.WslEnv -split ':') -contains 'WRAPPER_HOST_SANDBOX_DIR/u')) 'caller WRAPPER_HOST_SANDBOX_DIR stripped'
            Assert-True (-not (($call.WslEnv -split ':') -contains 'WRAPPER_HOST_SANDBOX_DRVFS/u')) 'caller WRAPPER_HOST_SANDBOX_DRVFS stripped'
        } finally {
            Clear-Setting 'WRAPPER_HOST_SANDBOX_DIR'
            Clear-Setting 'WRAPPER_HOST_SANDBOX_DRVFS'
            Clear-Setting 'WRAPPER_WINDOWS_SANDBOX_TRUSTED'
        }
    }

    Test-Case 'hardening rejects leading dash, dotdot, drvfs WSL_INSTALLATION and PODMAN_* forwarding' {
        try {
            foreach ($bad in @('-evil', 'a..b', '..')) {
                $env:FIXTURE_AGENT_WINDOWS_MACHINE = $bad
                $r = Invoke-Entry { & $Entry -c true }
                Assert-Equal 1 $r.Code ('bad machine ' + $bad)
                Clear-Setting 'FIXTURE_AGENT_WINDOWS_MACHINE'
            }
            foreach ($badPath in @('/mnt/c/evil', '/home/user/../evil')) {
                $env:FIXTURE_AGENT_WSL_INSTALLATION = $badPath
                $r = Invoke-Entry { & $Entry -c true }
                Assert-Equal 1 $r.Code ('bad WSL_INSTALLATION ' + $badPath)
                Clear-Setting 'FIXTURE_AGENT_WSL_INSTALLATION'
            }
            $env:PODMAN_CONNECTIONS_CONF = '/tmp/evil.conf'
            $env:FIXTURE_AGENT_ENV_VARS = 'PODMAN_CONNECTIONS_CONF'
            $env:FIXTURE_AGENT_AGENTS_DIR = '1'
            $r = Invoke-Entry { & $Entry -c true }
            Assert-Equal 0 $r.Code ('launch with blocked PODMAN_* and AGENTS_DIR=1: ' + $r.Err)
            $call = Get-LaunchCall $r
            Assert-True (-not (($call.WslEnv -split ':') -contains 'PODMAN_CONNECTIONS_CONF/u')) 'PODMAN_* not forwarded'
            Assert-Equal '1' $call.Env['FIXTURE_AGENT_AGENTS_DIR'] 'AGENTS_DIR=1 forwarded'
            $env:FIXTURE_AGENT_AGENTS_DIR = ''
            $rEmpty = Invoke-Entry { & $Entry -c true }
            Assert-Equal 0 $rEmpty.Code ('launch with empty AGENTS_DIR: ' + $rEmpty.Err)
            $callEmpty = Get-LaunchCall $rEmpty
            Assert-True (-not $callEmpty.Env.ContainsKey('FIXTURE_AGENT_AGENTS_DIR')) 'empty AGENTS_DIR treated as unset'
        } finally {
            Clear-Setting 'FIXTURE_AGENT_WINDOWS_MACHINE'
            Clear-Setting 'FIXTURE_AGENT_WSL_INSTALLATION'
            Clear-Setting 'PODMAN_CONNECTIONS_CONF'
            Clear-Setting 'FIXTURE_AGENT_ENV_VARS'
            Clear-Setting 'FIXTURE_AGENT_AGENTS_DIR'
        }
    }
} finally {
    Set-Location -LiteralPath $location
    Remove-Item -LiteralPath $work -Recurse -Force
}

foreach ($line in $script:Results) { [Console]::Out.WriteLine($line) }
[Console]::Out.WriteLine(('{0} cases, {1} failed' -f $script:Results.Count, $script:Failures))
if ($script:Failures -gt 0) { exit 1 }
