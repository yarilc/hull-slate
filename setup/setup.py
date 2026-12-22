"""Interactive operator setup. Never invoked by an ordinary sandbox launch."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import uuid
import importlib.util

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import common  # noqa: F401  (validates the checkout's agent profile first)
except ValueError as error:
    print('hull-egress: setup incomplete: ' + str(error), file=sys.stderr)
    sys.exit(1)
from common import (BUDGETS, IMAGE_ID, MANIFEST, PROFILE, SetupError, absolute, allowed_host_sandbox_mount,
                    container_accessible, default_config_dir, default_state_dir, defaults, endpoint_url,
                    host_preferences_path, host_sandbox_dir, installation_directory, label_for_containers, load,
                    load_host_preferences, overlap, prepare_state, private, protect_mounts, read_preferences,
                    runtime_environment, same_or_inside, save, save_host_preferences, saved_delegation,
                    source_identity, trusted, validate, writable_mounts)


SOURCE = Path(__file__).resolve().parents[1]
platform_spec = importlib.util.spec_from_file_location('sandbox_platform', SOURCE / 'network/platform_check.py')
platform_rules = importlib.util.module_from_spec(platform_spec)
platform_spec.loader.exec_module(platform_rules)
RUNTIME_IMAGE = PROFILE.image('agent', 'latest')
TOOLCHAIN_IMAGE = PROFILE.image('toolchain', 'development')
PREFIX = PROFILE.message_prefix
NAME = PROFILE.display_name
GUARD = 'hull-egress-guard'
PRODUCT_LABEL = 'io.hull.product'
import agent_budgets  # noqa: E402  (protected network code beside common.py's path entry)
from proxy_hardening import PIDS_LIMIT as PROXY_PIDS_LIMIT  # noqa: E402
import engine  # noqa: E402
import toolchains  # noqa: E402
TOOLCHAIN_VERIFY_TIMEOUT = 900
BUDGET_QUESTIONS = (
    ('memory_limit', 'Agent memory limit (integer with k, m or g unit)'),
    ('cpu_limit', 'Agent CPU limit (CPUs, up to 3 decimals)'),
    ('pids_limit', 'Agent process limit'),
    ('run_timeout', 'Session lifetime in seconds, 0 disables'),
)


def ask(label, default='', choices=None):
    while True:
        answer = input(f'{label} [{default}]: ').strip() or str(default)
        if choices is None or answer in choices:
            return answer
        print('Choose one of: ' + ', '.join(choices))


def yes(label, default=False):
    return ask(label + ' (yes/no)', 'yes' if default else 'no', ('yes', 'no')) == 'yes'


def path_question(label, default):
    while True:
        try:
            return absolute(ask(label, default))
        except SetupError as error:
            print(error)


def current_release(root):
    trusted(root, missing=True)
    pointer = root / 'current'
    if not pointer.exists() and not pointer.is_symlink():
        return None
    if not pointer.is_symlink():
        raise SetupError('Reserved current path is not a managed release symlink.')
    release = trusted(pointer)
    if release.parent != root.resolve() / 'releases' or not release.is_dir():
        raise SetupError('Current release points outside the managed releases directory.')
    return release


# Provider mode needs an authentication method; a profile without one offers
# provider policy only when there are authentication methods.
NETWORK_MODES = ('offline', 'mirror', *(('provider',) if PROFILE.auth else ()), 'unrestricted')


def read_acknowledgements(root):
    path = root / 'network-acknowledgements.json'
    if path.is_symlink():
        raise SetupError('Network acknowledgement record must not be a symlink.')
    if not path.exists():
        return set()
    value = read_preferences(path)
    if (not isinstance(value, list) or not all(mode in ('provider', 'mirror') for mode in value)
            or len(set(value)) != len(value)):
        raise SetupError('Invalid network acknowledgement record.')
    return set(value)


def acknowledge_network(mode, root):
    if mode != 'mirror' or mode in read_acknowledgements(root):
        return True
    print('Approved dependency upstreams can see the request paths and timing in this mode.')
    if not yes('Acknowledge that approved mirror upstreams can see request paths and timing?'):
        return False

    # Record only under protected installation storage outside the current workspace.
    # The complete plan, including state and worktree scope, is checked before apply.
    if overlap(root, Path.cwd()):
        raise SetupError('Managed installation overlaps the workspace; relocate it or choose another workspace.')
    with installation_lock(root):
        accepted = read_acknowledgements(root) | {mode}
        with tempfile.NamedTemporaryFile(mode='w', dir=root, prefix='.network-acknowledgements-',
                                         delete=False) as record:
            staged = Path(record.name)
            try:
                json.dump(sorted(accepted), record)
                record.close()
                staged.replace(root / 'network-acknowledgements.json')
            finally:
                staged.unlink(missing_ok=True)
    return True


def choose_network(default, root):
    while True:
        mode = ask('Network mode', default, NETWORK_MODES)
        if acknowledge_network(mode, root):
            return mode
        print(mode.capitalize() + ' mode not acknowledged; choose the network mode again.')


def user_manager(env):
    """Whether a usable systemd user manager could start podman.socket."""
    if not shutil.which('systemctl'):
        return False
    try:
        run(['systemctl', '--user', 'show-environment'], env, capture=True)
        return True
    except SetupError:
        return False


def verified_endpoint(previous):
    """Return the first verified same-host Unix endpoint, without starting a service."""
    checked = set()
    for endpoint in (os.environ.get('CONTAINER_HOST'), previous['endpoint'], 'default'):
        if not endpoint:
            continue
        try:
            url = endpoint_url(endpoint)
            if not url or url in checked:
                continue
            checked.add(url)
            verify_socket(url, host_env({'endpoint': endpoint}))
            return endpoint
        except SetupError:
            continue
    return ''


def launch_service(previous):
    """Read-only: a same-host Unix service answers, or a user manager could start one."""
    return bool(verified_endpoint(previous)) or user_manager(os.environ.copy())


def confirm_unrestricted(saved):
    """Explain why only unrestricted networking can be prepared and require explicit consent."""
    restricted = 'Offline, mirror and provider networking need' if PROFILE.auth else 'Offline and mirror networking need'
    print('No same-host Podman launch service answers at CONTAINER_HOST, the saved endpoint or the default endpoint, '
          'and no usable systemd user manager can start one, as in a Podman machine distribution on WSL.')
    print(restricted + ' such a service, so only unrestricted networking can be prepared here: '
          'ordinary network access.')
    if saved and saved != 'unrestricted':
        print('The saved network mode ' + saved + ' cannot be kept without a launch service.')
    if not yes('Continue with unrestricted networking?'):
        raise SetupError('Unrestricted networking not confirmed; nothing was changed. ' + restricted
                         + ' a same-host Podman service: start one, or set CONTAINER_HOST to its unix:// endpoint, '
                         'then rerun setup (see docs/setup.md).')


def machine_path_label(label):
    if windows_entry() or os.environ.get('WRAPPER_MACOS_INSTALLATION'):
        return label + ' (inside the Linux Podman Machine)'
    return label


def seed_from_host_preferences(base, host_prefs):
    """On a fresh machine without guest setup.json, seed defaults from host preferences.json."""
    if host_prefs is None:
        return base
    seeded = dict(base)
    for key in ('network', 'auth', 'yolo', 'worktree', 'trust_ca', *BUDGETS):
        seeded[key] = host_prefs[key]
    if host_prefs['state_mode'] == 'isolated':
        seeded['state_dir'] = str(default_state_dir())
        seeded['config_dir'] = ''
    else:
        seeded['state_dir'] = ''
        seeded['config_dir'] = str(default_config_dir())
    print('Loaded portable wrapper preferences from ' + str(host_preferences_path())
          + ' (credentials are not auto-imported).')
    return seeded


def questionnaire(*, advanced=True):
    print(NAME + ' sandbox setup — no host packages will be installed. Ctrl+C cancels.')
    print('Podman must already be installed. Setup uses host Python 3 and GNU coreutils.')
    ambient = sorted(k for k in os.environ if k.startswith(PROFILE.env_prefix + '_') or k in
                     (PROFILE.config_dir_env, PROFILE.approval_bypass_env, 'CONTAINER_HOST', 'CONTAINER_CONNECTION')
                     if k)
    if ambient:
        print('Existing environment controls (values are not recorded): ' + ', '.join(ambient))
        print('Review choices below; setup checks use these choices. Explicit environment overrides apply on later launches.')
    source_preferences = SOURCE / 'setup.json'
    previous = load(source_preferences, migrate=True) if source_preferences.exists() else defaults()
    macos_root = os.environ.get('WRAPPER_MACOS_INSTALLATION')
    windows_root = os.environ.get('WRAPPER_WINDOWS_INSTALLATION') if windows_entry() else ''
    installation = absolute(windows_root) if windows_root else previous['installation']
    if macos_root:
        root = Path(absolute(macos_root))
    elif advanced:
        root = Path(path_question(machine_path_label('Protected native installation directory'), installation))
    else:
        root = Path(installation)
    old = current_release(root)
    host_prefs = None if old else load_host_preferences()
    previous = load(old / 'setup.json', migrate=True) if old else seed_from_host_preferences(defaults(root), host_prefs)
    if old and saved_delegation(read_preferences(old / 'setup.json')):
        print('The saved host Podman delegation was removed and will not be kept. Every session gets its own '
              'private container engine; add the images your tests need with --hull-toolchain add.')
    value = previous.copy()
    value['installation'] = str(root)
    if not advanced:
        saved_auth = previous['auth'] if old or host_prefs is not None else ''
        return basic_questionnaire(value, root, saved_auth), old
    # Restricted modes need a same-host service; without one that answers or
    # can be started, only unrestricted networking can be prepared.
    service = launch_service(previous)
    if not service:
        confirm_unrestricted(previous['network'] if old else '')
        value['network'] = 'unrestricted'
    elif PROFILE.auth:
        print('offline: no external network; mirror: approved read-only dependencies; '
              'provider: remote inference through approved hosts and the dependency mirror; '
              'unrestricted: ordinary network access.')
    else:
        print('offline: no external network; mirror: read-only approved dependencies; unrestricted: ordinary network access. '
              'The profile declares no authentication method, so provider mode is unavailable.')
    if service:
        value['network'] = choose_network(value['network'], root)
    default_auth = next(iter(PROFILE.auth), 'none')
    value['auth'] = 'none'
    if value['network'] in ('provider', 'unrestricted') and PROFILE.auth:
        print('; '.join(method + ' ' + item['description'] for method, item in PROFILE.auth.items())
              + '. No secret is requested here.')
        value['auth'] = ask('Authentication method', previous['auth'] if previous['auth'] != 'none' else default_auth, tuple(PROFILE.auth))
    print('shared exposes your selected host ' + NAME + ' credentials and shared ' + ', '.join(PROFILE.shared_dirs or ('no other',))
          + ' configuration. isolated starts a fresh private home; nothing is copied.')
    state = ask('State mode', 'isolated' if value['state_dir'] else 'shared', ('shared', 'isolated'))
    value['state_dir'] = value['config_dir'] = ''
    if state == 'isolated':
        value['state_dir'] = path_question(machine_path_label('Private isolated state directory'),
                                           previous['state_dir'] or str(default_state_dir()))
        if os.environ.get(PROFILE.config_dir_env) and not yes('A nonempty ' + PROFILE.config_dir_env + ' conflicts with isolation. Continue with isolated setup choices (unset it before normal launch)?'):
            raise SetupError('Choose shared state or unset ' + PROFILE.config_dir_env + ' and rerun setup.')
    else:
        selected = path_question(machine_path_label('Shared ' + NAME + ' configuration directory'),
                                 previous['config_dir'] or str(default_config_dir()))
        value['config_dir'] = selected
    if value['network'] == 'offline':
        value['auth'] = 'none'
    if PROFILE.approval_bypass_env:
        print('Permission bypass skips ' + NAME + ' approvals; it does not change network enforcement or grant Podman.')
        value['yolo'] = yes('Enable ' + NAME + ' permission bypass (YOLO)?', value['yolo'])
    else:
        value['yolo'] = False
    print('Worktree mode mounts the entire current directory parent read/write, including sibling projects.')
    value['worktree'] = yes('Use parent-directory worktree scope by default?', value['worktree'])
    resource_and_ca_questions(value, advanced=True)
    value['command'] = path_question(machine_path_label('Managed launch command path'), value['command'])
    needs_service = value['network'] != 'unrestricted'
    default_endpoint = value['endpoint'] if old else os.environ.get('CONTAINER_HOST') or ('default' if needs_service else 'local')
    # A saved local engine cannot serve a restricted mode, for example after an
    # unrestricted setup without a launch service.
    if needs_service and default_endpoint == 'local':
        default_endpoint = 'default'
    if not service:
        value['endpoint'] = 'local'
    else:
        print('The launch engine must be on this Linux host. Use default for the user socket, local for a local engine, or unix:///absolute/socket.')
    while service:
        value['endpoint'] = ask(machine_path_label('Podman launch endpoint'), default_endpoint)
        try:
            endpoint_url(value['endpoint'])
            if needs_service and value['endpoint'] == 'local':
                raise SetupError('This mode requires a same-host Unix service.')
            break
        except SetupError as error:
            print(error)
    if value['network'] in ('mirror', 'provider'):
        value['runtime_dir'] = path_question(machine_path_label('Private native egress runtime directory'), value['runtime_dir'])
    return value, old


def basic_questionnaire(value, root, saved_auth):
    value['network'] = 'provider' if PROFILE.auth else 'mirror'
    value['auth'] = (value['auth'] if value['auth'] in PROFILE.auth
                     else next(iter(PROFILE.auth), 'none'))
    value['endpoint'] = verified_endpoint(value)
    if not value['endpoint']:
        unavailable_basic_service()
    if not value['state_dir'] and not value['config_dir']:
        value['config_dir'] = str(default_config_dir())
    if value['state_dir'] and os.environ.get(PROFILE.config_dir_env):
        raise SetupError('Unset ' + PROFILE.config_dir_env + ' before using the saved isolated state, '
                         'or choose shared state in --hull-advanced-setup.')
    if PROFILE.prompt_for_provider and len(PROFILE.auth) > 1:
        methods = tuple(PROFILE.auth)
        default = saved_auth if saved_auth in PROFILE.auth else ''
        value['auth'] = ask('Provider (' + ', '.join(methods) + ')', default, methods)
    if not acknowledge_network(value['network'], root):
        raise SetupError('Setup cancelled before installation/image preparation: network mode not acknowledged.')
    value['yolo'] = bool(PROFILE.approval_bypass_env)
    resource_and_ca_questions(value, advanced=False)
    return value


SYSTEM_CA_BUNDLES = ('/etc/ssl/certs/ca-certificates.crt', '/etc/pki/tls/certs/ca-bundle.crt')


def system_ca_bundle():
    for candidate in SYSTEM_CA_BUNDLES:
        path = Path(candidate)
        if path.is_file() and os.access(path, os.R_OK):
            return candidate
    return SYSTEM_CA_BUNDLES[0]


def report_wsl_machine_resources():
    cpu_count = 0
    try:
        cpu_count = os.sysconf('SC_NPROCESSORS_ONLN')
    except (OSError, ValueError):
        pass

    memory = 'unavailable'
    try:
        meminfo = Path('/proc/meminfo').read_text(encoding='ascii')
        total = re.search(r'^MemTotal:[ \t]+([1-9][0-9]*)[ \t]+kB$', meminfo, re.MULTILINE)
        if total:
            memory = f'{int(total[1]) / 1024:.1f} MiB'
    except (OSError, ValueError):
        pass

    print(f'WSL 2 machine resources. Online CPUs: {cpu_count if cpu_count > 0 else "unavailable"}, '
          f'total memory: {memory}.')
    print('Set processors and memory in Windows WSL Settings or in the [wsl2] section of '
          r'%USERPROFILE%\.wslconfig. These settings apply to all WSL 2 distributions.')
    print('After changing the settings, restart WSL. Running wsl --shutdown stops all running WSL distributions.')


def resource_and_ca_questions(value, *, advanced):
    if windows_entry():
        report_wsl_machine_resources()
    print('Agent containers always run with memory, CPU and process budgets; they do not limit workspace or state storage.')
    print('Managed launches use these values unless overridden by an exported variable.')
    print('A restricted managed launch qualifies its effective settings when needed.')
    for name, label in BUDGET_QUESTIONS if advanced else BUDGET_QUESTIONS[:-1]:
        suffix = BUDGETS[name]
        default = value[name] if advanced else agent_budgets.DEFAULTS[suffix]
        while True:
            try:
                value[name] = agent_budgets.canonical(suffix, ask(label, default))
                break
            except agent_budgets.BudgetError:
                print('Invalid value: use ' + agent_budgets.FORMATS[suffix] + '.')
    print('Host CA trust mounts only one read-only CA bundle and changes TLS trust.')
    host_ca = os.environ.get('WRAPPER_HOST_CA_TRUST', '')
    if host_ca and host_ca not in ('0', '1'):
        raise SetupError('Invalid WRAPPER_HOST_CA_TRUST value; expected 0 or 1.')
    previous_bundle = value['ca_bundle']
    value['ca_bundle'] = ''
    if host_ca:
        value['trust_ca'] = host_ca == '1'
        print('Host CA trust (from Podman Machine setup): ' + ('enabled' if value['trust_ca'] else 'disabled') + '.')
        if value['trust_ca']:
            detected = system_ca_bundle()
            if advanced:
                value['ca_bundle'] = path_question(machine_path_label('CA bundle file'), previous_bundle or detected)
            else:
                value['ca_bundle'] = detected
        return
    value['trust_ca'] = yes('Trust a host CA bundle?', advanced and value['trust_ca'])
    if value['trust_ca']:
        default_ca = SYSTEM_CA_BUNDLES[0]
        if advanced:
            default_ca = previous_bundle or next(
                (path for path in SYSTEM_CA_BUNDLES if Path(path).is_file()), '')
        value['ca_bundle'] = path_question(machine_path_label('CA bundle file'), default_ca)


class Captured(str):
    """Captured standard output that also carries the command's standard error."""
    stderr = ''


