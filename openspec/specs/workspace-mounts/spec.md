# workspace-mounts Specification

## Purpose

Define how the wrapper exposes host workspace directories inside the container, including an explicit parent-directory mount for Git worktree layouts while preserving the launch directory.

## Requirements

### Requirement: Sensitive workspace roots are refused
The wrapper SHALL refuse to mount a sensitive directory as the writable workspace. It SHALL compare the physical mount source, after `--hull-git-worktree` parent selection, against `/`, the physical home of the caller, fixed system directories, single-letter WSL drive roots under `/mnt` and, case-insensitively, the Windows system and profile folders on those drives. Refusal SHALL precede engine queries, state creation and image operations.

#### Scenario: Refused system directories
- **WHEN** the physical mount source is `/`, `/home`, `/root`, `/etc`, `/usr`, `/var`, `/bin`, `/sbin`, `/lib`, `/lib64`, `/boot`, `/opt`, `/srv`, `/mnt`, `/media`, `/proc`, `/sys`, `/dev`, `/run` or `/tmp`
- **THEN** the wrapper exits with status 1 before any engine query

#### Scenario: Launch from the home directory
- **WHEN** the caller launches the wrapper with the current directory equal to their physical home
- **THEN** the wrapper exits with status 1 and an English message naming the refused path and suggesting a project subdirectory
- **AND** no engine query, state directory or image operation occurs

#### Scenario: Worktree parent is sensitive
- **WHEN** the caller launches with `--hull-git-worktree` from `/home/user/project`, where `/home/user` is the physical home
- **THEN** the wrapper refuses the parent mount

#### Scenario: Symlinked path resolves to a sensitive root
- **WHEN** the current directory is a symlink whose physical target is `/etc`
- **THEN** the wrapper refuses the workspace using the physical path

#### Scenario: WSL drive root
- **WHEN** the caller launches from `/mnt/d`
- **THEN** the wrapper refuses it, while `/mnt/d/Workspace/project` is accepted

#### Scenario: Windows system and profile folders
- **WHEN** the physical mount source is `/mnt/<drive>/Users`, `/mnt/<drive>/Users/<name>`, `/mnt/<drive>/Users/<name>/Documents`, `/mnt/<drive>/Users/<name>/OneDrive` (also `OneDrive - <organization>`) or its `Documents`, `/mnt/<drive>/Users/<name>/AppData` or any folder inside it, `/mnt/<drive>/Windows`, `/mnt/<drive>/Program Files`, `/mnt/<drive>/Program Files (x86)` or `/mnt/<drive>/ProgramData`, for any single drive letter and any profile name
- **THEN** the wrapper exits with status 1 naming the refused path, before any engine query

#### Scenario: Windows folders in another letter case
- **WHEN** the physical mount source is `/mnt/c/users/operator` or `/mnt/C/PROGRAM FILES`
- **THEN** the wrapper refuses it like the canonical spelling

#### Scenario: Project below a Windows profile
- **WHEN** the caller launches from `/mnt/c/Users/me/projects/app` or `/mnt/c/Users/me/Documents/GitHub/app`
- **THEN** the workspace mount proceeds, while `--hull-git-worktree` from `/mnt/c/Users/me/app` is refused because the parent is the profile

#### Scenario: Folders where Windows runs user code
- **WHEN** the caller launches from `/mnt/c/Users/me/Documents`, which holds the PowerShell profile and modules, or from `/mnt/c/Users/me/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup`
- **THEN** the wrapper refuses it, because code written there would run on Windows outside the sandbox

#### Scenario: Ordinary project directory
- **WHEN** the caller launches from a project directory that is not in the refused set
- **THEN** the workspace mount proceeds unchanged

### Requirement: Explicit unsafe workspace override
`HULL_SLATE_ALLOW_UNSAFE_WORKSPACE=1` SHALL be the only value that permits a refused workspace. When it is used, the wrapper SHALL print a stderr warning naming the exposed path before continuing. Any other value SHALL leave the refusal in force. The override SHALL NOT relax any other mount, state or network check.

#### Scenario: Exact override
- **WHEN** the caller sets `HULL_SLATE_ALLOW_UNSAFE_WORKSPACE=1` and launches from a refused directory
- **THEN** the wrapper warns that the sensitive directory is explicitly exposed and continues startup

#### Scenario: Non-exact override
- **WHEN** the variable is set to `true`, `yes` or any value other than `1`
- **THEN** the refusal remains in force

### Requirement: Default workspace mount
Without `--hull-git-worktree`, the wrapper SHALL mount the physical current directory read/write at its same absolute path inside the container.

