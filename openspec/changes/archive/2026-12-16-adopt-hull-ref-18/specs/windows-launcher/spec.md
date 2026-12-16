# Spec Delta

## MODIFIED Requirements

### Requirement: Windows management command help
The Windows entry SHALL print the detailed help of `--hull-toolchain`, `--hull-mirror`, `--hull-acl`, `--hull-netlog` and `--hull-cache` from its checkout or installed copy when the only argument after the command is `help` or `--help`. It SHALL do so with status 0, without running `wsl.exe`, querying or starting a machine, or creating state.

#### Scenario: Toolchain help with the machine stopped
- **WHEN** the user runs `<name>.ps1 --hull-toolchain help` while the dedicated machine is stopped
- **THEN** the toolchain help is printed, the machine stays stopped and the status is 0

#### Scenario: Cache help with the machine stopped
- **WHEN** the user runs `<name>.ps1 --hull-cache help` or `<name>.ps1 --hull-cache --help` while the dedicated machine is absent or stopped
- **THEN** the cache help is printed, no `wsl.exe` or `podman.exe` command runs, the machine stays untouched, and the status is 0

#### Scenario: Help form with extra arguments
- **WHEN** the user runs `<name>.ps1 --hull-mirror help npm`
- **THEN** the entry does not print local help and handles the arguments as an ordinary management command invocation

### Requirement: Host-verified Windows NTFS sandbox data directory
Before entering WSL, the Windows entry SHALL verify `%USERPROFILE%\.config\hull` has no reparse points, is owned by the current user or `Administrators`, and uses a non-inherited NTFS DACL allowing only the user SID, `SYSTEM`, and `Administrators`, then forward it for `drvfs` admission (including `shared/acl/` and read-only `shared/.agents`). Guest caches (`~/.cache/hull/{projects,mirror}/`) and scratch roots SHALL stay on native WSL Linux storage, refusing `drvfs`/`9p`.

#### Scenario: New Windows sandbox root created with user-only NTFS ACL
- **WHEN** `%USERPROFILE%\.config\hull` does not yet exist and the operator runs `--hull-setup` or `--hull-install` on Windows
- **THEN** the Windows entry creates the directory with inheritance disabled and an explicit NTFS DACL permitting only the current user SID, `SYSTEM`, and `Administrators`
- **AND** it forwards the trusted host sandbox root into WSL so OpenCode config, state, shared directories, mirror profiles, project ACLs, preferences, toolchain recipes, and optional read-only global skills persist on the Windows host

#### Scenario: Existing Windows sandbox root with foreign principal or inherited ACL refused
- **WHEN** `%USERPROFILE%\.config\hull` already exists on Windows with inherited permissions or an access rule granting access to a principal outside the current user SID, `SYSTEM`, and `Administrators`
- **THEN** the Windows entry exits with status 1 naming the directory and an explicit repair command before running WSL
- **AND** it does not silently alter existing ACLs on an unsafe directory

#### Scenario: Reparse point in Windows sandbox root path refused
- **WHEN** `%USERPROFILE%\.config\hull` or one of its existing ancestors is an NTFS junction or symbolic link (reparse point)
- **THEN** the Windows entry exits with status 1 naming the link before running WSL

#### Scenario: Trusted host sandbox root forwarded into WSL for setup and ordinary launches
- **WHEN** the Windows sandbox root passes host NTFS ACL and reparse-point checks during setup, install, or ordinary launch
- **THEN** the Windows entry forwards the reserved host-verified sandbox markers into WSL (stripping any caller-supplied `WRAPPER_WINDOWS_*` or `WRAPPER_HOST_*` variables)
- **AND** the WSL side translates the path via `wslpath` and admits `drvfs` privacy only for paths strictly inside that root on a confirmed `drvfs`/`9p` mount

#### Scenario: Read-only global skills admitted on Windows host root
- **WHEN** `$env:<P>_AGENTS_DIR='1'` is set in PowerShell and `%USERPROFILE%\.config\hull\shared\.agents` exists as a non-symlink directory
- **THEN** the Windows entry forwards `<P>_AGENTS_DIR=1` and the guest launcher mounts `<host_root>/shared/.agents` read-only at `/hull-home/.agents`

#### Scenario: Guest cache or scratch redirected onto drvfs refused
- **WHEN** `XDG_CACHE_HOME` or `XDG_STATE_HOME` inside WSL points `~/.cache/hull/projects`, `~/.cache/hull/mirror`, or `~/.local/state/hull/scratch` onto `/mnt/...` (`drvfs`/`9p`)
- **THEN** the guest launcher refuses the launch before container creation naming the non-native storage path