def stderr_excerpt(data, *, lines=5, width=2048):
    """Bounded, printable-only tail of untrusted command diagnostics."""
    if isinstance(data, bytes):
        data = data.decode('utf-8', errors='replace')
    kept = (''.join(char for char in line if char.isprintable()).strip() for line in (data or '').splitlines())
    return [line[:width] for line in [line for line in kept if line][-lines:]]


def print_excerpt(data):
    for line in stderr_excerpt(data):
        print(PREFIX + 'smoke: ' + line, file=sys.stderr)


def run(command, env, *, capture=False, input=None, timeout=20, terminal=False, cwd=None, excerpt=False):
    command = list(map(str, command))
    # Login retains its controlling terminal. Other operator commands receive
    # their own process group, so cancellation cannot kill the setup itself.
    grouped = not terminal
    process = None
    try:
        process = subprocess.Popen(command, env=env, start_new_session=grouped, cwd=cwd,
                                   stdin=subprocess.PIPE if input is not None else None,
                                   stdout=subprocess.PIPE if capture else None,
                                   stderr=subprocess.PIPE if capture else None)
        stdout, stderr = process.communicate(input.encode() if input is not None else None, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        stop_child(process, grouped)
        raise SetupError('Setup operation timed out; inspect owned resources before retrying.') from error
    except OSError as error:
        if process is not None:
            stop_child(process, grouped)
        raise SetupError('Required host command could not be executed.') from error
    except BaseException:
        if process is not None:
            stop_child(process, grouped)
        raise
    if process.returncode:
        if capture and '--hull-qualify' in command and stderr:
            for line in stderr.decode(errors='replace').splitlines():
                if line.startswith(PREFIX + 'status='):
                    print(''.join(char for char in line[:2048] if char.isprintable()), file=sys.stderr)
        if capture and excerpt:
            print_excerpt(stderr)
        raise SetupError(f'Setup command failed (exit {process.returncode}): {command[0]} {command[1] if len(command) > 1 else ""}; check prerequisites and retry.')
    if not capture:
        return ''
    if not excerpt:
        return stdout.decode('utf-8')
    output = Captured(stdout.decode('utf-8'))
    output.stderr = stderr.decode('utf-8', errors='replace')
    return output


def stop_child(process, grouped):
    if not grouped and process.poll() is not None:
        return
    try:
        if grouped:
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
    except ProcessLookupError:
        pass
    try:
        process.communicate(timeout=25)  # Allow the wrapper's owned 20-second shutdown.
    except subprocess.TimeoutExpired:
        pass
    finally:
        # The leader may have exited before timeout, or descendants may close
        # the pipes in response to TERM without exiting. Finish the owned group
        # even when communicate() has already reaped the leader.
        try:
            if grouped:
                os.killpg(process.pid, signal.SIGKILL)
            elif process.poll() is None:
                process.kill()
        except ProcessLookupError:
            pass
    try:
        process.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        # A descendant that escaped the group can still hold a pipe open.
        # Preserve the primary timeout/interruption and bound local teardown.
        for pipe in (process.stdin, process.stdout, process.stderr):
            if pipe is not None:
                pipe.close()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            print(PREFIX + 'setup child cleanup could not be confirmed.', file=sys.stderr)


def record(command, env):
    output = run(command, env, capture=True)
    line = output[:-1] if output.endswith('\n') else output
    if not line or '\n' in line or '\r' in line:
        raise SetupError('Invalid Podman response: exactly one record is required.')
    return line


def host_env(value):
    env = os.environ.copy()
    env.pop('CONTAINER_CONNECTION', None)
    env.pop(PROFILE.env('MAINTENANCE'), None)
    endpoint = endpoint_url(value['endpoint'])
    if endpoint:
        env['CONTAINER_HOST'] = endpoint
    else:
        env.pop('CONTAINER_HOST', None)
    return env


def verify_engine(env, restricted):
    try:
        output = record(['podman', 'info', '--format', '{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.ServiceIsRemote}}'], env)
    except SetupError as error:
        raise SetupError('Cannot verify Podman. Run podman info as this non-root user; check its service, /etc/subuid, /etc/subgid, newuidmap/newgidmap and rootless networking prerequisites. Setup does not install or repair them.') from error
    if output not in ('true linux false', 'true linux true'):
        raise SetupError('A verified Linux rootless Podman engine is required.')
    if output.endswith('true') and not env.get('CONTAINER_HOST', '').startswith('unix:///'):
        raise SetupError('Remote operation requires an explicit same-host Unix endpoint.')
    if restricted:
        if not output.endswith('true'):
            raise SetupError('Restricted mode requires the verified same-host Unix launch service.')
        backend = record(['podman', 'info', '--format', '{{.Host.NetworkBackend}}'], env)
        version = record(['podman', 'version', '--format', '{{.Server.Version}}'], env)
        host = json.loads(run(['podman', 'info', '--format', '{{json .Host}}'], env, capture=True))
        try:
            platform_rules.validate(host, version, backend, env.get('CONTAINER_HOST', ''), output)
        except platform_rules.PlatformError as error:
            raise SetupError('Unsupported restricted platform [status=ineligible]: ' + str(error) + '. No automatic fallback or security-policy change is allowed.') from error


def verify_socket(url, env):
    path = Path(url[7:])
    try:
        # Python before 3.12 raises instead of returning False, for example for a
        # socket in another user's runtime directory.
        usable = path.is_socket() and os.access(path, os.R_OK | os.W_OK)
    except OSError:
        usable = False
    if not usable:
        raise SetupError('The selected Podman Unix socket is not accessible.')
    output = record(['podman', '--remote', '--url', url, 'info', '--format', '{{.Host.Security.Rootless}} {{.Host.RemoteSocket.Path}}'], env)
    rootless, separator, host_path = output.partition(' ')
    # Podman 5 reports the service socket as a unix:// URL; earlier releases report the bare path.
    host_path = host_path.removeprefix('unix://')
    # The reported path is a bind source: never the host root, and never a visible
    # non-socket. A path not visible here is the remapped case of a containerized caller.
    usable = (host_path.startswith('/') and host_path.strip('/') != ''
              and (not os.path.lexists(host_path) or Path(host_path).is_socket()))
    if rootless != 'true' or not separator or not usable:
        raise SetupError('The exact Podman socket must serve a rootless engine and report a usable absolute host socket path.')


def manual_service(url):
    socket = Path(url[7:])
    print('No verified user service is available. In a host terminal, as the same non-root user:')
    print('  # The runtime directory must already be caller-owned, mode 0700, on native Linux storage.')
    print('  # If /run/user/<uid> is missing, ask the administrator to prepare a proper login runtime directory.')
    print('  install -d -m 0700 -- ' + shlex.quote(str(socket.parent)))
    print('  podman system service --time=0 ' + shlex.quote(url))
    print('Leave that foreground service running; rerun setup in another terminal with the same runtime directory.')


def unavailable_basic_service():
    if windows_entry() or os.environ.get('WRAPPER_MACOS_INSTALLATION'):
        print('Verify the selected Podman Machine is running and its rootless service is ready inside the machine.')
    else:
        print('Start a same-host rootless Podman service or set CONTAINER_HOST to its unix:// endpoint.')
    raise SetupError('No verified same-host Podman launch service is available for basic setup. '
                     'See docs/setup.md or use --hull-advanced-setup for service and network options.')


def prepare_service(value, changes, *, advanced=True):
    env = host_env(value)
    url = endpoint_url(value['endpoint'])
    if url:
        try:
            verify_socket(url, env)
        except SetupError:
            if not advanced:
                unavailable_basic_service()
            default_url = endpoint_url('default')
            manager = url == default_url and user_manager(env)
            if manager and yes('Enable and start persistent systemd user podman.socket (no application delegation is implied)?'):
                # Track the attempted persistent change even if systemctl partly succeeds.
                changes.append('User podman.socket enable/start was requested; inspect systemctl --user status podman.socket.')
                run(['systemctl', '--user', 'enable', '--now', 'podman.socket'], env)
                verify_socket(url, env)
            else:
                manual_service(url)
                raise SetupError('Sandbox incomplete: start or select a working same-host Unix service, then rerun setup.')
    verify_engine(env, value['network'] != 'unrestricted')
    return env


def check_prerequisites():
    if os.getuid() == 0:
        raise SetupError('Run setup as the non-root user who will use this sandbox.')
    if not shutil.which('podman'):
        raise SetupError('Podman is required on the host. Install it and its rootless prerequisites before rerunning setup; setup installs no packages.')
    if os.environ.get('CONTAINER_CONNECTION'):
        raise SetupError('Named connections are unsupported; unset CONTAINER_CONNECTION and use a same-host Unix endpoint.')
    if os.environ.get('CONTAINER_HOST'):
        endpoint_url(os.environ['CONTAINER_HOST'])
    for name in ('bash', 'readlink', 'stat', 'timeout', 'sha256sum'):
        if not shutil.which(name):
            raise SetupError(f'Host prerequisite missing: {name}; complete host setup before continuing.')
    if 'GNU coreutils' not in run(['timeout', '--version'], os.environ.copy(), capture=True):
        raise SetupError('GNU timeout with kill-after support is required.')


def planned_paths(value):
    # Validate before asking for mutation consent. Missing directories are not created yet.
    root = installation_directory(value['installation'])
    trusted(value['command'], missing=True)
    if overlap(root, value['command']):
        raise SetupError('Place the managed command outside the installation root.')
    env = runtime_environment(value, root, overrides=False)
    protect_mounts(value, env)
    if os.environ.get('WRAPPER_MACOS_INSTALLATION'):
        sys.path.insert(0, str(SOURCE / 'launcher/macos'))
        from guest import SHARES, mount_at, native_path
        host_root = host_sandbox_dir()
        try:
            for path in (root, value['command'], value['runtime_dir'], value['ca_bundle']):
                if path:
                    native_path(path)
            for index, path in enumerate(writable_mounts(env)[1:]):
                if not path:
                    continue
                if host_root is not None and same_or_inside(Path(path).resolve(), host_root.resolve()):
                    is_shared_dir = (not value['state_dir']) and (index > 0)
                    if not allowed_host_sandbox_mount(path, host_root, is_shared_dir=is_shared_dir):
                        raise SetupError('State path overlaps protected host sandbox control or sibling paths: ' + str(path))
                    trusted(path, missing=True)
                    mounted = mount_at(path)
                    if mounted['fstype'] not in SHARES or 'rw' not in mounted['options'].split(','):
                        raise SetupError('Host-backed state path must reside on a writable shared Podman Machine mount: ' + str(path))
                else:
                    native_path(path)
        except ValueError as error:
            raise SetupError(str(error)) from None
    prepare_state(env)
    if value['network'] in ('mirror', 'provider'):
        private(value['runtime_dir'])
    if value['trust_ca'] and (not Path(value['ca_bundle']).is_file() or not os.access(value['ca_bundle'], os.R_OK)):
        raise SetupError('The selected CA bundle must be a readable regular file: ' + value['ca_bundle'])
    for name in MANIFEST:
        path = SOURCE / name
        if path.is_symlink() or not path.is_file():
            raise SetupError('Installation input missing or symlinked: ' + name)
        refuse_carriage_return(name, path.read_bytes())
    return root


def refuse_carriage_return(name, data):
    # A checkout converted to CRLF (Git for Windows with core.autocrlf=true)
    # would install scripts that Bash cannot run.
    if b'\r' in data:
        raise SetupError('Installation input has CRLF line endings: ' + name + '. Release files must use LF, '
                         'as the repository .gitattributes requires. In a checkout without local changes run '
                         'git rm -r -q --cached . && git reset --hard, or clone the repository again.')


def image_identity(name, env):
    result = subprocess.run(['podman', 'image', 'exists', name], env=env, timeout=20,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode == 1:
        return ''
    if result.returncode != 0:
        raise SetupError('Cannot inspect image; engine errors do not authorize a build.')
    identity = record(['podman', 'image', 'inspect', '--format', '{{.Id}}', name], env)
    if not IMAGE_ID.fullmatch(identity):
        raise SetupError('Image inspection did not return a full immutable image ID.')
    return identity


def image_product_label(name, env):
    """Return the io.hull.product label of an existing image, or '' when absent."""
    output = run(['podman', 'image', 'inspect', '--format', '{{json .Labels}}', name], env, capture=True)
    line = output[:-1] if output.endswith('\n') else output
    if not line or '\n' in line or '\r' in line:
        raise SetupError('Invalid Podman response: expected a single image labels record.')
    try:
        labels = json.loads(line)
    except ValueError:
        raise SetupError('Invalid Podman image labels response.') from None
    if labels is None:
        return ''
    if not isinstance(labels, dict):
        raise SetupError('Invalid Podman image labels response.')
    value = labels.get(PRODUCT_LABEL, '')
    return value if isinstance(value, str) else ''


def reusable_product_image(name, env):
    """Return an existing image ID only when its io.hull.product label matches this profile."""
    identity = image_identity(name, env)
    if not identity or image_product_label(identity, env) != PROFILE.name:
        return ''
    return identity


def require_native_image(name, env):
    reported = record(['podman', 'image', 'inspect', '--format', '{{.Os}} {{.Architecture}}', name], env)
    operating_system, _, image_arch = reported.partition(' ')
    native_arch = platform_rules.linux_architecture(os.uname().machine)
    if not native_arch or operating_system != 'linux' or platform_rules.linux_architecture(image_arch) != native_arch:
        raise SetupError(f'Image {name} has no verified native Linux {os.uname().machine} variant '
                         f'(Podman reported {reported!r}).')


def build_image(release, recipe, tag, env, ca_bundle='', *, selinux=False):
    # Pull the recipe's exact base before --pull=never builds. No pin substitutions.
    recipe_path = release / recipe
    bases = re.findall(r'^FROM\s+(\S+)', recipe_path.read_text(), re.MULTILINE)
    for base in bases:
        if not image_identity(base, env):
            try:
                run(['podman', 'pull', base], env, timeout=None)
            except SetupError as error:
                raise SetupError(f'Cannot acquire pinned base {base} for native Linux {os.uname().machine}.') from error
        require_native_image(base, env)
    # The opted-in host CA bundle verifies build-time package fetches as a build
    # secret; it is mounted only for the RUN step and never stored in a layer.
    # Stage a private 0400 copy in a fresh directory (labeled on SELinux hosts)
    # so custom host CA files work without relabeling the operator's file.
    with ExitStack() as stack:
        secret = []
        if ca_bundle:
            stage = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='.' + PROFILE.name + '-ca-')))
            if any(ch in str(stage) for ch in ':,\r\n'):
                raise SetupError(f'Unsafe temporary staging directory (contains forbidden delimiter): {stage}')
            if selinux and not container_accessible(stage):
                label_for_containers(stage)
            staged = stage / 'build-ca.pem'
            try:
                data = Path(ca_bundle).read_bytes()
            except OSError as error:
                raise SetupError(f'Cannot read the host CA bundle {ca_bundle}: {error}') from None
            staged.write_bytes(data)
            staged.chmod(0o400)
            secret = ['--secret', 'id=build-ca,src=' + str(staged)]
        # Label every shared-recipe setup image with this product's name so each
        # wrapper gets its own image ID while sharing filesystem layers on disk
        # (isolate-wrapper-setup-images, design D1).
        run(['podman', 'build', '--pull=never', *secret, '--label', PRODUCT_LABEL + '=' + PROFILE.name,
             '--tag', tag, '--file', recipe_path, recipe_path.parent], env, timeout=None)
    identity = image_identity(tag, env)
    if not identity:
        raise SetupError('Built image is unavailable after preparation.')
    require_native_image(identity, env)
    return identity