#### Scenario: Default launch from a worktree
- **WHEN** the caller launches the wrapper from `/path/to/root/main` without `--hull-git-worktree`
- **THEN** the workspace volume is `/path/to/root/main:/path/to/root/main:rw`
- **AND** the wrapper does not add a workspace volume for `/path/to/root`

### Requirement: Document parent-directory usage and access scope
Wrapper help SHALL list `--hull-git-worktree` and explain the parent mount. `README.md` SHALL show concise worktree invocation, and the linked `docs/security.md` guide SHALL show usage from a worktree root, shell-mode composition, the mounted and initial paths, direct parent selection, writable sibling access, and the limitation for Git references outside that parent.

#### Scenario: Read documented worktree usage
- **WHEN** a user reads the worktree instructions in `README.md` and `docs/security.md`
- **THEN** an example changes directory to `/path/to/root/main` and invokes the wrapper using its managed command or absolute path
- **AND** the text explains that `/path/to/root` is mounted read/write while the session starts in `/path/to/root/main`
- **AND** it explains that sibling contents become writable, no Git root detection occurs, and references outside the parent are not exposed by this option
- **AND** an example shows shell-mode composition where applicable (`--hull-shell` on an agent wrapper, `-c` on a shell wrapper)

#### Scenario: Discover the option in wrapper help
- **WHEN** the caller runs `--hull-help`
- **THEN** help lists `--hull-git-worktree` and describes mounting the parent of the current directory

### Requirement: Git metadata within the parent is accessible
With the parent-directory option, Git commands in the container SHALL be able to access shared metadata and sibling worktrees contained within the mounted parent, subject to existing filesystem permissions.

#### Scenario: Worktree points at metadata under the parent
- **GIVEN** `/path/to/root/main` is a worktree whose Git metadata resolves within `/path/to/root`
- **WHEN** the caller starts the container from that worktree with `--hull-git-worktree` and runs `git status` and `git worktree list`
- **THEN** Git resolves the shared metadata and lists the worktrees without errors caused by those paths being outside the workspace mount

### Requirement: Launch directory is the working directory
The wrapper SHALL use the physical current directory as the container working directory and the basis for container naming, whether or not `--hull-git-worktree` is present.

#### Scenario: The shell starts in the selected worktree
- **WHEN** the caller launches from `/path/to/root/main` with `--hull-git-worktree`
- **THEN** the container working directory is `/path/to/root/main`
- **AND** the container name uses `main` as its prefix under the existing naming rules

### Requirement: Parent-directory workspace mount
With `--hull-git-worktree`, the wrapper SHALL replace the current-directory workspace mount with a read/write mount of its immediate physical parent at the same absolute path. It SHALL select that parent directly, without detecting or requiring a Git repository.

#### Scenario: Parent selected from the launch directory
- **WHEN** the caller launches the wrapper from `/path/to/root/main` with `--hull-git-worktree`
- **THEN** the workspace volume is `/path/to/root:/path/to/root:rw`
- **AND** the wrapper does not add a separate workspace volume for `/path/to/root/main`

#### Scenario: Launch from a worktree subdirectory
- **WHEN** the caller launches the wrapper from `/path/to/root/main/src` with `--hull-git-worktree`
- **THEN** the workspace volume is `/path/to/root/main:/path/to/root/main:rw`
- **AND** the wrapper does not search for the worktree root to select `/path/to/root`

#### Scenario: Launch outside a Git repository
- **WHEN** the caller launches the wrapper from a directory outside a Git repository with `--hull-git-worktree`
- **THEN** the wrapper selects that directory's immediate physical parent without Git validation

#### Scenario: Directory path contains spaces
- **WHEN** the caller launches the wrapper from `/path/to/project root/main` with `--hull-git-worktree`
- **THEN** the workspace volume is passed as a single argument with value `/path/to/project root:/path/to/project root:rw`

### Requirement: Worktree option composition
The wrapper SHALL consume `--hull-git-worktree` as a boolean option without forwarding it to the session application. It SHALL support this option with `--hull-shell` and `--hull-build` and preserve other session arguments under the existing forwarding rules.

#### Scenario: Session arguments are forwarded
- **WHEN** the caller launches with `--hull-git-worktree -c "git status"`
- **THEN** the session receives `-c` and `git status` as separate arguments
- **AND** the session does not receive `--hull-git-worktree`

#### Scenario: Shell mode uses the parent mount
- **WHEN** the caller launches from `/path/to/root/main` with `--hull-shell --hull-git-worktree`
- **THEN** the shell starts in `/path/to/root/main` with `/path/to/root` mounted read/write at its host path

#### Scenario: Explicit image build and parent mount
- **WHEN** the caller launches with `--hull-build --hull-git-worktree`
- **THEN** the wrapper builds the image before starting the container with the parent-directory workspace mount
