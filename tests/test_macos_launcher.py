"""Synthetic macOS transport and protected guest handoff tests on Linux."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import pty
import select
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from sandbox_profile import PROFILE, ROOT, test_setting


def load_module(name):
    spec = importlib.util.spec_from_file_location('sandbox_macos_' + name, ROOT / 'launcher/macos' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


entry = load_module('entry')
guest = load_module('guest')
machine_mod = load_module('machine')


def fixture_request(directory, **changes):
    return dict(wrapper=PROFILE.name, directory=str(directory), installation='', args=[], env={},
                paths=[], files={}) | changes


class Terminal(io.StringIO):
    def isatty(self):
        return True


class MacOSLauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()

    # Managed command on the Mac (install-macos-managed-command) -----------------

    def mac_main(self, home, args=('--hull-setup',), root=ROOT, status=0, cwd=None, path='/usr/bin:/bin',
                 import_ca=False, extra_env=None):
        """Run the entry with a stubbed machine and transport; returns (status, payloads, stdout, stderr)."""
        project = cwd or self.base / 'shared project'
        project.mkdir(parents=True, exist_ok=True)
        payloads = []
        machine_cfg = entry.mac_machine.default_config('hull', host_ram_mib=16384) | {'import_native_ca': import_ca}

        def invoke(transport, payload, token, bootstrap, tty):
            payloads.append(json.loads(payload))
            return status

        out, err = Terminal(), io.StringIO()
        env = {'PATH': path} | (extra_env or {})
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(entry, 'ROOT', root))
            stack.enter_context(patch.object(entry.Path, 'home', return_value=home))
            stack.enter_context(patch.object(entry.Path, 'cwd', return_value=project))
            stack.enter_context(patch.object(entry.sys, 'platform', 'darwin'))
            stack.enter_context(patch.object(entry.os, 'uname', return_value=Mock(machine='arm64')))
            stack.enter_context(patch.object(entry.mac_machine, 'prepare_machine_for_setup', return_value=machine_cfg))
            stack.enter_context(patch.object(entry.mac_machine, 'machine_session',
                                             return_value=contextlib.nullcontext()))
            stack.enter_context(patch.object(entry, 'read_machine',
                                             return_value=('core', 2222, self.base / 'key', self.base / 'machine')))
            stack.enter_context(patch.object(entry, 'establish_state', return_value=self.base / 'known_hosts'))
            stack.enter_context(patch.object(entry, 'invoke', side_effect=invoke))
            stack.enter_context(patch('sys.stdin', new=Terminal()))
            stack.enter_context(patch('sys.stdout', new=out))
            stack.enter_context(patch('sys.stderr', new=err))
            result = entry.main(root / entry.PROFILE.wrapper, list(args), env)
        return result, payloads, out.getvalue(), err.getvalue()

    def mac_home(self):
        home = self.base / 'Mac Home'
        home.mkdir(mode=0o700)
        installation, command = entry.mac_command_paths(home)
        return home, installation, command

    def checkout(self, name, marker):
        # A second checkout with the same setup inputs and one changed byte.
        root = self.base / name
        for relative in entry.MANIFEST:
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_bytes((ROOT / relative).read_bytes())
        (root / 'Containerfile').write_bytes((ROOT / 'Containerfile').read_bytes() + marker)
        return root

    def test_completed_setup_installs_the_copy_and_the_managed_command(self):
        home, installation, command = self.mac_home()
        status, payloads, out, err = self.mac_main(home)
        self.assertEqual(status, 0, err)
        release = (installation / 'current').resolve()
        self.assertEqual(release.parent, installation / 'releases')
        self.assertEqual(os.readlink(installation / 'current'), 'releases/' + release.name)
        for relative in entry.MANIFEST:
            target = release / relative
            self.assertEqual(target.read_bytes(), (ROOT / relative).read_bytes(), relative)
            mode = 0o700 if relative.endswith('.sh') else 0o600 if relative.endswith('default.json') else 0o644
            self.assertEqual(target.stat().st_mode & 0o777, mode, relative)
        for directory in (installation, installation / 'releases', release):
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(command.read_text(), entry.mac_dispatcher(installation))
        self.assertIn('# Managed by ' + entry.PROFILE.name + ' setup.', command.read_text())
        self.assertEqual(command.stat().st_mode & 0o777, 0o700)
        # The plan lists the command: setup receives it, and only setup does.
        self.assertEqual(payloads[0]['env']['WRAPPER_MACOS_COMMAND'], str(command))
        self.assertIn(str(installation), payloads[0]['paths'])
        self.assertIn(str(command), payloads[0]['paths'])
        self.assertIn('macOS command: ' + str(command), out)
        self.assertIn('export PATH="$HOME/.local/bin:$PATH"', out)
        self.assertIn('add that export line to ~/.zshrc', out)
        # With the directory on PATH, no guidance; an ordinary launch sends no command.
        status, payloads, out, _ = self.mac_main(home, path=f'/usr/bin:{command.parent}')
        self.assertEqual(status, 0)
        self.assertIn('macOS command: ', out)
        self.assertNotIn('export PATH', out)
        status, payloads, out, _ = self.mac_main(home, args=('-c', 'true'))
        self.assertEqual(status, 0)
        self.assertNotIn('WRAPPER_MACOS_COMMAND', payloads[0]['env'])
        self.assertEqual(payloads[0]['files'], {})
        self.assertNotIn('macOS command', out)
        # The dispatcher runs the current installed entry with the exact arguments.
        ((installation / 'current').resolve() / entry.PROFILE.wrapper).write_text('printf "<%s>\\n" "$0" "$@"\n')
        result = subprocess.run(['/bin/sh', str(command), 'a b', '', '$(x)'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(),
                         [f'<{installation}/current/{entry.PROFILE.wrapper}>', '<a b>', '<>', '<$(x)>'])

    def test_failed_declined_or_interrupted_setup_changes_nothing_on_the_mac(self):
        home, installation, command = self.mac_home()
        for status in (1, 130):
            with self.subTest(status=status):
                result, _, out, _ = self.mac_main(home, status=status)
                self.assertEqual(result, status)
                self.assertFalse(os.path.lexists(installation))
                self.assertFalse(os.path.lexists(command))
                self.assertNotIn('macOS command', out)

    def test_advanced_setup_uses_the_same_mac_installation_and_forwards_the_mode(self):
        home, installation, command = self.mac_home()
        option = '--hull-advanced-setup'
        with self.assertRaisesRegex(entry.SetupError, 'must be its own invocation'):
            self.mac_main(home, args=(option, '--hull-setup'))
        status, payloads, out, err = self.mac_main(home, args=(option,), status=1)
        self.assertEqual(status, 1, err)
        self.assertEqual(payloads[0]['args'], [option])
        self.assertFalse(installation.exists())
        self.assertFalse(command.exists())
        status, payloads, out, err = self.mac_main(home, args=(option,))
        self.assertEqual(status, 0, err)
        self.assertEqual(payloads[0]['args'], [option])
        self.assertEqual(set(payloads[0]['files']), set(entry.MANIFEST))
        self.assertTrue(command.exists())

    def test_guest_requires_staged_inputs_for_either_standalone_setup_option(self):
        basic = '--hull-setup'
        advanced = '--hull-advanced-setup'
        files = {'agent/profile.json': 'e30='}
        for args, staged in (([advanced], {}), ([basic, advanced], files), (['--version'], files)):
            with self.subTest(args=args), self.assertRaisesRegex(guest.GuestError, 'Invalid guest setup'):
                guest.read_payload(json.dumps(fixture_request(self.base, args=args, files=staged)).encode())
        for option in (basic, advanced):
            with self.subTest(option=option):
                value = fixture_request(self.base, args=[option], files=dict.fromkeys(entry.MANIFEST, ''))
                (self.base / 'request').write_text(json.dumps(value))
                with patch.object(guest, 'shared_project', return_value=self.base), \
                        patch.object(guest, 'verify_share_marker'), patch.object(guest.os, 'chdir'), \
                        patch.object(guest, 'selected_root', return_value=self.base), \
                        patch.object(guest.os, 'execve', side_effect=SystemExit) as execute:
                    with self.assertRaises(SystemExit):
                        guest.consume(self.base)
                self.assertEqual(execute.call_args.args[1][-1], option)

    def test_unrelated_command_stops_setup_before_the_guest(self):
        home, installation, command = self.mac_home()
        command.parent.mkdir(parents=True)
        cases = (('file', lambda: command.write_text('#!/bin/sh\necho mine\n')),
                 ('symlink', lambda: command.symlink_to(self.base / 'elsewhere')),
                 ('directory', lambda: command.mkdir()))
        for case, make in cases:
            with self.subTest(case=case):
                make()
                with self.assertRaisesRegex(entry.SetupError, 'unrelated file occupies the macOS command path'):
                    self.mac_main(home)
                self.assertFalse(os.path.lexists(installation))
                if command.is_dir() and not command.is_symlink():
                    command.rmdir()
                else:
                    command.unlink()
        # An existing private installation that is group-writable is refused too.
        installation.mkdir(parents=True, mode=0o700)
        installation.chmod(0o770)
        with self.assertRaisesRegex(entry.SetupError, 'must be a private directory'):
            self.mac_main(home)

    def test_update_moves_current_and_installed_copy_reruns_in_place(self):
        home, installation, command = self.mac_home()
        self.assertEqual(self.mac_main(home)[0], 0)
        first = (installation / 'current').resolve()
        dispatcher = command.read_bytes()
        newer = self.checkout('newer checkout', b'# newer\n')
        self.assertEqual(self.mac_main(home, root=newer)[0], 0)
        second = (installation / 'current').resolve()
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_dir())
        self.assertEqual((second / 'Containerfile').read_bytes(), (newer / 'Containerfile').read_bytes())
        self.assertEqual(command.read_bytes(), dispatcher)
        # Setup from the installed copy keeps it, and rewrites a missing command.
        command.unlink()
        status, payloads, _, err = self.mac_main(home, root=second)
        self.assertEqual(status, 0, err)
        self.assertEqual((installation / 'current').resolve(), second)
        self.assertEqual(sorted(path.name for path in (installation / 'releases').iterdir()),
                         sorted((first.name, second.name)))
        self.assertEqual(command.read_bytes(), dispatcher)
        self.assertEqual(payloads[0]['files'][entry.PROFILE.wrapper],
                         entry.base64.b64encode((second / entry.PROFILE.wrapper).read_bytes()).decode())

    def test_mac_write_failure_after_guest_setup_keeps_the_previous_command(self):
        home, installation, command = self.mac_home()
        self.assertEqual(self.mac_main(home)[0], 0)
        current = (installation / 'current').resolve()
        dispatcher = command.read_bytes()
        (installation / 'releases').chmod(0o500)
        self.addCleanup((installation / 'releases').chmod, 0o700)
        status, _, out, err = self.mac_main(home, root=self.checkout('newer checkout', b'# newer\n'))
        self.assertEqual(status, 1)
        self.assertIn('the guest release is active, but the macOS command was not updated', err)
        self.assertIn('rerun --hull-setup', err)
        self.assertNotIn('macOS command: ', out)
        self.assertEqual((installation / 'current').resolve(), current)
        self.assertEqual(command.read_bytes(), dispatcher)
        self.assertEqual(sorted(path.name for path in installation.iterdir()), ['current', 'releases'])

    def test_host_data_commands_reach_the_guest_unchanged(self):
        # --hull-acl, --hull-netlog, --hull-cache and --hull-toolchain run like --hull-mirror: the guest
        # gets the exact arguments and the Mac directory, which selects the project.
        home, _, _ = self.mac_home()
        project = self.base / 'shared project' / 'repo'
        for args in (('--hull-mirror', 'list'), ('--hull-toolchain', 'check', str(home / 'recipes/state.json')), ('--hull-acl', 'add', 'github.com/octo-org/docs-site'),
                     ('--hull-acl', 'add', '--tunnel', 'github.com'),
                     ('--hull-acl', 'remove', '4985b2a3'), ('--hull-netlog', '--follow'),
                     ('--hull-netlog', '--session', '2', '--json'), ('--hull-netlog', '--denied', '--json'),
                     ('--hull-cache', 'list', '--json'),
                     ('--hull-cache', 'prune', '--project', '--dry-run')):
            with self.subTest(args=args):
                status, payloads, _, _ = self.mac_main(home, args=args, cwd=project)
                self.assertEqual(status, 0)
                self.assertEqual(payloads[0]['args'], list(args))
                self.assertEqual(payloads[0]['directory'], str(project))
                self.assertEqual(payloads[0]['files'], {})
                self.assertEqual(payloads[0]['env']['WRAPPER_HOST_SANDBOX_DIR'],
                                 str(entry.mac_machine.config_dir(home.resolve())))

    def test_workspace_overlapping_the_mac_copy_or_command_is_refused(self):
        home, installation, command = self.mac_home()
        self.assertEqual(self.mac_main(home)[0], 0)
        for workspace in (home / '.local', installation / 'current', command.parent,
                          home / '.config/hull', home / '.local/state/hull'):
            with self.subTest(workspace=workspace):
                with self.assertRaisesRegex(entry.SetupError, 'outside the macOS entry'):
                    self.mac_main(home, args=('-c', 'true'), cwd=workspace)

    def test_help_requires_no_podman_or_machine(self):
        with patch.object(entry, 'read_machine', side_effect=AssertionError), \
                patch.object(entry.mac_machine, 'prepare_machine_for_setup', side_effect=AssertionError), \
                patch.object(entry.mac_machine, 'machine_session', side_effect=AssertionError), \
                patch('sys.stdout', new=io.StringIO()) as out:
            self.assertEqual(entry.main(ROOT / PROFILE.wrapper, ['--hull-advanced-setup', '--hull-help'], {}), 0)
            self.assertIn('rootless Apple Silicon Podman Machine', out.getvalue())
            self.assertIn('hull', out.getvalue())

    def help_main(self, args, root=ROOT, env=None):
        """Run the entry on this (non-Darwin) host with every machine and Podman path forbidden."""
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(entry, 'ROOT', root))
            for target in ('read_machine', 'invoke', 'establish_state'):
                stack.enter_context(patch.object(entry, target, side_effect=AssertionError(target)))
            for target in ('prepare_machine_for_setup', 'machine_session'):
                stack.enter_context(patch.object(entry.mac_machine, target, side_effect=AssertionError(target)))
            stack.enter_context(patch.object(entry.subprocess, 'run', side_effect=AssertionError('run')))
            stack.enter_context(patch.object(entry.subprocess, 'Popen', side_effect=AssertionError('Popen')))
            stack.enter_context(patch('sys.stdout', new=out))
            status = entry.main(root / PROFILE.wrapper, list(args), env or {})
        return status, out.getvalue()

    def installed_copy(self):
        home, installation, _ = self.mac_home()
        self.assertEqual(self.mac_main(home)[0], 0)
        return (installation / 'current').resolve()

    def test_common_help_follows_the_mac_part_from_the_checkout_and_the_installed_copy(self):
        release = self.installed_copy()
        for root in (ROOT, release):
            with self.subTest(root=root):
                status, text = self.help_main(['--hull-help'], root)
                self.assertEqual(status, 0)
                mac, _, common = text.partition('\n\n')
                for expected in (PROFILE.env('MACOS_MACHINE'), PROFILE.env('MACOS_INSTALL_DIR'), '--hull-setup',
                                 '--hull-advanced-setup', 'rootless Apple Silicon Podman Machine', 'hull'):
                    self.assertIn(expected, mac)
                self.assertEqual(common, (root / 'help/main.txt').read_text())
        # An installed copy serves its own release's file, not the checkout's.
        (release / 'help/main.txt').write_text('release help\n')
        self.assertTrue(self.help_main(['--hull-help'], release)[1].endswith('\n\nrelease help\n'))

    def test_management_command_help_is_local_on_every_host(self):
        release = self.installed_copy()
        for root in (ROOT, release):
            for topic, command in (('toolchain', '--hull-toolchain'), ('mirror', '--hull-mirror'),
                                   ('acl', '--hull-acl'), ('netlog', '--hull-netlog'),
                                   ('cache', '--hull-cache')):
                for form in ('help', '--help'):
                    with self.subTest(root=root, command=command, form=form):
                        status, text = self.help_main([command, form], root)
                        self.assertEqual(status, 0)
                        self.assertEqual(text, (root / f'help/{topic}.txt').read_text())
        # Extra arguments are an ordinary invocation, which needs the Apple Silicon host.
        with self.assertRaisesRegex(entry.SetupError, 'natively on Apple Silicon'):
            self.help_main(['--hull-acl', 'help', 'list'])

    def test_help_files_must_exist_in_the_checkout_or_installed_copy(self):
        release = self.installed_copy()
        (release / 'help/main.txt').unlink()
        (release / 'help/acl.txt').unlink()
        for args in (['--hull-help'], ['--hull-acl', 'help']):
            with self.subTest(args=args):
                with self.assertRaisesRegex(entry.SetupError, 'help file missing: .*help/.*reinstall or run setup'):
                    self.help_main(args, release)

    def test_bare_help_reaches_the_session_command(self):
        home, _, _ = self.mac_home()
        self.assertEqual(self.mac_main(home)[0], 0)
        for args in (('--help',), ('-c', 'x', '--help')):
            with self.subTest(args=args):
                status, payloads, out, err = self.mac_main(home, args=args)
                self.assertEqual(status, 0, err)
                self.assertEqual(payloads[0]['args'], list(args))
                self.assertNotIn('Session options', out)
        with self.assertRaisesRegex(entry.SetupError, '--hull-setup must be its own invocation'):
            self.mac_main(home, args=('--help', '--hull-setup'))
        status, text = self.help_main(['--help', '--hull-help'])
        self.assertEqual(status, 0)
        self.assertIn('Session options:', text)

    def test_entry_uses_dedicated_sandboxes_lifecycle_and_host_ca_handoff(self):
        home, _, _ = self.mac_home()
        # Setup forwards WRAPPER_HOST_CA_TRUST matching host machine choice; ordinary launch omits it.
        status, payloads, _, err = self.mac_main(home, import_ca=True)
        self.assertEqual(status, 0, err)
        self.assertEqual(payloads[0]['env']['WRAPPER_HOST_CA_TRUST'], '1')
        self.assertIn(str(home / '.config/hull'), payloads[0]['paths'])
        self.assertIn(str(home / '.local/state/hull'), payloads[0]['paths'])

        status, payloads, _, err = self.mac_main(home, import_ca=False)
        self.assertEqual(status, 0, err)
        self.assertEqual(payloads[0]['env']['WRAPPER_HOST_CA_TRUST'], '0')

        status, payloads, _, err = self.mac_main(home, args=('-c', 'true'))
        self.assertEqual(status, 0, err)
        self.assertNotIn('WRAPPER_HOST_CA_TRUST', payloads[0]['env'])

        # Ordinary launch against missing machine refuses without creating it, and running conflict stops setup & launch.
        project = self.base / 'shared project'
        project.mkdir(parents=True, exist_ok=True)
        for listing, args, expected in (
            ([], ['-c', 'true'], 'Run --hull-setup'),
            ([{'Name': 'podman-machine-default', 'Running': True, 'Starting': False}],
             ['-c', 'true'], 'podman-machine-default'),
            ([{'Name': 'podman-machine-default', 'Running': True, 'Starting': False}],
             ['--hull-setup'], 'podman-machine-default'),
        ):
            with self.subTest(args=args, expected=expected), \
                    patch.object(entry, 'ROOT', ROOT), \
                    patch.object(entry.Path, 'home', return_value=home), \
                    patch.object(entry.Path, 'cwd', return_value=project), \
                    patch.object(entry.sys, 'platform', 'darwin'), \
                    patch.object(entry.os, 'uname', return_value=Mock(machine='arm64')), \
                    patch.object(entry.mac_machine, 'run_podman',
                                 return_value=subprocess.CompletedProcess([], 0, stdout=json.dumps(listing), stderr='')), \
                    patch('sys.stdin', new=Terminal()), patch('sys.stdout', new=Terminal()):
                with self.assertRaisesRegex(entry.SetupError, expected):
                    entry.main(ROOT / entry.PROFILE.wrapper, args, {'PATH': '/usr/bin'})

    def test_machine_selection_and_unverified_metadata(self):
        payload = {'Name': 'selected', 'State': 'running', 'Rootful': False, 'ConfigDir': {'Path': '/host/config'},
                   'SSHConfig': {'RemoteUsername': 'core', 'Port': 54321, 'IdentityPath': '/host/private'}}
        env = {'CONTAINER_HOST': 'ssh://unrelated', 'CONTAINER_CONNECTION': 'other', 'PATH': '/usr/bin'}
        with patch.object(entry.subprocess, 'run') as command, patch.object(entry, 'checked_host_path', side_effect=lambda p, **_: p):
            command.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps([payload]).encode())
            machine = entry.read_machine('selected', env)
            self.assertEqual(machine, ('core', 54321, Path('/host/private'), Path('/host/config')))
            self.assertEqual(command.call_args.args[0], ['podman', 'machine', 'inspect', 'selected'])
            self.assertEqual(command.call_args.kwargs['env'], {'PATH': '/usr/bin'})
            for update in ({'Name': 'other'}, {'State': 'stopped'}, {'Rootful': True}, {'Rootful': 'false'},
                           {'SSHConfig': {'RemoteUsername': 'root', 'Port': 1}}):
                command.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps([payload | update]).encode())
                with self.subTest(update=update), self.assertRaises(entry.SetupError):
                    entry.read_machine('selected', env)
            command.return_value = subprocess.CompletedProcess([], 125, stdout=b'')
            with self.assertRaises(entry.SetupError):
                entry.read_machine('selected', env)

    def test_guest_requires_native_aarch64_rootless_local_engine(self):
        runtime = self.base
        with patch.object(guest, 'native_path', return_value=runtime), patch.object(guest.os, 'uname') as uname, \
                patch.object(guest.subprocess, 'run') as query:
            uname.return_value.sysname = 'Linux'
            uname.return_value.machine = 'aarch64'
            query.return_value = subprocess.CompletedProcess([], 0, stdout=b'true linux arm64 false\n')
            guest.require_guest(runtime)
            for wrong in (b'true linux amd64 false\n', b'false linux arm64 false\n', b'true linux arm64 true\n'):
                query.return_value = subprocess.CompletedProcess([], 0, stdout=wrong)
                with self.assertRaises(guest.GuestError):
                    guest.require_guest(runtime)
            uname.return_value.machine = 'x86_64'
            with self.assertRaises(guest.GuestError):
                guest.require_guest(runtime)

    def test_environment_and_ssh_do_not_expose_transport_controls(self):
        token = PROFILE.credential_envs[0]
        settings = {token: 'synthetic secret', PROFILE.env('ENV_VARS'):
                    'VISIBLE SSH_AUTH_SOCK XDG_RUNTIME_DIR CONTAINER_HOST BASH_ENV', 'VISIBLE': "' x\n",
                    'SSH_AUTH_SOCK': '/mac/agent.sock', 'XDG_RUNTIME_DIR': '/mac/runtime',
                    'CONTAINER_HOST': 'tcp://other', 'BASH_ENV': 'unexpected',
                    PROFILE.env('MACOS_MACHINE'): 'selected'}
        result = entry.host_overrides(settings)
        self.assertEqual(set(result), {token, 'VISIBLE', PROFILE.env('ENV_VARS')})
        command = entry.ssh_command('selected', ('core', 2222, Path('/private/key'), self.base),
                                    self.base / 'known_hosts', True, False)
        self.assertIn('-tt', command)
        self.assertIn('ClearAllForwardings=yes', command)
        self.assertIn('StrictHostKeyChecking=yes', command)
        self.assertNotIn(settings[token], ' '.join(command))

    def test_shared_project_writability_and_casefolded_parent_protection(self):
        project = self.base / 'Projects' / 'Spazî e Unicode'
        project.mkdir(parents=True)
        with patch.object(guest, 'mount_at', return_value={'fstype': 'virtiofs', 'options': 'rw,nosuid',
                                                         'target': str(project.parent)}):
            self.assertEqual(guest.shared_project(str(project)), project)
            self.assertEqual(guest.workspace_scope(project, project.parent), project.parent)
            link = project.parent / 'alias'
            link.symlink_to(project, target_is_directory=True)
            with self.assertRaises(guest.GuestError):
                guest.shared_project(str(link))
        for mount in ({'fstype': 'virtiofs', 'options': 'ro,nosuid'}, {'fstype': 'ext4', 'options': 'rw'}):
            with patch.object(guest, 'mount_at', return_value=mount), self.assertRaises(guest.GuestError):
                guest.shared_project(str(project))
        with self.assertRaises(entry.SetupError):
            entry.protects_workspace(project.parent, [self.base / 'projects' / 'entry'])
        with self.assertRaises(guest.GuestError):
            guest.protect_mac_scope(project.parent, [str(self.base / 'projects' / 'entry')])
        request = self.base / ('session-' + 'e' * 32)
        with self.assertRaises(guest.GuestError):
            guest.verify_share_marker(project, request)
        (project / ('.hull-macos-share-' + 'e' * 32)).write_bytes(b'hull-macos-share\n')
        guest.verify_share_marker(project, request)

    def test_private_stage_refuses_traversal_and_consumes_request_once(self):
        staged = self.base / 'stage'
        with self.assertRaises(guest.GuestError):
            guest.copy_inputs(staged, {'../outside': 'YQ=='})
        self.assertFalse((self.base / 'outside').exists())
        (staged / 'lock').touch()
        (staged / 'closed').touch()
        with self.assertRaisesRegex(guest.GuestError, 'expired'):
            guest.run(staged)

    def test_guest_enters_protected_release_or_reports_missing_setup(self):
        installation = self.base / 'installed'
        staged = self.base / 'request'
        staged.mkdir()
        (staged / 'lock').touch()
        (staged / 'request').write_text(json.dumps(fixture_request(self.base)))
        with patch.object(guest, 'selected_root', return_value=installation), \
                patch.object(guest, 'trusted', side_effect=lambda path: Path(path).resolve(strict=True)), \
                patch.object(guest.os, 'execve') as execute:
            with self.assertRaisesRegex(guest.GuestError, 'No managed release'):
                guest.run(staged)
            execute.assert_not_called()
            release = installation / 'releases' / 'first'
            bootstrap = release / 'launcher/macos/guest.py'
            bootstrap.parent.mkdir(parents=True)
            bootstrap.touch()
            (installation / 'current').symlink_to(release)
            guest.run(staged)
            self.assertEqual(execute.call_args.args[1][-3:], [str(bootstrap), 'consume', str(staged)])

    def test_disconnect_signals_only_the_recorded_guest_owner(self):
        if not hasattr(os, 'pidfd_open'):
            self.skipTest('the runner lacks pidfd support')
        child = subprocess.Popen([sys.executable, '-IBc', 'import time; time.sleep(20)'])
        self.addCleanup(lambda: (child.kill(), child.wait()) if child.poll() is None else None)
        (self.base / 'owner').write_text(f'{child.pid} 0\n')
        guest.cancel_owner(self.base)
        self.assertIsNone(child.poll())
        (self.base / 'owner').write_text(f'{child.pid} {guest.proc_stamp(child.pid)}\n')
        guest.cancel_owner(self.base)
        self.assertEqual(child.wait(timeout=2), -signal.SIGHUP)

    def test_setup_staging_is_private_and_cleaned_on_closed_lease(self):
        runtime = self.base / 'runtime'
        runtime.mkdir(mode=0o700)
        directory = runtime / ('session-' + 'e' * 32)
        (self.base / ('.hull-macos-share-' + 'e' * 32)).write_bytes(b'hull-macos-share\n')
        value = fixture_request(self.base, args=['--hull-setup'], files={'agent/profile.json': 'e30='})
        raw = json.dumps(value).encode() + b'\n'
        incoming, outgoing = io.BytesIO(raw), io.BytesIO()
        with patch.object(guest, 'require_guest'), patch.object(guest, 'shared_project', return_value=self.base), \
                patch.object(guest.sys, 'stdin') as stdin, patch.object(guest.sys, 'stdout') as stdout, \
                patch.object(guest, 'cancel_owner') as cancel:
            def confirm(staged):
                self.assertEqual((staged / 'source/agent/profile.json').read_bytes(), b'{}')
                self.assertEqual((staged / 'request').stat().st_mode & 0o777, 0o600)
            stdin.buffer, stdout.buffer = incoming, outgoing
            cancel.side_effect = confirm
            old_umask = os.umask(0o077)
            try:
                guest.prepare(directory)
            finally:
                os.umask(old_umask)
        self.assertEqual(outgoing.getvalue(), b'ready\n')
        self.assertFalse(directory.exists())

    def test_pty_is_untouched_by_control_channel_and_term_closes_lease(self):
        transport = self.base / 'transport.py'
        transport.write_text(
            "import os, pathlib, shlex, struct, fcntl, termios, sys, time\n"
            "path = pathlib.Path(sys.argv[1])\n"
            "if shlex.split(sys.argv[-1])[-2] == 'prepare':\n"
            "    assert not os.isatty(0)\n"
            "    sys.stdin.buffer.readline()\n"
            "    print('ready', flush=True)\n"
            "    assert not sys.stdin.buffer.read(1)\n"
            "    path.write_text('closed')\n"
            "else:\n"
            "    assert os.isatty(0) and os.isatty(1) and sys.argv[2] == 'tty'\n"
            "    size = fcntl.ioctl(0, termios.TIOCGWINSZ, b'\\x00' * 8)\n"
            "    assert struct.unpack('HHHH', size)[:2] == (42, 110)\n"
            "    print('pty-active', flush=True)\n"
            "    time.sleep(20)\n")
        status = self.base / 'status'
        script = (
            "import sys; "
            f"sys.path.insert(0, {str(ROOT / 'launcher/macos')!r}); import entry; "
            "raise SystemExit(entry.invoke(lambda tty: [sys.executable, sys.argv[1], sys.argv[2], "
            "'tty' if tty else 'pipe'], b'{}', 'a'*32, 'fixed bootstrap', True))")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        import fcntl
        import struct
        import termios
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 42, 110, 0, 0))
        child = subprocess.Popen([sys.executable, '-IBc', script, str(transport), str(status)],
                                 stdin=slave, stdout=slave, stderr=subprocess.PIPE)
        with child:
            try:
                self.assertTrue(select.select([master], [], [], 5)[0])
                self.assertIn(b'pty-active', os.read(master, 2048))
                child.terminate()
                self.assertEqual(child.wait(timeout=10), 143)
                self.assertEqual(status.read_text(), 'closed')
            finally:
                if child.poll() is None:
                    child.kill()
    def test_pipe_runs_with_one_use_control_channel_and_forwards_status(self):
        # A local executable emulates the two SSH invocations. The pipe stays
        # open as a lease and the run side reads inherited stdin independently.
        transport = self.base / 'transport.py'
        transport.write_text(
            "import json, pathlib, shlex, sys\n"
            "mode, command = shlex.split(sys.argv[-1])[-2:]\n"
            "path = pathlib.Path(sys.argv[1])\n"
            "if mode == 'prepare':\n"
            "    request = json.loads(sys.stdin.buffer.readline())\n"
            "    assert request['args'] == ['foo bar', '', '\\u03b1', '$(literal)']\n"
            "    path.write_text('request')\n"
            "    print('ready', flush=True)\n"
            "    assert not sys.stdin.buffer.read(1)\n"
            "    path.write_text('closed')\n"
            "else:\n"
            "    assert path.read_text() == 'request'\n"
            "    assert sys.stdin.buffer.read() == b'raw\\x00stdin\\n'\n"
            "    print('output')\n"
            "    print('diagnostic', file=sys.stderr)\n"
            "    sys.exit(17)\n")
        status = self.base / 'status'
        script = (
            "import sys; "
            f"sys.path.insert(0, {str(ROOT / 'launcher/macos')!r}); import entry; "
            "raise SystemExit(entry.invoke(lambda tty: [sys.executable, sys.argv[1], sys.argv[2]], "
            "sys.argv[3].encode(), 'a'*32, 'fixed bootstrap', False))")
        args = fixture_request(self.base, args=['foo bar', '', 'α', '$(literal)'])
        report = subprocess.run([sys.executable, '-IBc', script, str(transport), str(status), json.dumps(args)],
                                input=b'raw\x00stdin\n', capture_output=True, timeout=20)
        self.assertEqual(report.returncode, 17, report.stderr)
        self.assertEqual((report.stdout, report.stderr), (b'output\n', b'diagnostic\n'))
        self.assertEqual(status.read_text(), 'closed')

    def test_check_host_sandbox_dir_refuses_unsafe_permissions_and_symlinks(self):
        home = self.base / 'mac-home'
        (home / '.config').mkdir(mode=0o700, parents=True)
        hull = home / '.config/hull'
        # Missing directory under trusted parent is allowed (setup will create it).
        self.assertEqual(entry.check_host_sandbox_dir(hull), hull)
        # Private 0700 directory is accepted.
        hull.mkdir(mode=0o700)
        self.assertEqual(entry.check_host_sandbox_dir(hull), hull)
        # Mode 0755 is refused without mutating existing permissions.
        hull.chmod(0o755)
        with self.assertRaisesRegex(entry.SetupError, 'chmod 700'):
            entry.check_host_sandbox_dir(hull)
        self.assertEqual(hull.stat().st_mode & 0o777, 0o755)
        hull.rmdir()
        # Symlink is refused.
        real = self.base / 'real-hull'
        real.mkdir(mode=0o700)
        hull.symlink_to(real, target_is_directory=True)
        with self.assertRaisesRegex(entry.SetupError, 'symbolic link'):
            entry.check_host_sandbox_dir(hull)

    def test_entry_forwards_host_sandbox_dir_on_setup_and_ordinary_launch(self):
        home = self.base / 'mac-entry-home'
        (home / '.config/hull').mkdir(mode=0o700, parents=True)
        project = self.base / 'mac-project'
        project.mkdir(mode=0o700)
        key = self.base / 'ssh-key'
        key.write_text('key')
        key.chmod(0o600)
        cfg_dir = self.base / 'machine-cfg'
        cfg_dir.mkdir(mode=0o700)
        script = self.base / 'checkout' / PROFILE.wrapper
        script.parent.mkdir(mode=0o700)
        script.write_text('#!/bin/bash\n')
        captured = []
        def fake_invoke(_transport, payload, _token, _guest, _tty):
            captured.append(json.loads(payload.decode('ascii')))
            return 0
        # Ordinary launch: forwards WRAPPER_HOST_SANDBOX_DIR and strips caller spoof.
        (home / '.local/state' / PROFILE.name / 'macos').mkdir(mode=0o700, parents=True)
        kh = home / '.local/state' / PROFILE.name / 'macos' / 'known_hosts'
        kh.write_text('podman-machine-hull ssh-ed25519 AAAA\n')
        kh.chmod(0o600)
        previous_cwd = Path.cwd()
        os.chdir(project)
        self.addCleanup(os.chdir, previous_cwd)
        @contextlib.contextmanager
        def noop_session(*_args, **_kwargs):
            yield
        with patch.object(entry.sys, 'platform', 'darwin'), \
                patch.object(entry.os, 'uname', return_value=type('U', (), {'machine': 'arm64'})()), \
                patch.object(entry.Path, 'home', return_value=home), \
                patch.object(entry.mac_machine, 'machine_session', side_effect=noop_session), \
                patch.object(entry, 'read_machine', return_value=('core', 2222, key, cfg_dir)), \
                patch.object(entry, 'invoke', side_effect=fake_invoke):
            status = entry.main(script, ['-c', 'true'], {'PATH': '/usr/bin', 'WRAPPER_HOST_SANDBOX_DIR': '/spoof'})
            self.assertEqual(status, 0)
            self.assertEqual(captured[-1]['env']['WRAPPER_HOST_SANDBOX_DIR'], str((home / '.config/hull').resolve()))
            # Setup launch also forwards WRAPPER_HOST_SANDBOX_DIR.
            with patch.object(entry.sys.stdin, 'isatty', return_value=True), \
                    patch.object(entry.sys.stdout, 'isatty', return_value=True), \
                    patch.object(entry, 'setup_inputs', return_value={'agent/profile.json': b'{}'}), \
                    patch.object(entry.mac_machine, 'prepare_machine_for_setup',
                                 return_value={'import_native_ca': False}), \
                    patch.object(entry, 'install_mac_command'), \
                    patch('builtins.print'):
                status = entry.main(script, ['--hull-setup'], {'PATH': '/usr/bin'})
            self.assertEqual(status, 0)
            self.assertEqual(captured[-1]['env']['WRAPPER_HOST_SANDBOX_DIR'], str((home / '.config/hull').resolve()))

    def test_guest_consume_admits_virtiofs_host_state_and_rejects_control_or_sibling_overlaps(self):
        host_root = self.base / 'shared-hull'
        host_root.mkdir(mode=0o700)
        with patch.object(guest, 'mount_at', return_value={'fstype': 'virtiofs', 'options': 'rw,nosuid'}):
            self.assertEqual(guest.host_sandbox_root(str(host_root)), host_root.resolve())
        for bad_mount in ({'fstype': 'ext4', 'options': 'rw'}, {'fstype': 'virtiofs', 'options': 'ro'}):
            with patch.object(guest, 'mount_at', return_value=bad_mount), self.assertRaises(guest.GuestError):
                guest.host_sandbox_root(str(host_root))
        # Build a staged release + setup.json pointing config_dir at <host_root>/<wrapper>/config.
        inst = self.base / 'guest-inst'
        release = inst / 'releases' / 'r1'
        release.mkdir(mode=0o700, parents=True)
        for sub in ('setup', 'network', 'agent', 'launcher/macos'):
            (release / sub).mkdir(mode=0o700, parents=True)
        for rel in ('setup/common.py', 'setup/launch.py', 'network/agent_profile.py',
                    'network/agent_budgets.py', 'agent/profile.json', 'agent/policies/default.json',
                    'launcher/macos/guest.py'):
            dst = release / rel
            dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            dst.write_bytes((ROOT / rel).read_bytes())
        cmd = self.base / 'guest-bin' / PROFILE.name
        cmd.parent.mkdir(mode=0o700)
        cmd.write_text('#!/bin/sh\n')
        cmd.chmod(0o700)
        guest_home = self.base / 'guest-home'
        guest_home.mkdir(mode=0o700)
        project = self.base / 'shared-project'
        project.mkdir(mode=0o700)
        runtime_dir = self.base / 'guest-runtime'
        runtime_dir.mkdir(mode=0o700)
        lease_dir = runtime_dir / ('hull-macos-' + 'c' * 32)
        lease_dir.mkdir(mode=0o700)
        (project / ('.hull-macos-share-' + 'c' * 32)).write_bytes(b'hull-macos-share\n')
        setup_data = {
            'schema_version': 3, 'installation': str(inst), 'command': str(cmd),
            'network': 'offline', 'auth': 'none', 'state_dir': '',
            'config_dir': str(host_root / PROFILE.name / 'config'),
            'runtime_dir': str(self.base / 'egress-rt'), 'endpoint': 'default',
            'yolo': False, 'worktree': False, 'trust_ca': False, 'ca_bundle': '',
            'image': PROFILE.image('agent', 'latest'), 'image_id': '', 'proxy_image': '',
            'toolchain_image': '', 'guard_sources_sha256': '',
            'engine_image': '', 'engine_sources_sha256': '', 'engine_seccomp_sha256': '',
            'memory_limit': '4g', 'cpu_limit': '2', 'pids_limit': '512', 'run_timeout': '0',
        }
        setup_json = release / 'setup.json'
        setup_json.write_text(json.dumps(setup_data))
        setup_json.chmod(0o600)
        def fake_mount(path):
            p = Path(path).resolve()
            if p == project or project in p.parents or p == host_root or host_root in p.parents:
                return {'fstype': 'virtiofs', 'options': 'rw,nosuid', 'target': str(self.base)}
            return {'fstype': 'ext4', 'options': 'rw', 'target': '/'}
        req = {
            'wrapper': PROFILE.name, 'directory': str(project), 'installation': str(inst),
            'args': ['-c', 'true'],
            'env': {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)},
            'paths': [str(host_root)], 'files': {},
        }
        # Load the guest module from the fake release so consume() resolves source = release.
        import importlib.util
        spec = importlib.util.spec_from_file_location('staged_guest', release / 'launcher/macos/guest.py')
        staged_guest = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(staged_guest)
        (lease_dir / 'request').write_text(json.dumps(req))
        previous_cwd = Path.cwd()
        self.addCleanup(os.chdir, previous_cwd)
        with patch.object(staged_guest, 'mount_at', side_effect=fake_mount), \
                patch.object(staged_guest.Path, 'home', return_value=guest_home), \
                patch.object(staged_guest.os, 'execve') as execve:
            staged_guest.consume(lease_dir)
        execve.assert_called_once()
        self.assertEqual(execve.call_args.args[2]['WRAPPER_HOST_SANDBOX_DIR'], str(host_root.resolve()))
        # Control files and sibling wrappers under host_root are rejected by guest.consume().
        for bad_cfg in (host_root, host_root / 'shared' / 'mirrors', host_root / 'shared' / 'acl',
                        host_root / 'shared' / '.agents', host_root / 'other-wrapper' / 'config',
                        host_root / PROFILE.name / 'preferences.json'):
            (project / ('.hull-macos-share-' + 'c' * 32)).write_bytes(b'hull-macos-share\n')
            setup_json.write_text(json.dumps(setup_data | {'config_dir': str(bad_cfg)}))
            (lease_dir / 'request').write_text(json.dumps(req))
            with self.subTest(bad_cfg=bad_cfg), \
                    patch.object(staged_guest, 'mount_at', side_effect=fake_mount), \
                    patch.object(staged_guest.Path, 'home', return_value=guest_home), \
                    self.assertRaisesRegex(staged_guest.GuestError, 'protected host sandbox'):
                staged_guest.consume(lease_dir)
        # Guest cache/scratch roots redirected onto virtiofs are rejected by guest.consume().
        (project / ('.hull-macos-share-' + 'c' * 32)).write_bytes(b'hull-macos-share\n')
        setup_json.write_text(json.dumps(setup_data))
        (lease_dir / 'request').write_text(json.dumps(req))
        def virtiofs_cache_mount(path):
            p = Path(path).resolve()
            if p == guest_home / '.cache' or (guest_home / '.cache') in p.parents:
                return {'fstype': 'virtiofs', 'options': 'rw,nosuid', 'target': str(guest_home / '.cache')}
            return fake_mount(path)
        with patch.object(staged_guest, 'mount_at', side_effect=virtiofs_cache_mount), \
                patch.object(staged_guest.Path, 'home', return_value=guest_home), \
                self.assertRaisesRegex(staged_guest.GuestError, 'native guest storage'):
            staged_guest.consume(lease_dir)
        # Trusted mirror cache redirected onto virtiofs alone is also rejected.
        (project / ('.hull-macos-share-' + 'c' * 32)).write_bytes(b'hull-macos-share\n')
        (lease_dir / 'request').write_text(json.dumps(req))
        def virtiofs_mirror_mount(path):
            p = Path(path).resolve()
            mirror_root = guest_home / '.cache/hull/mirror'
            if p == mirror_root or mirror_root in p.parents:
                return {'fstype': 'virtiofs', 'options': 'rw,nosuid', 'target': str(mirror_root)}
            return fake_mount(path)
        with patch.object(staged_guest, 'mount_at', side_effect=virtiofs_mirror_mount), \
                patch.object(staged_guest.Path, 'home', return_value=guest_home), \
                self.assertRaisesRegex(staged_guest.GuestError, 'native guest storage'):
            staged_guest.consume(lease_dir)


class MacOSMachineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=test_setting('TEST_TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.home = self.base / 'home'
        self.home.mkdir(mode=0o700)

    def _spawn_lock_holder(self, lock_file):
        # Real child holding an exclusive flock on a session lock file.
        script = (
            'import fcntl, os, sys, time; '
            'fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o600); '
            'fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); '
            'print("locked", flush=True); '
            'time.sleep(30)'
        )
        child = subprocess.Popen([sys.executable, '-IBc', script, str(lock_file)],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        def cleanup():
            if child.poll() is None:
                child.kill()
                child.wait()
            if child.stdout:
                child.stdout.close()
            if child.stderr:
                child.stderr.close()
        self.addCleanup(cleanup)
        self.assertEqual(child.stdout.readline().strip(), 'locked')
        return child

    def test_memory_cap_and_volume_construction(self):
        self.assertEqual(machine_mod.default_memory_mib(32768), 8192)
        self.assertEqual(machine_mod.default_memory_mib(16384), 8192)
        self.assertEqual(machine_mod.default_memory_mib(8192), 4096)
        self.assertEqual(machine_mod.default_memory_mib(2048), 2048)
        self.assertEqual(machine_mod.default_memory_mib(0), 8192)

        self.assertEqual(machine_mod.effective_volumes(Path('/Users/operator')),
                         ('/Users:/Users', '/Volumes:/Volumes'))
        self.assertEqual(machine_mod.effective_volumes(Path('/Volumes/Ext/operator')),
                         ('/Users:/Users', '/Volumes:/Volumes'))
        self.assertEqual(
            machine_mod.effective_volumes(Path('/opt/home/operator'), ['/srv/data:/srv/data']),
            ('/Users:/Users', '/Volumes:/Volumes',
             '/opt/home/operator/.config/hull:/opt/home/operator/.config/hull',
             '/srv/data:/srv/data'),
        )
        for bad in ('/Users/operator', '/Volumes/Data', '/', '/a:/b', 'relative/dir'):
            with self.subTest(bad=bad), self.assertRaises(machine_mod.SetupError):
                machine_mod.normalize_extra_volume(bad, check_fs=False)

    def test_machine_config_persistence_and_validation(self):
        self.assertIsNone(machine_mod.load_config(self.home))
        cfg = machine_mod.default_config('hull', host_ram_mib=16384)
        cfg['import_native_ca'] = True
        cfg['extra_volumes'] = ['/opt/shared:/opt/shared']
        saved = machine_mod.save_config(self.home, cfg)
        path = machine_mod.config_path(self.home)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(machine_mod.load_config(self.home), saved)

        for broken in (
            saved | {'schema_version': 2},
            saved | {'unknown': True},
            saved | {'cpus': 0},
            saved | {'import_native_ca': 'yes'},
            saved | {'disk_size_gib': 5},
        ):
            path.write_text(json.dumps(broken))
            with self.subTest(broken=broken), self.assertRaises(machine_mod.SetupError):
                machine_mod.load_config(self.home)

        path.write_text(json.dumps(saved))
        path.chmod(0o644)
        with self.assertRaises(machine_mod.SetupError):
            machine_mod.load_config(self.home)
        path.chmod(0o600)

    def test_conflict_detection_env_scrubbing_and_import_ca_diagnostics(self):
        env = {'PATH': '/usr/bin', 'CONTAINER_HOST': 'ssh://bad', 'CONTAINER_CONNECTION': 'bad', 'DOCKER_HOST': 'tcp://x'}
        listing = [
            {'Name': 'podman-machine-default*', 'Running': True, 'Starting': False},
            {'Name': 'hull', 'Running': False, 'Starting': False},
        ]
        with patch.object(machine_mod.subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(listing), stderr='')
            with self.assertRaisesRegex(machine_mod.SetupError, 'podman-machine-default'):
                machine_mod.check_no_other_running('hull', env)
            self.assertEqual(run.call_args.kwargs['env'], {'PATH': '/usr/bin'})

            listing[0]['Running'] = False
            run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(listing), stderr='')
            target = machine_mod.check_no_other_running('hull', env)
            self.assertEqual(target['Name'], 'hull')

            run.return_value = subprocess.CompletedProcess([], 125, stdout='', stderr='Error: unknown flag: --import-native-ca')
            cfg = machine_mod.default_config('hull', host_ram_mib=16384) | {'import_native_ca': True}
            with self.assertRaisesRegex(machine_mod.SetupError, 'Podman to 6\\.0\\+'):
                machine_mod.init_machine('hull', cfg, self.home, env)

    def test_clear_known_host_removes_only_matching_machine_alias(self):
        known = self.home / 'known_hosts'
        known.write_text(
            'podman-machine-hull ssh-ed25519 AAAAold\n'
            'podman-machine-other ssh-ed25519 AAAAkeep\n'
            'podman-machine-hull,127.0.0.1 ssh-ed25519 AAAAold2\n'
        )
        known.chmod(0o600)
        machine_mod.clear_known_host(known, 'hull')
        self.assertEqual(known.read_text(), 'podman-machine-other ssh-ed25519 AAAAkeep\n')
        self.assertEqual(known.stat().st_mode & 0o777, 0o600)

    def test_cold_start_uses_noninteractive_podman_with_another_default_connection(self):
        listing = [
            {'Name': 'podman-machine-default*', 'Default': True, 'Running': False},
            {'Name': 'hull', 'Default': False, 'Running': False},
        ]
        results = [
            subprocess.CompletedProcess([], 0, stdout=json.dumps(listing), stderr=''),
            subprocess.CompletedProcess([], 0, stdout='', stderr=''),
            subprocess.CompletedProcess([], 0, stdout='', stderr=''),
        ]
        with patch.object(machine_mod.subprocess, 'run', side_effect=results) as run:
            with machine_mod.machine_session('hull', self.home, {}):
                start = run.call_args
                self.assertEqual(start.args[0], ['podman', 'machine', 'start', 'hull'])
                self.assertEqual(start.kwargs['timeout'], 180)
            self.assertEqual(run.call_args.args[0], ['podman', 'machine', 'stop', 'hull'])
        self.assertEqual([call.kwargs['stdin'] for call in run.call_args_list], [subprocess.DEVNULL] * 3)

    def test_multi_session_flock_starts_shares_stops_and_recovers_after_crash(self):
        calls = []
        state = {'running': False}

        def fake_podman(args, env, *, timeout=120):
            calls.append(args)
            if args[:3] == ['machine', 'list', '--format']:
                return subprocess.CompletedProcess(args, 0, stdout=json.dumps([
                    {'Name': 'hull', 'Running': state['running'], 'Starting': False},
                ]), stderr='')
            if args == ['machine', 'start', 'hull']:
                state['running'] = True
                return subprocess.CompletedProcess(args, 0, stdout='', stderr='')
            if args == ['machine', 'stop', 'hull']:
                state['running'] = False
                return subprocess.CompletedProcess(args, 0, stdout='', stderr='')
            raise AssertionError(f'unexpected podman call: {args}')

        with patch.object(machine_mod, 'run_podman', side_effect=fake_podman):
            # Single session: stopped -> start -> stop on exit.
            with machine_mod.machine_session('hull', self.home, {}):
                self.assertTrue(state['running'])
            self.assertFalse(state['running'])
            self.assertIn(['machine', 'start', 'hull'], calls)
            self.assertIn(['machine', 'stop', 'hull'], calls)

            # Two concurrent sessions: sibling live lock prevents stop until sibling dies.
            calls.clear()
            sessions_dir = machine_mod.lock_root(self.home, 'hull') / 'sessions'
            sessions_dir.mkdir(parents=True, exist_ok=True)
            sibling_lock = sessions_dir / 'sibling.lock'
            child = self._spawn_lock_holder(sibling_lock)
            with machine_mod.machine_session('hull', self.home, {}):
                self.assertTrue(state['running'])
            self.assertTrue(state['running'])
            self.assertNotIn(['machine', 'stop', 'hull'], calls)

            # Abrupt SIGKILL leaves sibling.lock behind; next session cleans it and stops VM.
            child.kill()
            child.wait()
            self.assertTrue(sibling_lock.exists())
            with machine_mod.machine_session('hull', self.home, {}):
                self.assertTrue(state['running'])
            self.assertFalse(state['running'])
            self.assertFalse(sibling_lock.exists())
            self.assertIn(['machine', 'stop', 'hull'], calls)

    def test_setup_machine_sizing_ca_updates_and_confirmed_disk_recreation(self):
        known = self.home / 'known_hosts'
        known.write_text('podman-machine-hull ssh-ed25519 AAAAstale\n')
        known.chmod(0o600)
        podman_calls = []
        vm = {'exists': False, 'running': False, 'cpus': 4, 'memory': 8192, 'disk': 100}

        def fake_podman(args, env, *, timeout=120):
            podman_calls.append(args)
            if args[:3] == ['machine', 'list', '--format']:
                items = [{'Name': 'hull', 'Running': vm['running'], 'Starting': False}] if vm['exists'] else []
                return subprocess.CompletedProcess(args, 0, stdout=json.dumps(items), stderr='')
            if args == ['machine', 'inspect', 'hull']:
                if not vm['exists']:
                    return subprocess.CompletedProcess(args, 125, stdout='', stderr='VM does not exist')
                return subprocess.CompletedProcess(args, 0, stdout=json.dumps([{
                    'Name': 'hull', 'Rootful': False,
                    'State': 'running' if vm['running'] else 'stopped',
                    'Resources': {'CPUs': vm['cpus'], 'Memory': vm['memory'], 'DiskSize': vm['disk']},
                }]), stderr='')
            if args[:2] == ['machine', 'init']:
                vm['exists'] = True
                vm['cpus'] = int(args[args.index('--cpus') + 1])
                vm['memory'] = int(args[args.index('--memory') + 1])
                vm['disk'] = int(args[args.index('--disk-size') + 1])
                return subprocess.CompletedProcess(args, 0, stdout='', stderr='')
            if args[:2] == ['machine', 'set']:
                self.assertIn(args[2], ('--import-native-ca=true', '--import-native-ca=false'))
                return subprocess.CompletedProcess(args, 0, stdout='', stderr='')
            if args == ['machine', 'stop', 'hull']:
                vm['running'] = False
                return subprocess.CompletedProcess(args, 0, stdout='', stderr='')
            if args == ['machine', 'rm', '-f', 'hull']:
                vm['exists'] = False
                vm['running'] = False
                return subprocess.CompletedProcess(args, 0, stdout='', stderr='')
            raise AssertionError(f'unexpected podman call: {args}')

        with patch.object(machine_mod, 'run_podman', side_effect=fake_podman), \
                patch.object(machine_mod, 'host_memory_mib', return_value=16384):
            # Basic setup offers the machine defaults and uses the selected sizing.
            choices = Mock(side_effect=['6', '10240'])
            cfg = machine_mod.prepare_machine_for_setup(
                'hull', self.home, {}, advanced=False, known_hosts_path=known,
                ask_fn=choices, yes_fn=lambda *_: True, print_fn=lambda *_: None,
            )
            self.assertEqual([call.args for call in choices.call_args_list],
                             [('Podman Machine CPUs', '4'), ('Podman Machine memory in MiB', '8192')])
            self.assertTrue(cfg['import_native_ca'])
            self.assertEqual((cfg['cpus'], cfg['memory_mib'], cfg['disk_size_gib']), (6, 10240, 100))
            init_call = next(c for c in podman_calls if c[:2] == ['machine', 'init'])
            self.assertEqual(init_call[2:6], ['--cpus', '6', '--memory', '10240'])
            self.assertIn('--import-native-ca', init_call)
            self.assertIn('/Users:/Users', init_call)
            self.assertIn('/Volumes:/Volumes', init_call)
            self.assertEqual(known.read_text(), '')
            self.assertEqual(machine_mod.load_config(self.home), cfg)

            # The live machine can differ from stored settings. Both modes show the
            # inspected defaults and can proceed with those values.
            vm.update(cpus=8, memory=12288, running=True)
            for advanced in (False, True):
                with self.subTest(advanced=advanced):
                    machine_mod.save_config(self.home, cfg)
                    podman_calls.clear()
                    choices = Mock(side_effect=lambda label, default: default)
                    current = machine_mod.prepare_machine_for_setup(
                        'hull', self.home, {}, advanced=advanced, known_hosts_path=known,
                        ask_fn=choices, yes_fn=lambda label, default: default, print_fn=lambda *_: None,
                    )
                    self.assertEqual([call.args for call in choices.call_args_list[:2]],
                                     [('Podman Machine CPUs', '8'), ('Podman Machine memory in MiB', '12288')])
                    self.assertEqual((current['cpus'], current['memory_mib']), (8, 12288))
                    self.assertTrue(all(call[1] in ('list', 'inspect') for call in podman_calls))

            # A CPU or RAM change exits under either setup path, even if an advanced
            # disk change would otherwise recreate the machine.
            saved = machine_mod.config_path(self.home).read_bytes()
            for advanced, answers in ((False, ['8', '8192']), (True, ['6', '12288', '150', 'none'])):
                with self.subTest(resize_advanced=advanced):
                    podman_calls.clear()
                    with self.assertRaises(machine_mod.SetupError) as error:
                        machine_mod.prepare_machine_for_setup(
                            'hull', self.home, {}, advanced=advanced, known_hosts_path=known,
                            ask_fn=Mock(side_effect=answers), yes_fn=lambda *_: False, print_fn=lambda *_: None,
                        )
                    message = str(error.exception)
                    self.assertIn('8 CPUs and 12288 MiB RAM', message)
                    self.assertIn('podman machine stop hull', message)
                    self.assertIn('podman machine rm hull', message)
                    self.assertIn('rerun --hull-advanced-setup' if advanced else 'rerun --hull-setup',
                                  message)
                    self.assertIn('deletes its guest-resident', message)
                    self.assertTrue(all(call[1] in ('list', 'inspect') for call in podman_calls))
                    self.assertTrue(vm['running'])
                    self.assertEqual(machine_mod.config_path(self.home).read_bytes(), saved)

            # An active sibling session still blocks the in-place CA change.
            sessions_dir = machine_mod.lock_root(self.home, 'hull') / 'sessions'
            child = self._spawn_lock_holder(sessions_dir / 'other.lock')
            with self.assertRaisesRegex(machine_mod.SetupError, 'Another sandbox wrapper session'):
                machine_mod.prepare_machine_for_setup(
                    'hull', self.home, {}, advanced=True, known_hosts_path=known,
                    ask_fn=lambda label, default: default, yes_fn=lambda *_: False, print_fn=lambda *_: None,
                )
            child.kill()
            child.wait()

            # Once idle, the independent CA change applies in place.
            podman_calls.clear()
            cfg2 = machine_mod.prepare_machine_for_setup(
                'hull', self.home, {}, advanced=True, known_hosts_path=known,
                ask_fn=lambda label, default: default, yes_fn=lambda *_: False, print_fn=lambda *_: None,
            )
            self.assertFalse(cfg2['import_native_ca'])
            self.assertIn(['machine', 'set', '--import-native-ca=false', 'hull'], podman_calls)
            self.assertFalse(any(c[:2] == ['machine', 'rm'] for c in podman_calls))

            # A disk-only change uses the existing confirmed recreation flow.
            podman_calls.clear()
            answers = iter(['8', '12288', '150', 'none'])
            yes_answers = iter([True, False])
            with self.assertRaisesRegex(machine_mod.SetupError, 'recreation declined'):
                machine_mod.prepare_machine_for_setup(
                    'hull', self.home, {}, advanced=True, known_hosts_path=known,
                    ask_fn=lambda *_: next(answers), yes_fn=lambda *_: next(yes_answers), print_fn=lambda *_: None,
                )
            self.assertEqual(vm['disk'], 100)

            known.write_text('podman-machine-hull ssh-ed25519 AAAAold\n')
            podman_calls.clear()
            answers = iter(['8', '12288', '150', 'none'])
            yes_answers = iter([True, True])
            cfg3 = machine_mod.prepare_machine_for_setup(
                'hull', self.home, {}, advanced=True, known_hosts_path=known,
                ask_fn=lambda *_: next(answers), yes_fn=lambda *_: next(yes_answers), print_fn=lambda *_: None,
            )
            self.assertEqual(cfg3['disk_size_gib'], 150)
            self.assertIn(['machine', 'rm', '-f', 'hull'], podman_calls)
            self.assertTrue(any(c[:2] == ['machine', 'init'] for c in podman_calls))
            self.assertEqual(known.read_text(), '')

    def test_host_overrides_blocks_shell_podman_and_tmpdir_and_marker_removed(self):
        env_var = PROFILE.env('ENV_VARS')
        blocked = {
            'SHELLOPTS': 'xtrace', 'BASHOPTS': 'cmdhist', 'PS4': '$(id)',
            'CDPATH': '/tmp', 'GLOBIGNORE': '*', 'TMPDIR': '/tmp/evil',
            'CONTAINERS_CONF': '/tmp/c.conf', 'PODMAN_CONNECTIONS_CONF': '/tmp/p.conf',
            'SAFE_USER_VAR': 'ok',
            PROFILE.env('AGENTS_DIR'): '1',
            env_var: 'SHELLOPTS BASHOPTS PS4 CDPATH GLOBIGNORE TMPDIR CONTAINERS_CONF PODMAN_CONNECTIONS_CONF SAFE_USER_VAR',
        }
        forwarded = entry.host_overrides(blocked)
        self.assertEqual(forwarded.get('SAFE_USER_VAR'), 'ok')
        self.assertEqual(forwarded.get(PROFILE.env('AGENTS_DIR')), '1')
        for name in ('SHELLOPTS', 'BASHOPTS', 'PS4', 'CDPATH', 'GLOBIGNORE', 'TMPDIR',
                     'CONTAINERS_CONF', 'PODMAN_CONNECTIONS_CONF'):
            self.assertNotIn(name, forwarded)
        # verify_share_marker(..., remove=True) removes the workspace marker immediately
        ws = self.home / 'proj'
        ws.mkdir()
        lease_dir = self.home / 'hull-macos-abc123'
        marker = ws / '.hull-macos-share-abc123'
        marker.write_bytes(b'hull-macos-share\n')
        guest.verify_share_marker(ws, lease_dir, remove=True)
        self.assertFalse(marker.exists())

    def test_host_overrides_forwards_profile_declared_env_and_prefixes(self):
        fake_profile = type('P', (), {
            'env_prefix': PROFILE.env_prefix,
            'config_dir_env': PROFILE.config_dir_env,
            'credential_envs': PROFILE.credential_envs,
            'approval_bypass_env': PROFILE.approval_bypass_env,
            'forwarded_env_names': ('MY_API_KEY',),
            'forwarded_env_prefixes': ('FIXTURE_CUSTOM_',),
            'env': PROFILE.env,
        })()
        with patch.object(entry, 'PROFILE', fake_profile):
            forwarded = entry.host_overrides({
                'MY_API_KEY': 'secret',
                'FIXTURE_CUSTOM_CONFIG': '{"permission":{"bash":"deny"}}',
                'UNLISTED_VAR': 'ignored',
                'SHELLOPTS': 'xtrace',
            })
        self.assertEqual(forwarded.get('MY_API_KEY'), 'secret')
        self.assertEqual(forwarded.get('FIXTURE_CUSTOM_CONFIG'), '{"permission":{"bash":"deny"}}')
        self.assertNotIn('UNLISTED_VAR', forwarded)
        self.assertNotIn('SHELLOPTS', forwarded)

    def test_host_overrides_forward_the_engine_opt_out_unchanged(self):
        # always-start-session-engine: the macOS entry forwards <P>_ENGINE=0 to the guest launcher.
        for value in ('0', 'false', 'no'):
            with self.subTest(value=value):
                forwarded = entry.host_overrides({PROFILE.env('ENGINE'): value, PROFILE.env('TOOLCHAINS'): '0'})
                self.assertEqual(forwarded, {PROFILE.env('ENGINE'): value, PROFILE.env('TOOLCHAINS'): '0'})

    def test_version_without_machine_or_darwin_check(self):
        out = io.StringIO()
        expected = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
        with patch.object(entry, 'ROOT', ROOT), \
                patch.object(entry.sys, 'platform', 'linux'), \
                patch.object(entry.mac_machine, 'machine_session', side_effect=AssertionError('should not start machine')), \
                patch('sys.stdout', new=out):
            status = entry.main(ROOT / entry.PROFILE.wrapper, ['--hull-version'], {})
        self.assertEqual(status, 0)
        self.assertEqual(out.getvalue(), f'{entry.PROFILE.name} {expected}\n')

    def test_version_fails_closed_when_missing_or_malformed(self):
        root = self.base / 'mac-version'
        root.mkdir()
        for content, message in (
            (None, 'Missing or unreadable VERSION file'),
            (b'1.0.0\r\n', 'LF line endings'),
            (b'1.0.0\n2.0.0\n', 'single semantic version line'),
            (b'invalid\n', 'single semantic version line'),
        ):
            with self.subTest(content=content):
                target = root / 'VERSION'
                if content is None:
                    target.unlink(missing_ok=True)
                else:
                    target.write_bytes(content)
                with patch.object(entry, 'ROOT', root):
                    with self.assertRaisesRegex(entry.SetupError, message):
                        entry.main(root / entry.PROFILE.wrapper, ['--hull-version'], {})


if __name__ == '__main__':
    unittest.main()