def build_runtime(release, tag, env, ca_bundle=''):
    # Every runtime is built by the wrapper's build-only operation, which keeps
    # the agent's build arguments and the build-inputs-hash label. It starts no
    # session; the mode only admits it. The
    # wrapper receives the trust selection and bundle explicitly and passes the
    # bundle to its own build as a build secret; without trust it gets none.
    run(['bash', release / PROFILE.wrapper, '--hull-build'],
        env | {PROFILE.env('NETWORK'): 'unrestricted', PROFILE.env('IMAGE'): tag,
               PROFILE.env('TRUST_HOST_CA'): '1' if ca_bundle else '0',
               PROFILE.env('CA_BUNDLE'): ca_bundle}, input='', timeout=None)
    identity = image_identity(tag, env)
    if not identity:
        raise SetupError('Built image is unavailable after preparation.')
    return identity


def copy_inputs(release):
    for name in MANIFEST:
        # Checked again on the copied bytes: the checkout may change after planned_paths.
        data = (SOURCE / name).read_bytes()
        refuse_carriage_return(name, data)
        target = release / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o700 if name.endswith('.sh') else 0o600 if name.endswith('default.json') else 0o644)


def dispatcher(root, *, legacy=False):
    # Only a shell-quoted, validated installation path is interpolated as code.
    return ('#!/usr/bin/env bash\nset -Eeuo pipefail\n'
            '# Managed by ' + PROFILE.name + ' setup.\n'
            'installation=' + shlex.quote(str(root)) + '\n'
            'for arg in "$@"; do\n'
            '    if [[ "$arg" == --hull-help ]]; then\n'
            '        exec /bin/bash "$installation/current/' + PROFILE.wrapper + '" --hull-help\n'
            '    fi\n'
            'done\n'
            'exec python3 -I "$installation/current/setup/launch.py" '
            + ('' if legacy else '--managed-launcher "${BASH_SOURCE[0]}" ')
            + '"$@"\n')


@contextmanager
def installation_lock(root):
    installation_directory(root, create=True)
    lock = root / '.setup.lock'
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError as error:
        raise SetupError('Setup busy: .setup.lock exists. Check for a running setup; remove a stale empty lock only after confirming no setup is active.') from error
    try:
        yield
    finally:
        lock.rmdir()


def owned_command(command, root):
    if command.is_symlink():
        raise SetupError('Refusing a symlink at the managed command path; choose another path.')
    if command.exists() and (not command.is_file() or command.stat().st_uid != os.getuid()
                             or command.read_text() not in (dispatcher(root), dispatcher(root, legacy=True))):
        raise SetupError('An unrelated file occupies the command path; choose another path.')


def activate(root, release, command):
    owned_command(command, root)
    trusted(command.parent, missing=True)
    previous = current_release(root)
    previous_command = Path(load(previous / 'setup.json', migrate=True)['command']) if previous else None
    previous_exists = previous_command is not None and (previous_command.exists() or previous_command.is_symlink())
    if previous_exists:
        trusted(previous_command)
        owned_command(previous_command, root)
    retire = (previous_command is not None and previous_command.resolve() != command.resolve()
              and previous_exists)
    old = os.readlink(root / 'current') if (root / 'current').is_symlink() else None
    token = uuid.uuid4().hex
    pointer = root / ('.current.' + token)
    command_temp = command.parent / ('.' + PROFILE.name + '.' + token)
    command_backup = command.parent / ('.' + PROFILE.name + '.previous.' + token)
    changed = False
    published = False
    upgrade = command.exists() and command.read_text() == dispatcher(root, legacy=True)
    try:
        os.symlink(str(release.relative_to(root)), pointer)
        # Upgrade recognized legacy dispatchers so every launch identifies its
        # actual entry path. Unrelated command files are never overwritten.
        if not command.exists() or upgrade:
            old_umask = os.umask(0o077)
            try:
                command.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            finally:
                os.umask(old_umask)
            with command_temp.open('x') as output:
                output.write(dispatcher(root))
            command_temp.chmod(0o700)
        if upgrade:
            os.link(command, command_backup)
        os.replace(pointer, root / 'current')
        changed = True
        if command_temp.exists():
            if upgrade:
                owned_command(command, root)
                os.replace(command_temp, command)
            else:
                # A hard link publishes without overwriting a competing file.
                os.link(command_temp, command)
            published = True
        if retire:
            # Obsolete managed scripts must not remain host entry points that a
            # later workspace can overwrite. Do this only after publication;
            # failure rolls the new pointer/command back, preserving the old one.
            owned_command(previous_command, root)
            previous_command.unlink()
    except BaseException:
        if changed:
            if old is None:
                (root / 'current').unlink()
            else:
                if pointer.is_symlink():
                    pointer.unlink()
                os.symlink(old, pointer)
                os.replace(pointer, root / 'current')
        if published:
            if upgrade:
                os.replace(command_backup, command)
            else:
                command.unlink()
        raise
    finally:
        pointer.unlink(missing_ok=True)
        command_temp.unlink(missing_ok=True)
        command_backup.unlink(missing_ok=True)


def seccomp_default(env):
    """The engine host's default seccomp profile path, as the engine reports it."""
    try:
        result = subprocess.run(['podman', 'info', '--format', '{{.Host.Security.SECCOMPProfilePath}}'], env=env,
                                capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SetupError('Cannot query the engine host\'s default seccomp profile: ' + str(error)) from None
    if result.returncode:
        raise SetupError('Cannot query the engine host\'s default seccomp profile: ' + result.stderr.strip()[-200:])
    return result.stdout.removesuffix('\n')


def prepare_engine(value, previous, release, env, images, refresh, changes, owned):
    """The session container engine image and its seccomp profile, in every mode (design D3, D4)."""
    maintenance = env | {PROFILE.env('MAINTENANCE'): '1'}
    tag = PROFILE.image('engine', 'setup-' + release.name)
    identity = engine.inputs_identity(release)
    reuse = '' if refresh else images.get('engine', '')
    owned.append(tag)
    if reuse and previous and previous['engine_sources_sha256'] == identity:
        require_native_image(reuse, env)
        run(['podman', 'tag', reuse, tag], maintenance)
        built = reuse
    else:
        changes.append('Engine build requested: ' + tag)
        built = build_image(release, 'launcher/engine/Containerfile', tag, maintenance)
    changes.append('Prepared engine image tag: ' + tag)
    # The engine host's default profile; the engine allows only the hostname calls more.
    source = seccomp_default(env)
    if not source.startswith('/') or '\n' in source:
        raise SetupError('The engine host reports no default seccomp profile path; the container engine '
                         'profile is derived from it.')
    try:
        value['engine_seccomp_sha256'] = engine.write_seccomp(source, release / engine.SECCOMP)
    except engine.EngineError as error:
        raise SetupError(str(error)) from None
    value['engine_image'], value['engine_sources_sha256'] = built, identity


def prepare_artifacts(value, previous, release, env, images, refresh, changes, owned_tags=None, *, selinux=False):
    # owned_tags collects the tags named after this candidate release, which only
    # this run creates; setup removes them when the candidate is not activated.
    owned = owned_tags if owned_tags is not None else []
    maintenance = env | {PROFILE.env('MAINTENANCE'): '1'}
    candidate_tag = PROFILE.image('agent', 'setup-' + release.name)
    runtime = '' if refresh else images['runtime']
    owned.append(candidate_tag)
    if runtime:
        require_native_image(runtime, env)
        run(['podman', 'tag', runtime, candidate_tag], maintenance)
    else:
        changes.append('Runtime build requested; intermediate build images may remain under ' + candidate_tag)
        runtime = build_runtime(release, candidate_tag, maintenance,
                                value['ca_bundle'] if value['trust_ca'] else '')
    changes.append('Prepared runtime image tag: ' + candidate_tag)
    value['image'], value['image_id'] = candidate_tag, runtime
    prepare_engine(value, previous, release, env, images, refresh, changes, owned)
    if value['network'] == 'unrestricted':
        value['proxy_image'] = value['toolchain_image'] = value['guard_sources_sha256'] = ''
        return
    (release / 'network/bin').mkdir(mode=0o700)
    identity = source_identity(release)
    can_reuse_guard = (not refresh and previous and previous['guard_sources_sha256'] == identity
                       and images.get('guard_release'))
    if can_reuse_guard:
        old = Path(images['guard_release'])
        run(['python3', '-I', old / 'network/control.py', 'preflight', '--installation', old], env)
        for name in (GUARD, GUARD + '.sha256'):
            shutil.copyfile(old / 'network/bin' / name, release / 'network/bin' / name)
        (release / 'network/bin' / GUARD).chmod(0o500)
    else:
        # Like the runtime and engine, an existing toolchain image that compiles the
        # guard gets the candidate's tag, so the release's tags name every image it
        # used (design D1 of protect-shared-setup-images).
        toolchain_tag = PROFILE.image('toolchain', 'setup-' + release.name)
        toolchain = '' if refresh else images['toolchain']
        owned.append(toolchain_tag)
        if toolchain:
            require_native_image(toolchain, env)
            run(['podman', 'tag', toolchain, toolchain_tag], maintenance)
        else:
            changes.append('Toolchain build requested: ' + toolchain_tag)
            toolchain = build_image(release, 'network/guard-build.Containerfile', toolchain_tag, maintenance,
                                    value['ca_bundle'] if value['trust_ca'] else '', selinux=selinux)
        changes.append('Prepared toolchain image tag: ' + toolchain_tag)
        value['toolchain_image'] = toolchain
        run(['bash', release / 'network/build-guard.sh', release / 'network/bin'],
            maintenance | {'HULL_GUARD_TOOLCHAIN': toolchain,
                           'HULL_GUARD_SETUP_CIDFILE': str(release / 'network/bin' / ('.setup-guard.' + uuid.uuid4().hex))}, timeout=None)
    value['guard_sources_sha256'] = identity
    if value['network'] in ('mirror', 'provider'):
        # A reused proxy image gets the candidate's tag too: other wrappers' setups
        # may name the same image, and its older tags look stale.
        proxy_tag = PROFILE.image('proxy', 'setup-' + release.name)
        proxy = '' if refresh else images['proxy']
        owned.append(proxy_tag)
        if proxy:
            require_native_image(proxy, env)
            run(['podman', 'tag', proxy, proxy_tag], maintenance)
        else:
            changes.append('Proxy build requested: ' + proxy_tag)
            proxy = build_image(release, 'network/Containerfile', proxy_tag, maintenance)
        changes.append('Prepared proxy image tag: ' + proxy_tag)
        value['proxy_image'] = proxy
    else:
        value['proxy_image'] = ''


def selinux_enabled(env):
    """Whether the verified engine confines containers with SELinux."""
    output = record(['podman', 'info', '--format', '{{.Host.Security.SELinuxEnabled}}'], env)
    if output not in ('true', 'false'):
        raise SetupError('The Podman engine reported an unverifiable SELinux state.')
    return output == 'true'


def container_labels(value, root):
    """Wrapper-owned directories sessions mount that confined containers cannot use yet.

    These are the planned state directories, the toolchain library, existing
    toolchain state subdirectories under ``<shared_dirs_base>/.config/hull-toolchain-state``,
    and any existing guest cache roots ``${XDG_CACHE_HOME:-$HOME/.cache}/hull/projects``
    and ``${XDG_CACHE_HOME:-$HOME/.cache}/hull/mirror``
    (design D4 of support-enforcing-selinux-sessions, D6 of storage-classes-foundation,
    D5 of trusted-mirror-cache);
    operator workspaces are never listed. A missing planned directory is listed
    unless its filesystem has a fixed context.
    """
    env = runtime_environment(value, root, overrides=False)
    paths = [*writable_mounts(env)[1:], toolchains.library_path(env)]
    tc_state = toolchains.state_area(env)
    if tc_state.is_dir() and not tc_state.is_symlink():
        for child in sorted(tc_state.iterdir()):
            if child.is_dir() and not child.is_symlink():
                paths.append(child)
    cache_base = Path(env.get('XDG_CACHE_HOME') or Path(env['HOME']) / '.cache')
    hull_cache = cache_base / 'hull'
    if not cache_base.is_symlink() and not hull_cache.is_symlink():
        for name in ('projects', 'mirror'):
            guest_cache = hull_cache / name
            if guest_cache.is_dir() and not guest_cache.is_symlink():
                paths.append(guest_cache)
    return [path for path in dict.fromkeys(paths) if not container_accessible(path)]


@contextmanager
def scratch_workspace():
    # Setup containers never mount the caller's current directory, which may be
    # a refused sensitive workspace such as the home directory. The extra level
    # keeps the worktree-mode parent private too.
    # It lives under the caller's cache directory: bind sources must exist at
    # the same path for the engine, which a private /tmp may not provide.
    cache = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.' + PROFILE.name + '-setup-', dir=cache) as base:
        workspace = Path(base) / 'workspace'
        workspace.mkdir(mode=0o700)
        yield workspace


def engine_delegation(env):
    # (delegated controllers, cgroup manager, kernel) of the verified engine. Only the
    # systemd cgroup manager applies rootless cgroup limits; cgroupfs delegates none.
    controllers = record(['podman', 'info', '--format', '{{.Host.CgroupControllers}}'], env)
    manager = record(['podman', 'info', '--format', '{{.Host.CgroupManager}}'], env)
    kernel = record(['podman', 'info', '--format', '{{.Host.Kernel}}'], env)
    try:
        return agent_budgets.delegated(controllers, manager), manager, kernel
    except agent_budgets.ControllerError:
        raise SetupError('The Podman engine reported an unverifiable cgroup controller list or cgroup manager.') from None


def engine_enforced(env):
    # Budgets are enforced only for controllers the verified engine delegates.
    return agent_budgets.enforced(engine_delegation(env)[0])


def engine_process(env):
    # The process budget falls back to the process rlimit when pids is not delegated
    # and the engine kernel counts it per container: (mechanism, manager).
    delegated, manager, kernel = engine_delegation(env)
    return agent_budgets.process_mechanism(delegated, kernel), manager


def process_notice(kind, mechanism, kernel, limit, manager='systemd'):
    reason = agent_budgets.cgroup_reason('pids', manager)
    if mechanism == 'rlimit':
        user = 'session' if kind == 'agent' else 'proxy'
        return (f'{kind} process budget enforced through the process rlimit ({limit} tasks of the {user} user, '
                'threads included): ' + reason)
    return f'{kind} process budget not enforced: {reason}; ' + agent_budgets.fallback_reason(kernel)


def expected_budgets(value):
    record = agent_budgets.normalize({suffix: value[name] for name, suffix in BUDGETS.items()})
    return [str(record[key]) for key in ('memory', 'nano_cpus', 'pids')]


def smoke(value, release, selinux=False):
    with scratch_workspace() as workspace:
        # The disposable workspace (and its worktree-mode parent) must be usable by
        # confined containers; it is removed with the label afterwards.
        if selinux and not container_accessible(workspace.parent):
            label_for_containers(workspace.parent, recursive=True)
        smoke_in(value, release, workspace)


def smoke_in(value, release, workspace):
    env = runtime_environment(value, release, overrides=False)
    protect_mounts(value, env, workspace=workspace)
    if value['network'] != 'unrestricted':
        output = run(['bash', str(release / PROFILE.wrapper), '--hull-qualify'],
                     env, capture=True, timeout=360, cwd=workspace)
        if output.splitlines().count('HULL_QUALIFICATION_OK') != 1:
            raise SetupError('Installed sandbox qualification did not confirm readiness.')
        statuses=[line.split('=',1)[1] for line in output.splitlines()
                  if line.startswith('HULL_QUALIFICATION_STATUS=')]
        if len(statuses)!=1 or statuses[0] not in ('locally-qualified','release-measured'):
            raise SetupError('Installed sandbox qualification status is invalid.')
        print('Sandbox qualification: ' + statuses[0])
        if statuses[0]=='locally-qualified':
            print('This installation passed local enforcement checks; its combination is not release-measured. SELinux/AppArmor compatibility is not guaranteed.')
    script = (release / 'setup/smoke.py').read_text()
    smoke_args = [value['network'], '1' if value['trust_ca'] else '0', PROFILE.home,
                  PROFILE.config_dir_env, PROFILE.command, *expected_budgets(value),
                  ','.join(engine_enforced(env)), *engine_process(env)]
    program = ('set -Eeuo pipefail\npython3 - ' + ' '.join(map(shlex.quote, smoke_args))
               + " <<'HULL_SETUP_SMOKE'\n" + script + '\nHULL_SETUP_SMOKE\n')
    args = ['bash', str(release / PROFILE.wrapper), '--hull-shell']
    if value['worktree']:
        args.append('--hull-git-worktree')
    output = run(args, env, capture=True, input=program, timeout=90, cwd=workspace, excerpt=True)
    if output.splitlines().count('HULL_SETUP_SMOKE_OK') != 1:
        print_excerpt(getattr(output, 'stderr', ''))
        raise SetupError('Installed sandbox smoke check did not confirm readiness.')


def powershell_word(text):
    # An argument as PowerShell passes it on: bare when that is safe, otherwise
    # single-quoted with doubled quotes. ':' and ',' change PowerShell parsing.
    if text != '--' and re.fullmatch(r'[A-Za-z0-9_./=@%+-]+', text):
        return text
    return "'" + text.replace("'", "''") + "'"


def authenticate(value, release, *, offer_login=True):
    # Offline sessions reach no provider, and a profile without methods has none.
    status = 'not applicable' if value['network'] == 'offline' or value['auth'] == 'none' else 'pending'
    if status == 'not applicable':
        return status
    # From the Windows entry, the next steps run in PowerShell with <name>.ps1,
    # not with the managed command in the distribution.
    windows = windows_entry()
    entry = PROFILE.name + '.ps1'
    command = entry if windows else shlex.quote(macos_command() or value['command'])
    method = value['auth']
    item = PROFILE.auth[method]
    if 'login_args' in item:
        login = item['login_args']
        # Empty login arguments: the agent has no login command, so sign-in
        # happens in its own interactive session.
        interactive = not login
        print('Existing shared account credentials may already be usable. Login is optional and runs inside the selected sandbox.')
        question = ('Run ' + NAME + ' ' + method + ' sign-in now? It opens ' + NAME + ' interactively; exit it when signed in.'
                    if interactive else 'Run ' + NAME + ' ' + method + ' login now?')
        if offer_login and yes(question):
            try:
                # Inherit the terminal directly. Do not capture/log login output.
                args = ['bash', release / PROFILE.wrapper]
                if value['worktree']:
                    args.append('--hull-git-worktree')
                with scratch_workspace() as workspace:
                    run([*args, *login], runtime_environment(value, release, overrides=False),
                        timeout=None, terminal=True, cwd=workspace)
                status = ('verified (' + NAME + ' ' + method + ' interactive sign-in session exited successfully; no model request tested)'
                          if interactive else 'verified (' + NAME + ' ' + method + ' login succeeded; no model request tested)')
            except (SetupError, KeyboardInterrupt):
                print('Login did not complete; the installed sandbox is still ready.')
        if status == 'pending':
            if interactive:
                print('Next authentication action: ' + command
                      + ' (sign in inside the interactive session, or reuse your selected existing account state).')
            else:
                quote = powershell_word if windows else shlex.quote
                print('Next authentication action: ' + command + ' ' + ' '.join(map(quote, login))
                      + ' (or reuse your selected existing account state).')
    if 'credential_env' in item:
        if windows:
            print('Authentication pending. Set $env:' + item['credential_env'] + " = '...' in PowerShell before "
                  + entry + '; no key is stored by setup.')
        else:
            print('Authentication pending. Supply ' + item['credential_env']
                  + ' using the existing runtime environment mechanism; no key is stored by setup.')
        if value['network'] == 'unrestricted':
            print('The current direct API-key forwarding mechanism is provider mode; select provider/' + method
                  + ' for environment-key forwarding, or configure ' + NAME + ' credentials explicitly.')
    return status


def release_owned_tags(tags, env, changes):
    """Remove the tags an abandoned candidate created; keep every other name and all images."""
    for tag in tags:
        try:
            identity = image_identity(tag, env)
            if not identity:
                continue
            run(['podman', 'untag', tag, tag], env)
            # The effects listed for this tag no longer apply.
            changes[:] = [change for change in changes if not change.endswith(tag)]
            changes.append('Removed the tag of the abandoned candidate: ' + tag)
            if record(['podman', 'image', 'inspect', '--format', '{{len .RepoTags}}', identity], env) == '0':
                changes.append('Image ' + identity + ' has no name left; remove it with podman image rm ' + identity)
        except SetupError as error:
            changes.append('Could not remove the tag of the abandoned candidate ' + tag + ': ' + str(error))


def run_toolchain_verify(release, name, env):
    """One toolchain check with the new release's own toolchain command."""
    command = [sys.executable, '-I', str(release / 'setup/toolchains.py'), 'verify', name]
    try:
        return subprocess.run(command, env=env, capture_output=True, text=True, timeout=TOOLCHAIN_VERIFY_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(command, 1, '', str(error))


def reverify_toolchains(value, release):
    """Recheck installed toolchains verified on another base, after the release is selected (design D9).

    A passing check records the new base, so default toolchains keep their
    environment; a failure is reported and never changes the setup result.
    """
    env = runtime_environment(value, release, overrides=False)
    try:
        library = toolchains.library_path(env)
        if not library.is_dir():
            return
        base = toolchains.base_reference(release)
        stale = sorted(name for name, item in toolchains.installed(library).items()
                       if not isinstance(item.get('verified'), dict) or item['verified'].get('base') != base)
    except (SetupError, OSError, ValueError) as error:
        print('Toolchains not re-verified: ' + str(error))
        return
    if not stale:
        return
    print('Re-verifying toolchains checked on another base image: ' + ', '.join(stale))
    for name in stale:
        result = run_toolchain_verify(release, name, env)
        if result.returncode == 0:
            print('  ' + name + ': verified on the new base')
            continue
        lines = (result.stderr or result.stdout or '').strip().splitlines()
        reason = lines[0][:300] if lines else 'status ' + str(result.returncode)
        print('  ' + name + ': check failed (' + reason + '); new sessions give it no default environment until '
              '--hull-toolchain verify ' + name + ' succeeds')


def run_toolchain_restore(release, env):
    """Run --hull-toolchain restore using the activated release."""
    command = [sys.executable, '-I', str(release / 'setup/toolchains.py'), 'restore']
    try:
        return subprocess.run(command, env=env, timeout=None)
    except OSError as error:
        print('Toolchain restore failed: ' + str(error))
        return subprocess.CompletedProcess(command, 1)


def offer_toolchain_restore(value, release):
    """Offer to restore host-saved toolchain recipes missing from the guest library.

    Declining or encountering a failure never fails or rolls back the activated release.
    """
    env = runtime_environment(value, release, overrides=False)
    try:
        saved = toolchains.load_saved_recipes(env)
    except (SetupError, OSError, ValueError) as error:
        print('Saved toolchain recipes could not be inspected: ' + str(error))
        return
    if not saved:
        return
    try:
        library = toolchains.library_path(env)
        already = toolchains.installed(library) if library.is_dir() else {}
    except (SetupError, OSError, ValueError) as error:
        print('Toolchain library could not be inspected for restore: ' + str(error))
        return
    missing = sorted(item for item in saved if item not in already)
    if not missing:
        return
    command = (PROFILE.name + '.ps1') if windows_entry() else shlex.quote(macos_command() or value['command'])
    retry_cmd = command + ' --hull-toolchain restore'
    print('Saved toolchain recipes found on host (not yet installed in this machine): ' + ', '.join(missing))
    try:
        accepted = yes('Restore saved toolchains now?', True)
    except (KeyboardInterrupt, EOFError):
        print('Skipped toolchain restore. Run ' + retry_cmd + ' anytime.')
        return
    if not accepted:
        print('Skipped toolchain restore. Run ' + retry_cmd + ' anytime.')
        return
    try:
        result = run_toolchain_restore(release, env)
    except KeyboardInterrupt:
        print('\nToolchain restore interrupted; the installed sandbox is still ready. Run ' + retry_cmd + ' to finish.')
        return
    if result.returncode != 0:
        print('One or more saved toolchains failed to restore; the installed sandbox is still ready. Retry with: '
              + retry_cmd)


def windows_entry():
    # The Windows entry (launcher/windows/core.ps1) starts setup with this exact
    # value and prints the next step itself.
    return os.environ.get('WRAPPER_WINDOWS_SETUP') == '1'


def path_guidance(command):
    if windows_entry() or os.environ.get('WRAPPER_MACOS_INSTALLATION'):
        return
    directory = str(Path(command).parent)
    if directory not in os.environ.get('PATH', '').split(os.pathsep):
        print('The managed command directory is not on PATH. Use the absolute command or run:')
        print('  export PATH=' + shlex.quote(directory) + ':"$PATH"')
        print('For future terminals, add that export line to your shell startup file (for example ~/.bashrc for Bash). Setup does not edit it.')


def macos_command():
    """The managed command the macOS entry installs on the Mac after a completed setup, if any."""
    return os.environ.get('WRAPPER_MACOS_COMMAND', '') if os.environ.get('WRAPPER_MACOS_INSTALLATION') else ''


def next_steps(command):
    if windows_entry():
        print('Start sessions with the Windows entry from a project directory on a Windows drive.')
        return
    if os.environ.get('WRAPPER_MACOS_INSTALLATION'):
        if macos_command():
            print('Start sessions with ' + shlex.quote(macos_command()) + ' from a shared project directory.')
        else:
            print('Start sessions with the macOS entry from a shared project directory.')
        return
    print('Launch from a workspace: ' + shlex.quote(command))
    print('Review/change setup: ' + shlex.quote(command) + ' --hull-advanced-setup')
    path_guidance(command)


PROXY_INPUTS = ('network/Containerfile', 'network/.containerignore', 'network/policy.py', 'network/proxy.py',
                'network/mux.py', 'network/mirror.py', 'network/mirror_policy.py', 'network/mirror_cache.py',
                'network/mirror_metadata.py', 'network/revisions.py', 'network/tls_client_hello.py')


def proxy_reusable(previous, old_release, source=None):
    source = SOURCE if source is None else source
    return bool(previous and previous['proxy_image'] and old_release and all(
        (old_release / path).is_file() and (old_release / path).read_bytes() == (source / path).read_bytes()
        for path in PROXY_INPUTS))


def main(*, advanced=True):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        option = '--hull-advanced-setup' if advanced else '--hull-setup'
        raise SetupError(option + ' requires an interactive terminal.')
    changes = []
    owned_tags = []
    env = None
    candidate = None
    activated = False
    try:
        check_prerequisites()
        value, old_release = questionnaire(advanced=advanced)
        previous = load(old_release / 'setup.json', migrate=True) if old_release else None
        root = planned_paths(value)
        owned_command(Path(value['command']), root)
        # An old-format image store stops setup, or is deleted after consent, before
        # anything is prepared (use-native-overlay-in-session-engine, design D5).
        old_store = toolchains.old_store_check(toolchains.library_path(os.environ), os.environ)
        env = prepare_service(value, changes, advanced=advanced)
        images = {'runtime': image_identity(previous['image'] if previous else RUNTIME_IMAGE, env), 'engine': ''}
        if previous and previous['engine_image']:
            images['engine'] = reusable_product_image(previous['engine_image'], env)
        if value['network'] != 'unrestricted':
            images['toolchain'] = reusable_product_image(
                previous['toolchain_image'] if previous and previous['toolchain_image'] else TOOLCHAIN_IMAGE, env)
            images['guard_release'] = str(old_release) if old_release else ''
        if value['network'] in ('mirror', 'provider'):
            reusable = proxy_reusable(previous, old_release)
            images['proxy'] = reusable_product_image(previous['proxy_image'], env) if reusable else ''
        print('\nSetup plan:')
        for key in ('network', 'auth', 'installation', 'command', 'state_dir', 'config_dir', 'endpoint',
                    'yolo', 'worktree', 'memory_limit', 'cpu_limit', 'pids_limit',
                    'run_timeout', 'trust_ca', 'ca_bundle'):
            print(f'  {key}: {value[key]}')
        if previous and Path(previous['command']).resolve() != Path(value['command']).resolve():
            print('  retire previous managed command after successful activation: ' + previous['command'])
        if macos_command():
            print('  macOS command: ' + macos_command() + ' (installed copy in ~/.local/lib/' + PROFILE.name
                  + '/current, written on the Mac after activation)')
        if value['network'] == 'provider':
            print(f"  Remote inference uses the {PROFILE.policy_profile(value['auth'])} provider profile.")
        if value['network'] in ('mirror', 'provider'):
            print('  private egress runtime: ' + value['runtime_dir'])
        for name in ('runtime', 'engine', 'toolchain', 'proxy'):
            if name in images:
                action = 'prepare/build missing image'
                if images[name]:
                    action = ('inspected ' if advanced else 'refresh inspected ') + images[name]
                print(f'  {name} image: ' + action)
        if old_store:
            print('  delete the old-format image store (written for fuse-overlayfs; no toolchain lists an image): '
                  + str(old_store))
        # Budgets follow the controllers the engine delegates; no extra question.
        delegated, manager, kernel = engine_delegation(env)
        enforced = agent_budgets.enforced(delegated)
        process = agent_budgets.process_mechanism(delegated, kernel)
        print('  enforced agent budgets: ' + (', '.join(enforced) or 'none'))
        for controller, label in (('memory', 'memory'), ('cpu', 'CPU')):
            if controller not in enforced:
                print(f'  agent {label} budget not enforced: ' + agent_budgets.cgroup_reason(controller, manager))
        if process != 'cgroup':
            print('  ' + process_notice('agent', process, kernel, value['pids_limit'], manager))
        # On SELinux engines, confined sessions need the shared container label on
        # the wrapper's own directories; the apply consent below covers it.
        selinux = selinux_enabled(env)
        labels = container_labels(value, root) if selinux else []
        for path in labels:
            print('  label for container use (SELinux, container_file_t:s0, recursive): ' + str(path))
        if value['network'] in ('mirror', 'provider'):
            if 'memory' not in enforced:
                print('  proxy memory budget not enforced: ' + agent_budgets.cgroup_reason('memory', manager))
            if process != 'cgroup':
                print('  ' + process_notice('proxy', process, kernel, PROXY_PIDS_LIMIT, manager))
        path_guidance(value['command'])
        refresh = not advanced or yes('Refresh prepared images and recompile the guard instead of reusing valid artifacts?')
        if refresh:
            print('Refresh prepared images and, for restricted modes, recompile the guard.')
        print('Missing/selected images will be prepared; restricted mode includes a static guard and manifest.')
        print('Host pulls, package acquisition inside build images and build RUN steps are OUTSIDE runtime network filtering, including offline mode.')
        print('No host packages, credential imports, recursive permission repairs or shell-profile edits are performed.')
        if labels:
            print('Only the listed directories get container labels; workspaces are never relabeled.')
        if advanced and not yes('Apply this installation and authorize the listed host image maintenance?'):
            raise SetupError('Setup cancelled before installation/image preparation.')
        if not advanced:
            print('Applying this installation and the listed host image maintenance.')
        with installation_lock(root):
            # Revalidate after consent/locking, before writing anything to managed paths.
            latest = current_release(root)
            if latest != old_release:
                raise SetupError('The current installation changed during review; rerun setup.')
            planned_paths(value)
            releases = root / 'releases'
            if releases.is_symlink():
                raise SetupError('Reserved releases path must not be a symlink.')
            private(releases, create=True)
            candidate = releases / uuid.uuid4().hex
            candidate.mkdir(mode=0o700)
            copy_inputs(candidate)
            saved_env = runtime_environment(value, candidate, overrides=False)
            for path, is_private in prepare_state(saved_env, create=True):
                changes.append('Prepared or reused ' + ('private' if is_private else 'shared')
                               + ' state directory: ' + str(path))
            library = toolchains.library_path(saved_env)
            if old_store and toolchains.delete_old_store(library, saved_env):
                changes.append('Deleted the old-format image store: ' + str(old_store))
            if library in labels:
                toolchains.prepare_library(library, avoid=(root, *writable_mounts(saved_env)[1:]))
            for path in labels:
                label_for_containers(path, recursive=True)
                changes.append('Labeled for container use (SELinux): ' + str(path))
            if value['network'] in ('mirror', 'provider'):
                private(value['runtime_dir'], create=True)
            prepare_artifacts(value, previous, candidate, env, images, refresh, changes, owned_tags, selinux=selinux)
            validate(value)
            save(candidate / 'setup.json', value)
            print('Checking the installed sandbox with no credentials or model request...')
            smoke(value, candidate, selinux)
            blocked = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM, signal.SIGHUP})
            try:
                activate(root, candidate, Path(value['command']))
                activated = True
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
            host_prefs = save_host_preferences(value)
            if host_prefs is not None:
                changes.append('Saved portable wrapper preferences: ' + str(host_prefs))
        # Only now: a failed earlier step keeps the old release, whose base the
        # library must still record.
        reverify_toolchains(value, candidate)
        offer_toolchain_restore(value, candidate)
        print('Sandbox: ready')
        status = authenticate(value, candidate, offer_login=advanced)
        print('Authentication: ' + status)
        next_steps(value['command'])
        print('No authenticated model request was performed.')
    finally:
        if candidate is not None and not activated:
            shutil.rmtree(candidate)
            release_owned_tags(owned_tags, env, changes)
        if changes:
            print('Persistent preparation effects (shared images/state and user services are not removed automatically):')
            for change in changes:
                print('  ' + change)


if __name__ == '__main__':
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        args = sys.argv[1:]
        if args not in ([], ['--hull-setup'], ['--hull-advanced-setup']):
            raise SetupError('Use --hull-setup or --hull-advanced-setup through the wrapper.')
        main(advanced=args == ['--hull-advanced-setup'])
    except (KeyboardInterrupt, EOFError):
        print('\nSetup interrupted. Any last activated installation is preserved.', file=sys.stderr)
        sys.exit(130)
    except (SetupError, OSError, ValueError) as error:
        print(PREFIX + 'setup incomplete: ' + str(error), file=sys.stderr)
        sys.exit(1)
