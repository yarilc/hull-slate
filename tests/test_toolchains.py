"""Synthetic toolchain library tests: native disposable storage and a fake engine."""
import contextlib
import hashlib
import http.server
import io
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_profile import PROFILE, ROOT, env as name, test_setting
sys.path.insert(0, str(ROOT / 'setup'))
import common  # noqa: E402
import toolchains  # noqa: E402

BASE = toolchains.base_reference(ROOT)
DIGEST = 'docker.io/library/example@sha256:' + 'a' * 64


def tar_bytes(entries, mode='w'):
    """entries: (name, kind, data_or_target, file_mode)."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as archive:
        for entry_name, kind, data, file_mode in entries:
            info = tarfile.TarInfo(entry_name)
            info.mode = file_mode
            if kind == 'dir':
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
            elif kind == 'file':
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            elif kind == 'symlink':
                info.type = tarfile.SYMTYPE
                info.linkname = data
                archive.addfile(info)
            elif kind == 'hardlink':
                info.type = tarfile.LNKTYPE
                info.linkname = data
                archive.addfile(info)
            elif kind == 'device':
                info.type = tarfile.CHRTYPE
                archive.addfile(info)
            elif kind == 'fifo':
                info.type = tarfile.FIFOTYPE
                archive.addfile(info)
    return buffer.getvalue()


def tool_archive(prefix='tool-1.0', command='tool', extra=()):
    script = b'#!/bin/sh\necho tool-ok\n'
    return tar_bytes([(prefix, 'dir', None, 0o755), (prefix + '/bin', 'dir', None, 0o755),
                      (prefix + '/bin/' + command, 'file', script, 0o755),
                      (prefix + '/README', 'file', b'readme\n', 0o644), *extra])


class Engine:
    """Fake engine: image presence, pulls, owned containers, tar streams and checks."""

    def __init__(self, image_tar=b'', check_status=0, exists=True):
        self.calls = []
        self.image_tar = image_tar
        self.check_status = check_status
        self.exists = exists
        self.pull_status = 0
        # The library's image store, as helper containers of the engine image see it.
        self.store = {}
        self.local_images = {}
        self.pipelines = []
        # Running session engines as (name, store path), of any wrapper; a store of None
        # is an engine without the library's store, which carries no store label.
        self.engines = []
        # The check engine: readiness answer, and the default seccomp profile path.
        self.engine_ready = 'true'
        self.seccomp = ''
        self.selinux = 'false'
        self.selinux_status = 0

    def helper(self, inner):
        """podman inside a store helper container."""
        if inner[:2] == ['image', 'inspect']:
            return (0, self.store[inner[-1]] + '\n', '') if inner[-1] in self.store else (125, '', 'no such image')
        if inner[:1] == ['pull']:
            if self.pull_status:
                return self.pull_status, '', 'Error: initializing source: manifest unknown\n'
            self.store[inner[-1]] = 'd' * 64
        elif inner[:1] == ['tag']:
            self.store[inner[2]] = inner[1]
        elif inner[:1] == ['rmi']:
            self.store.pop(inner[1], None)
        return 0, '', ''

    def pipeline(self, producer, consumer):
        self.pipelines.append((list(producer), list(consumer)))
        return 0, 0, ''

    def run(self, args, timeout=None):
        self.calls.append(list(args))
        output = error = ''
        status = 0
        if args[:2] == ['unshare', 'chown']:
            pass
        elif args[:4] == ['unshare', 'rm', '-rf', '--']:
            # The store's layers belong to subordinate IDs; the fake removes them as the caller.
            shutil.rmtree(args[4], ignore_errors=True)
        elif args[:1] == ['ps']:
            # As Podman 6.2: `index .Labels` fails in ps templates; JSON works in every version.
            if args[args.index('--format') + 1] == 'json':
                labels = [{'other': 'x', **({} if store is None else {toolchains.engine.STORE_LABEL: store})}
                          for _, store in self.engines]
                wanted = [arg.removeprefix('label=') for arg in args if arg.startswith('label=')]
                output = json.dumps([{'Names': [name], 'Labels': label}
                                     for (name, _), label in zip(self.engines, labels)
                                     if all(key in label for key in wanted)])
            else:
                status, error = 125, 'Error: template: ps:1:24: cannot index slice/array with type string'
        elif args[:1] == ['info']:
            if '.Host.Security.SELinuxEnabled' in args[-1]:
                status = self.selinux_status
                output = self.selinux + ('\n' if self.selinux and not self.selinux.endswith('\n') else '')
            elif '.Host.Arch' in args[-1]:
                output = f'true linux {os.uname().machine} false\n'
            else:
                output = self.seccomp + '\n'
        elif args[:1] == ['volume'] or args[:1] == ['rm']:
            pass
        elif args[:2] == ['run', '--detach']:
            output = 'e' * 64 + '\n'
        elif args[:1] == ['exec']:
            # Commands in an engine run as its user, never as its startup root
            # (support-nested-systemd-containers, design D4).
            if args[1:3] == ['--user', 'podman']:
                output = self.engine_ready + '\n'
            else:
                status, error = 97, 'fake podman: a command in the engine must run as --user podman\n'
        elif args[:1] == ['run'] and '--entrypoint' in args and args[args.index('--entrypoint') + 1] == 'podman':
            status, output, error = self.helper(args[args.index('--entrypoint') + 3:])
        elif args[:2] == ['image', 'exists']:
            status = 0 if self.exists else 1
        elif args[:2] == ['image', 'inspect']:
            output = self.local_images.get(args[-1], 'sha256:' + 'b' * 64) + '\n'
        elif args[:1] == ['pull']:
            status = self.pull_status
            if status:
                error = 'Error: initializing source: manifest unknown\n'
            else:
                self.exists = True
        elif args[:1] == ['create']:
            output = 'c' * 64 + '\n'
        elif args[:1] == ['run']:
            status = self.check_status
            output = 'check output\n'
        return subprocess.CompletedProcess(['podman', *args], status, output, error)

    @contextlib.contextmanager
    def stream(self, args):
        self.calls.append(list(args))
        yield io.BytesIO(self.image_tar)


def certificate(directory):
    """Self-signed certificate for localhost, or None without the openssl CLI."""
    if not shutil.which('openssl'):
        return None
    result = subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256',
                             '-nodes', '-keyout', str(directory / 'key.pem'), '-out', str(directory / 'cert.pem'),
                             '-days', '1', '-subj', '/CN=localhost',
                             '-addext', 'subjectAltName=DNS:localhost'], capture_output=True)
    return directory / 'cert.pem' if result.returncode == 0 else None


class ArchiveServer:
    """Local HTTPS server: routes map a path to (status, headers, body); requests are recorded."""

    def __init__(self, directory, routes):
        self.routes = routes
        self.requests = []
        self.cert = certificate(directory)
        if self.cert is None:
            raise unittest.SkipTest('openssl CLI unavailable for a controlled certificate')
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                server.requests.append(self.path)
                status, headers, body = server.routes.get(self.path, (404, {}, b'missing'))
                self.send_response(status)
                for key, value in {'Content-Length': str(len(body)), **headers}.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(self.cert), str(directory / 'key.pem'))
        self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self, path, scheme='https'):
        return f'{scheme}://localhost:{self.httpd.server_address[1]}{path}'

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class ToolchainTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(dir=test_setting('TEST_TMPDIR'))).resolve()
        os.chmod(self.base, 0o700)
        self.addCleanup(shutil.rmtree, self.base, True)
        self.library = self.base / 'library'
        self.env = {'HOME': str(self.base / 'home'), name('IMAGE'): 'localhost/runtime:test'}
        # add refuses recipes in the directory it runs from: run from a directory of our own.
        self.cwd = self.base / 'elsewhere'
        self.cwd.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.cwd)
        self.engine = Engine()
        # The engine host's default seccomp profile, for the temporary check engines.
        default = self.base / 'default-seccomp.json'
        default.write_text(json.dumps({'syscalls': [{'names': ['read'], 'action': 'SCMP_ACT_ALLOW'}]}))
        self.engine.seccomp = str(default)
        for target, value in (('run', self.engine.run), ('stream', self.engine.stream),
                              ('pipeline', self.engine.pipeline)):
            patcher = patch.object(toolchains, target, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def recipe(self, **values):
        archive = self.base / ('tool-' + values.get('name', 'tool') + '.tar')
        archive.write_bytes(values.pop('archive_bytes', tool_archive()))
        recipe = {'schema': 1, 'name': 'tool', 'version': '1.0',
                  'source': {'archive': str(archive), 'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
                             'strip_components': 1},
                  'path': ['bin'], 'env': {'TOOL_HOME': {'toolchain': ''}}, 'requires': [], 'notes': [],
                  'check': ['tool'], 'default': True}
        recipe.update(values)
        if recipe['schema'] in (2, 3) and 'source' not in values:
            del recipe['source']
        path = self.base / (recipe['name'] + '.json')
        path.write_text(json.dumps(recipe))
        return path

    def archive_source(self, data, label='part', **extra):
        """A schema-2 local archive source for the given tar bytes."""
        archive = self.base / (label + '.tar')
        archive.write_bytes(data)
        return {'archive': str(archive), 'sha256': hashlib.sha256(data).hexdigest(), **extra}

    def leftovers(self):
        return [p.name for p in self.library.iterdir() if p.name.startswith(('.staging', '.download', '.old'))]

    def add(self, **values):
        return toolchains.add(self.library, self.recipe(**values), self.env)

    def index(self):
        return json.loads((self.library / 'index.json').read_text())

    def assert_rejected(self, message, **values):
        before = sorted(p.name for p in self.library.iterdir()) if self.library.exists() else None
        with self.assertRaises(common.SetupError) as raised:
            self.add(**values)
        self.assertIn(message, str(raised.exception))
        after = sorted(p.name for p in self.library.iterdir()) if self.library.exists() else None
        if before is not None:
            self.assertEqual(before, after)
        return raised.exception

    # Library location and safety

    def test_default_and_override_location(self):
        home = self.base / 'home'
        self.assertEqual(toolchains.library_path({'HOME': str(home)}), home / '.local/share/hull-toolchains')
        self.assertEqual(toolchains.library_path({'HOME': str(home), 'XDG_DATA_HOME': str(self.base / 'data')}),
                         self.base / 'data/hull-toolchains')
        override = {'HOME': str(home), name('TOOLCHAINS_DIR'): str(self.base / 'custom')}
        self.assertEqual(toolchains.library_path(override), self.base / 'custom')
        for invalid in ('relative', str(self.base / 'a:b'), str(self.base) + '/x\ty'):
            with self.subTest(invalid=invalid), self.assertRaises(common.SetupError):
                toolchains.library_path({'HOME': str(home), name('TOOLCHAINS_DIR'): invalid})

    def test_library_is_created_private_and_checked(self):
        path = toolchains.prepare_library(self.library, avoid=())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)
        os.chmod(self.library, 0o750)
        with self.assertRaises(common.SetupError):
            toolchains.prepare_library(self.library, avoid=())
        os.chmod(self.library, 0o700)
        workspace = self.base / 'workspace'
        workspace.mkdir()
        for avoid in (self.library, self.library / 'inside', self.base):
            with self.subTest(avoid=avoid), self.assertRaises(common.SetupError) as raised:
                toolchains.prepare_library(self.library, avoid=(avoid,))
            self.assertIn(str(self.library), str(raised.exception))
        toolchains.prepare_library(self.library, avoid=(workspace,))

    # Recipes and sources

    def test_recipe_validation(self):
        cases = {
            'unknown key': ({'extra': 1}, 'unknown'),
            'bad name': ({'name': 'Bad Name'}, 'name'),
            'absolute path entry': ({'path': ['/bin']}, 'relative'),
            'parent path entry': ({'path': ['../bin']}, 'relative'),
            'tag-only image': ({'source': {'image': 'docker.io/library/example:21', 'path': '/opt'}}, 'digest'),
            'relative image path': ({'source': {'image': DIGEST, 'path': 'opt'}}, 'absolute'),
            'newline literal': ({'env': {'GOCACHE': {'value': '/tmp/a\nb'}}}, 'control'),
            'nul literal': ({'env': {'GOCACHE': {'value': '/tmp/a\0b'}}}, 'control'),
            'protected variable': ({'env': {'HOME': {'value': '/tmp'}}}, 'protected'),
            'prefix variable': ({'env': {PROFILE.env('IMAGE'): {'value': 'x'}}}, 'protected'),
            'loader variable': ({'env': {'LD_PRELOAD': {'value': '/tmp/x.so'}}}, 'protected'),
            'proxy variable': ({'env': {'https_proxy': {'value': 'http://x'}}}, 'protected'),
            'xdg variable': ({'env': {'XDG_DATA_HOME': {'value': '/tmp/data'}}}, 'protected'),
            'bus variable': ({'env': {'DBUS_SESSION_BUS_ADDRESS': {'value': 'unix:path=/tmp/bus'}}}, 'protected'),
            # The neutral prefix covers every product's settings, not only this wrapper's (rename-to-hull D3).
            'family variable': ({'env': {'HULL_TEST_TMPDIR': {'value': '/tmp/x'}}}, 'protected'),
            'other product setting': ({'env': {'HULL_OTHER_PRODUCT_NETWORK': {'value': 'unrestricted'}}}, 'protected'),
            'bad env form': ({'env': {'TOOL_HOME': ''}}, 'env'),
            'empty check': ({'check': []}, 'check'),
            'default not boolean': ({'default': 'yes'}, 'default'),
        }
        for label, (values, message) in cases.items():
            with self.subTest(label=label):
                self.assert_rejected(message, **values)

    def test_archive_checksum_mismatch(self):
        recipe = json.loads(self.recipe().read_text())
        recipe['source']['sha256'] = '0' * 64
        path = self.base / 'mismatch.json'
        path.write_text(json.dumps(recipe))
        with self.assertRaises(common.SetupError) as raised:
            toolchains.add(self.library, path, self.env)
        self.assertIn('SHA-256', str(raised.exception))
        self.assertFalse((self.library / 'tool').exists())
        self.assertEqual(self.leftovers(), [])

    def test_unsafe_members_are_rejected(self):
        cases = {
            'absolute': ('/etc/passwd', 'file', b'x', 0o644),
            'parent': ('tool-1.0/../escape', 'file', b'x', 0o644),
            'device': ('tool-1.0/dev', 'device', None, 0o644),
            'fifo': ('tool-1.0/fifo', 'fifo', None, 0o644),
            'absolute link': ('tool-1.0/bin/link', 'symlink', '/usr/bin/env', 0o777),
            'escaping link': ('tool-1.0/bin/link', 'symlink', '../../../outside', 0o777),
            'escaping hardlink': ('tool-1.0/hard', 'hardlink', 'other/file', 0o644),
        }
        for label, entry in cases.items():
            with self.subTest(label=label):
                self.assert_rejected('unsafe', archive_bytes=tool_archive(extra=(entry,)))
                self.assertEqual(self.leftovers(), [])

    def test_extracted_permissions_and_relative_links(self):
        extra = (('tool-1.0/bin/setuid', 'file', b'#!/bin/sh\n', 0o6755),
                 ('tool-1.0/bin/alias', 'symlink', 'tool', 0o777),
                 ('tool-1.0/same', 'hardlink', 'tool-1.0/README', 0o644))
        self.add(archive_bytes=tool_archive(extra=extra))
        root = self.library / 'tool'
        mode = (root / 'bin/setuid').stat().st_mode
        self.assertFalse(mode & (stat.S_ISUID | stat.S_ISGID))
        self.assertTrue(mode & stat.S_IXUSR)
        self.assertTrue((root / 'bin/tool').stat().st_mode & stat.S_IXUSR)
        self.assertEqual(os.readlink(root / 'bin/alias'), 'tool')
        self.assertEqual((root / 'same').read_text(), 'readme\n')
        for path in root.rglob('*'):
            self.assertEqual(path.lstat().st_uid, os.getuid(), str(path))

    def test_image_source_is_pulled_without_maintenance(self):
        self.engine.exists = False
        self.engine.image_tar = tool_archive(prefix='tool')
        self.assertNotIn(name('MAINTENANCE'), self.env)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.add(source={'image': DIGEST, 'path': '/opt/tool'})
        self.assertIn('Pulling ' + DIGEST, output.getvalue())
        self.assertIn(['pull', DIGEST], self.engine.calls)
        self.assertFalse(any(call[:1] == ['build'] for call in self.engine.calls))
        create = next(call for call in self.engine.calls if call[:1] == ['create'])
        self.assertIn('--network=none', create)
        self.assertIn(['cp', 'c' * 64 + ':/opt/tool', '-'], self.engine.calls)
        self.assertIn(['rm', '--force', 'c' * 64], self.engine.calls)
        manifest = json.loads((self.library / 'tool/toolchain.json').read_text())
        self.assertEqual(manifest['source'], [{'image': DIGEST, 'path': '/opt/tool', 'image_id': 'sha256:' + 'b' * 64}])

    def test_failed_pull_names_the_image(self):
        self.add(name='other', archive_bytes=tool_archive(command='other'), check=['other'], env={})
        self.engine.exists = False
        self.engine.pull_status = 125
        error = self.assert_rejected('Cannot pull ' + DIGEST, source={'image': DIGEST, 'path': '/opt/tool'})
        self.assertIn('manifest unknown', str(error))
        self.assertFalse((self.library / 'tool').exists())
        self.assertFalse(any(call[:1] == ['create'] for call in self.engine.calls))

    def test_owned_container_removed_after_failed_copy(self):
        self.engine.image_tar = tar_bytes([('tool/../x', 'file', b'x', 0o644)])
        self.assert_rejected('unsafe', source={'image': DIGEST, 'path': '/opt/tool'})
        self.assertIn(['rm', '--force', 'c' * 64], self.engine.calls)

    # Schema 2: several sources in one toolchain

    def test_schema_two_recipe_validation(self):
        good = self.archive_source(tool_archive(), strip_components=1)
        member = {'archive': good['archive'], 'sha256': good['sha256']}
        url = {'url': 'https://example.org/tool.tar', 'sha256': good['sha256']}
        cases = {
            'unsupported schema': ({'schema': 4}, 'schema 4 is not supported'),
            'schema as text': ({'schema': '2'}, 'schema "2" is not supported'),
            'schema-1 key in schema 2': ({'schema': 2, 'sources': [good], 'source': good}, 'unknown key source'),
            'no sources': ({'schema': 2}, 'missing key sources'),
            'empty sources': ({'schema': 2, 'sources': []}, 'sources must be a list'),
            'too many sources': ({'schema': 2, 'sources': [good] * 17}, 'sources must be a list'),
            'source not an object': ({'schema': 2, 'sources': ['tool.tar']}, 'must be an object'),
            'URL in schema 1': ({'source': url}, 'needs image and path, or archive'),
            'plain HTTP URL': ({'schema': 2, 'sources': [{**url, 'url': 'http://example.org/t.tar'}]}, 'https://'),
            'URL with credentials': ({'schema': 2, 'sources': [{**url, 'url': 'https://u:p@example.org/t.tar'}]},
                                     'without credentials'),
            'URL with spaces': ({'schema': 2, 'sources': [{**url, 'url': 'https://example.org/a b.tar'}]}, 'https://'),
            'path and strip': ({'schema': 2, 'sources': [{**good, 'path': 'tool-1.0'}]}, 'either path or strip'),
            'absolute member path': ({'schema': 2, 'sources': [{**member, 'path': '/tool-1.0'}]}, 'relative'),
            'parent member path': ({'schema': 2, 'sources': [{**member, 'path': 'tool-1.0/..'}]}, 'relative'),
            'empty member path': ({'schema': 2, 'sources': [{**member, 'path': ''}]}, 'directory inside the archive'),
            'absolute target': ({'schema': 2, 'sources': [{**good, 'target': '/opt'}]}, 'relative'),
            'parent target': ({'schema': 2, 'sources': [{**good, 'target': '../x'}]}, 'relative'),
            'URL in registries': ({'schema': 2, 'sources': [good], 'registries': ['https://packages.test/']},
                                  'registries'),
            'registries in schema 1': ({'registries': ['rocky9']}, 'unknown key registries'),
            'strip on an image': ({'schema': 2, 'sources': [{'image': DIGEST, 'path': '/opt', 'strip_components': 1}]},
                                  'unknown keys'),
            'target in schema 1': ({'source': {**good, 'target': 'lib'}}, 'unknown keys'),
        }
        for label, (values, message) in cases.items():
            with self.subTest(label=label):
                self.assert_rejected(message, **values)

    # Schema 3: toolchain state (toolchain-state, "Recipes declare state paths")

    def test_schema_three_state_validation(self):
        good = self.archive_source(tool_archive(), strip_components=1)
        state = ['.config/openspec', '.local/share/openspec', '.local/state/openspec']
        recipe = toolchains.validate_recipe({'schema': 3, 'name': 'spec', 'version': '1.0', 'sources': [good],
                                             'check': ['tool'], 'default': True, 'state': state})
        self.assertEqual((recipe['schema'], recipe['state']), (3, state))
        for prefix in toolchains.STATE_PREFIXES:
            with self.subTest(prefix=prefix):
                self.assertEqual(toolchains.validate_recipe({'schema': 3, 'name': 'x', 'version': '1', 'sources': [good],
                                                             'check': ['tool'], 'default': False,
                                                             'state': [prefix + 'x']})['state'], [prefix + 'x'])
        # Schema 3 without state, and schema 1 and 2 recipes, are unchanged.
        plain = toolchains.validate_recipe({'schema': 3, 'name': 'x', 'version': '1', 'sources': [good],
                                            'check': ['tool'], 'default': False})
        self.assertEqual(plain['schema'], 3)
        self.assertNotIn('state', plain)
        self.assertEqual(toolchains.validate_recipe({'schema': 2, 'name': 'x', 'version': '1', 'sources': [good],
                                                     'check': ['tool'], 'default': False})['schema'], 2)
        outside = ('.ssh/keys', '.gitconfig', '.config', '/hull-home/.config/x', '.local/share', '.cache/',
                   '.localx/share/y', '.local/sharex/y')
        shapes = ('.config/a/../b', '.config//b', '.config/./b', '.config/a:b', '.config/a\nb', '.config/a\rb',
                  '.config/a\0b', '.config/b/', '')
        cases = {
            **{'outside ' + path: ({'state': [path]}, 'state path ' + json.dumps(path)) for path in outside},
            **{'shape ' + repr(path): ({'state': [path]}, 'state path ' + json.dumps(path)) for path in shapes},
            'state in schema 2': ({'schema': 2, 'state': ['.config/tool']}, 'state requires schema 3'),
            'state in schema 1': ({'schema': 1, 'source': good, 'state': ['.config/tool']}, 'state requires schema 3'),
            'empty state': ({'state': []}, 'state must be a list of 1 to 16'),
            'too many paths': ({'state': [f'.config/t{i}' for i in range(17)]}, 'state must be a list of 1 to 16'),
            'not a list': ({'state': '.config/tool'}, 'state must be a list'),
            'not text': ({'state': [3]}, 'state path 3'),
            'duplicate path': ({'state': ['.config/tool', '.config/tool']}, 'each path once'),
            'nested paths': ({'state': ['.config/tool', '.config/tool/sub']}, 'lies inside state path .config/tool'),
            'image-only state': ({'sources': None, 'images': [DIGEST], 'path': [], 'env': {}, 'default': False,
                                  'state': ['.config/tool']}, 'state needs file sources'),
        }
        for label, (values, message) in cases.items():
            with self.subTest(label=label):
                values = {'schema': 3, 'sources': [good], **values}
                if values['sources'] is None:
                    del values['sources']
                self.assert_rejected(message, **values)
        # The allowed prefixes are named in the error, and .cache/ and .agents get targeted refusals.
        error = self.assert_rejected('.config/, .local/share/, .local/state/', schema=3, sources=[good],
                                     state=['.ssh/keys'])
        self.assertNotIn('.cache/', str(error))
        self.assertNotIn('Downloading', str(error))
        cache_err = self.assert_rejected('HULL_CACHE_DIR', schema=3, sources=[good], state=['.cache/tool'])
        self.assertIn('.cache/tool', str(cache_err))
        self.assertIn('/hull-cache', str(cache_err))
        for reserved in ('.agents', '.agents/skills'):
            res_err = self.assert_rejected('.agents', schema=3, sources=[good], state=[reserved])
            self.assertIn('reserved', str(res_err))
        npm_err = self.assert_rejected('.npm', schema=3, sources=[good], state=['.npm/cache'])
        self.assertIn('reserved', str(npm_err))

    def state_recipe(self, state, name='spec', **values):
        """A schema 3 recipe with one local archive source and the given state."""
        source = self.archive_source(tool_archive(), label=name, strip_components=1)
        return self.recipe(schema=3, name=name, sources=[source], state=state, env={}, **values)

    def family_shared(self, prefix):
        """A (product, path) shared directory of the family table below prefix; read, so no product is named here."""
        table = json.loads(toolchains.FAMILY_PATHS.read_text())['products']
        return next((product, path) for product, item in sorted(table.items())
                    for path in item['shared_dirs'] if path.startswith(prefix))

    def test_state_conflicts_name_every_owner(self):
        table = json.loads(toolchains.FAMILY_PATHS.read_text())['products']
        product, shared, scratch = next(
            (product, shared, scratch) for product, item in table.items()
            for shared in item['shared_dirs'] for scratch in item['scratch_dirs']
            if scratch.startswith(shared + '/'))
        recipe = toolchains.validate_recipe({'schema': 3, 'name': 'b', 'version': '2', 'check': ['tool'],
                                             'default': False, 'sources': [self.archive_source(tool_archive())],
                                             'state': ['.config/hull-x/cache', shared, '.config/tool/sub',
                                                       '.local/state/free']})
        installed = {'a': {'version': '1', 'state': ['.config/tool']}, 'b': {'version': '1', 'state': ['.local/state/free']}}
        conflicts = toolchains.state_conflicts(recipe, installed)
        self.assertEqual(conflicts, [
            ('.config/hull-x/cache', '.config/hull-x', 'the hull family (.config/hull-*)'),
            (shared, shared, 'a shared directory of ' + product),
            (shared, scratch, 'a guest scratch directory of ' + product),
            ('.config/tool/sub', '.config/tool', 'the state of toolchain a 1'),
        ])
        # Profile cache_dirs/scratch_dirs and family cache_dirs/scratch_dirs are reserved too.
        fake_profile = type('P', (), {
            'name': 'demo-hull', 'config_home': '.demo', 'shared_dirs': ('.config/demo-shared',),
            'cache_dir_paths': ('.local/share/demo-cache',), 'scratch_dirs': ('.local/state/demo-log',),
        })()
        self.assertEqual(
            toolchains.profile_paths(fake_profile),
            [('.demo', 'the configuration directory of demo-hull'),
             ('.config/demo-shared', 'a shared directory of demo-hull'),
             ('.local/share/demo-cache', 'a guest cache directory of demo-hull'),
             ('.local/state/demo-log', 'a guest scratch directory of demo-hull')],
        )
        guest_recipe = {'name': 'x', 'version': '1', 'state': ['.local/share/demo-cache/sub', '.local/state/demo-log']}
        guest_conflicts = toolchains.state_conflicts(guest_recipe, reserved=toolchains.profile_paths(fake_profile))
        self.assertEqual(guest_conflicts, [
            ('.local/share/demo-cache/sub', '.local/share/demo-cache', 'a guest cache directory of demo-hull'),
            ('.local/state/demo-log', '.local/state/demo-log', 'a guest scratch directory of demo-hull'),
        ])
        # The running wrapper's shared directories are reserved as well.
        for shared_dir in PROFILE.shared_dirs:
            with self.subTest(shared=shared_dir):
                inner = toolchains.validate_recipe({**{'schema': 3, 'name': 'c', 'version': '1', 'check': ['t'],
                                                       'default': False}, 'sources': [self.archive_source(tool_archive())],
                                                    'state': [shared_dir + '/x']})
                self.assertIn((shared_dir + '/x', shared_dir, 'a shared directory of ' + PROFILE.name),
                              toolchains.state_conflicts(inner))
        inside = {**recipe, 'state': [shared + '/sub']}
        self.assertEqual(toolchains.state_conflicts(inside), [(shared + '/sub', shared, 'a shared directory of ' + product)])
        self.assertIn((PROFILE.config_home, 'the configuration directory of ' + PROFILE.name),
                      toolchains.profile_paths())
        lines = toolchains.conflict_lines(conflicts)
        self.assertIn('state path ' + shared + ' overlaps ' + shared + ', a shared directory of ' + product, lines)

    def test_add_refuses_state_overlapping_another_toolchain_and_keeps_its_own(self):
        self.add(**{'schema': 3, 'name': 'a', 'sources': [self.archive_source(tool_archive(), label='a',
                                                                               strip_components=1)],
                    'state': ['.config/tool'], 'env': {}})
        before = self.index()
        error = self.assert_rejected('state path .config/tool/sub overlaps .config/tool, the state of toolchain a 1.0',
                                     schema=3, name='b', sources=[self.archive_source(tool_archive(command='other'),
                                                                                       label='b', strip_components=1)],
                                     state=['.config/tool/sub'], env={}, default=False)
        self.assertIn('docs/toolchains.md#toolchain-state-conflicts', str(error))
        self.assertEqual(self.index(), before)
        # A new version of a declares the same paths: no conflict with itself.
        self.add(**{'schema': 3, 'name': 'a', 'version': '2.0',
                    'sources': [self.archive_source(tool_archive(), label='a2', strip_components=1)],
                    'state': ['.config/tool'], 'env': {}})
        manifest = json.loads((self.library / 'a/toolchain.json').read_text())
        self.assertEqual((manifest['schema'], manifest['state'], manifest['version']), (3, ['.config/tool'], '2.0'))

    # The check command (toolchain-state, "Recipes can be checked before publication")

    def run_main(self, *argv, env=None):
        output, errors = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, env or self.env, clear=True), contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(errors):
            try:
                status = toolchains.main(list(argv))
            except common.SetupError as error:
                print(toolchains.PREFIX + str(error), file=sys.stderr)
                status = 1
        return status, output.getvalue(), errors.getvalue()

    def test_check_accepts_a_clean_recipe_without_touching_the_library(self):
        recipe = self.state_recipe(['.config/spec', '.local/share/spec', '.local/state/spec'])
        status, output, errors = self.run_main('check', str(recipe))
        self.assertEqual((status, errors), (0, ''))
        self.assertIn('Toolchain recipe spec 1.0 passes the check.', output)
        area = Path(self.env['HOME']) / '.config/hull-toolchain-state/spec'
        for path in ('.config/spec', '.local/share/spec', '.local/state/spec'):
            self.assertIn(PROFILE.home + '/' + path + ' <- ' + str(area / path), output)
        self.assertFalse(os.path.lexists(self.library))
        self.assertFalse(os.path.lexists(toolchains.library_path(self.env)))
        self.assertFalse(os.path.lexists(area))
        self.assertEqual(self.engine.calls, [])

    def test_check_names_the_product_of_a_conflicting_path(self):
        product, shared = self.family_shared('.local/share/')
        recipe = self.state_recipe([shared, '.config/hull-x/y'])
        status, output, errors = self.run_main('check', str(recipe))
        self.assertEqual(status, 1)
        self.assertIn('state path ' + shared + ' overlaps ' + shared + ', a shared directory of ' + product, errors)
        self.assertIn('state path .config/hull-x/y overlaps .config/hull-x, the hull family (.config/hull-*)', errors)
        self.assertNotIn('Traceback', errors)
        self.assertEqual(self.engine.calls, [])
        # Schema errors are reported the same way, by name.
        bad = self.recipe(schema=4)
        status, _, errors = self.run_main('check', str(bad))
        self.assertEqual(status, 1)
        self.assertIn('schema 4 is not supported', errors)

    def test_check_against_an_existing_library(self):
        self.add(**{'schema': 3, 'name': 'a', 'sources': [self.archive_source(tool_archive(), label='a',
                                                                               strip_components=1)],
                    'state': ['.config/tool'], 'env': {}})
        calls = len(self.engine.calls)
        env = self.env | {name('TOOLCHAINS_DIR'): str(self.library)}
        status, _, errors = self.run_main('check', str(self.state_recipe(['.config/tool/x'], name='b')), env=env)
        self.assertEqual(status, 1)
        self.assertIn('the state of toolchain a 1.0', errors)
        self.assertEqual(len(self.engine.calls), calls)
        self.assertFalse((self.library / 'b').exists())

    def test_check_and_add_never_fetch_a_conflicting_recipe(self):
        url = {'url': 'https://unreachable.invalid/tool.tar', 'sha256': 'b' * 64, 'strip_components': 1}
        clean = self.recipe(schema=3, name='remote', sources=[url], state=['.config/remote'], env={})
        with patch.object(toolchains, 'download', side_effect=AssertionError('fetched')) as fetched:
            status, output, errors = self.run_main('check', str(clean))
            self.assertEqual((status, errors), (0, ''), output)
            self.assertNotIn('Downloading', output)
            product, shared = self.family_shared('.local/share/')
            self.assert_rejected('a shared directory of ' + product, schema=3, name='remote', sources=[url],
                                 state=[shared], env={})
            fetched.assert_not_called()
        self.assertFalse(os.path.lexists(self.library))
        self.assertEqual(self.engine.calls, [])

    def test_image_recipe_validation(self):
        # Images for the session container engine: digest-pinned references or
        # local images by full ID; an image-only toolchain has no files.
        local = {'local': 'sha256:' + 'b' * 64, 'name': 'localhost/runtime:dev'}
        image_only = {'schema': 2, 'name': 'db', 'version': '16', 'images': [DIGEST],
                      'check': ['podman', 'run', '--rm', DIGEST, 'true'], 'default': False}
        recipe = toolchains.validate_recipe(image_only)
        self.assertEqual(recipe['images'], [{'image': DIGEST}])
        self.assertEqual((recipe['sources'], recipe['path'], recipe['env']), ([], [], {}))
        mixed = toolchains.validate_recipe({**image_only, 'images': [DIGEST, local], 'path': ['bin'],
                                            'sources': [{'image': DIGEST, 'path': '/opt/tool'}]})
        self.assertEqual(mixed['images'], [{'image': DIGEST}, local])
        self.assertEqual(mixed['path'], ['bin'])
        files_only = {key: item for key, item in image_only.items() if key != 'images'}
        files_only['sources'] = [{'image': DIGEST, 'path': '/opt/tool'}]
        self.assertNotIn('images', toolchains.validate_recipe(files_only))
        cases = {
            'tag only': ({'images': ['docker.io/library/postgres:16']}, '@sha256: digest'),
            'images in schema 1': ({'schema': 1, 'source': {'image': DIGEST, 'path': '/opt'}}, 'unknown key images'),
            'empty images': ({'images': []}, 'images must be a list'),
            'too many images': ({'images': [f'docker.io/x/i{n}@sha256:' + 'a' * 64 for n in range(17)]},
                                'images must be a list'),
            'duplicate image': ({'images': [DIGEST, DIGEST]}, 'each image once'),
            'short local ID': ({'images': [{**local, 'local': 'b' * 64}]}, 'full ID'),
            'local name outside localhost': ({'images': [{**local, 'name': 'docker.io/library/runtime:dev'}]},
                                             'localhost/ name'),
            'local with extra key': ({'images': [{**local, 'pull': True}]}, 'digest-pinned reference'),
            'path without files': ({'path': ['bin']}, 'path needs file sources'),
            'env without files': ({'env': {'DB_HOME': {'value': '/x'}}}, 'env needs file sources'),
            'default without files': ({'default': True}, 'default needs file sources'),
            'neither files nor images': ({'images': None}, 'missing key sources'),
        }
        for label, (values, message) in cases.items():
            with self.subTest(label=label):
                value = {key: item for key, item in (image_only | values).items() if item is not None}
                with self.assertRaises(common.SetupError) as raised:
                    toolchains.validate_recipe(value)
                self.assertIn(message, str(raised.exception))

    def image_recipe(self, **values):
        recipe = {'schema': 2, 'name': 'db', 'version': '16', 'images': [DIGEST],
                  'check': ['podman', 'run', '--rm', DIGEST, 'true'], 'default': False} | values
        path = self.base / 'db.json'
        path.write_text(json.dumps(recipe))
        return path

    def store_helpers(self):
        return [call for call in self.engine.calls if call[:1] == ['run'] and '--entrypoint' in call
                and call[call.index('--entrypoint') + 1] == 'podman']

    def test_image_recipe_pulls_into_the_store_through_an_engine_helper(self):
        # toolchain-library: Read-only image store in the library / Helper container scope.
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            toolchains.add(self.library, self.image_recipe(), self.env)
        store = self.library / '.images'
        self.assertTrue(store.is_dir())
        self.assertEqual(stat.S_IMODE(store.stat().st_mode), 0o700)
        self.assertFalse([call for call in self.engine.calls if call[:1] == ['unshare']])
        self.assertIn('Pulling ' + DIGEST + ' into the image store', output.getvalue())
        helpers = self.store_helpers()
        self.assertTrue(helpers)
        for call in helpers:
            volumes = [call[i + 1] for i, arg in enumerate(call) if arg == '--volume']
            self.assertEqual(volumes, [str(store) + ':' + toolchains.ENGINE_STORAGE])
            self.assertEqual(call[call.index('--user') + 1:call.index('--user') + 3],
                             ['podman', '--userns=keep-id:uid=1000,gid=1000'])
            self.assertEqual(call[call.index('--entrypoint') + 2], PROFILE.image('engine', 'latest'))
            # No device: the helper writes the kernel overlay format without FUSE
            # (use-native-overlay-in-session-engine, design D2).
            self.assertFalse([arg for arg in call if arg.startswith('--device') or 'fuse' in arg])
        self.assertIn(['pull', '--quiet', DIGEST], [call[call.index('--entrypoint') + 3:] for call in helpers])
        manifest = json.loads((self.library / 'db/toolchain.json').read_text())
        self.assertEqual(manifest['images'], [{'image': DIGEST, 'image_id': 'd' * 64}])
        self.assertEqual((manifest['source'], manifest['commands'], manifest['path']), ([], [], []))
        self.assertEqual(self.index()['schema'], toolchains.SCHEMA)
        # A second toolchain with the same image finds it in the store and pulls nothing.
        before = len(self.store_helpers())
        toolchains.add(self.library, self.image_recipe(name='db2'), self.env)
        pulls = [call for call in self.store_helpers()[before:] if 'pull' in call]
        self.assertEqual(pulls, [])

    def test_store_helper_trusts_the_saved_host_ca(self):
        bundle = self.base / 'bundle.pem'
        bundle.write_text('synthetic bundle')
        env = self.env | {name('TRUST_HOST_CA'): '1', name('CA_BUNDLE'): str(bundle)}
        toolchains.add(self.library, self.image_recipe(), env)
        for call in self.store_helpers():
            volumes = [call[i + 1] for i, arg in enumerate(call) if arg == '--volume']
            self.assertEqual(volumes, [str(self.library / '.images') + ':' + toolchains.ENGINE_STORAGE,
                                       str(bundle) + ':' + toolchains.ENGINE_CA + ':ro'])

    def test_local_image_is_copied_by_id_and_checked(self):
        identity = 'sha256:' + 'e' * 64
        recipe = self.image_recipe(images=[{'local': identity, 'name': 'localhost/runtime:dev'}])
        # The host engine has another image under that ID: nothing is copied.
        with self.assertRaisesRegex(common.SetupError, 'has no local image ' + identity):
            toolchains.add(self.library, recipe, self.env)
        self.assertEqual(self.engine.pipelines, [])
        self.assertFalse((self.library / 'db').exists())
        self.engine.local_images[identity] = 'e' * 64
        toolchains.add(self.library, recipe, self.env)
        (producer, consumer), = self.engine.pipelines
        self.assertEqual(producer, ['save', identity])
        self.assertEqual(consumer[consumer.index('--entrypoint') + 3:], ['load', '--quiet'])
        self.assertIn('--interactive', consumer)
        self.assertEqual(self.engine.store['localhost/runtime:dev'], 'e' * 64)
        manifest = json.loads((self.library / 'db/toolchain.json').read_text())
        self.assertEqual(manifest['images'], [{'local': identity, 'name': 'localhost/runtime:dev',
                                               'image_id': 'e' * 64}])

    def test_failed_pull_or_check_leaves_the_library_unchanged(self):
        self.engine.pull_status = 125
        with self.assertRaisesRegex(common.SetupError, 'Cannot pull ' + re.escape(DIGEST)):
            toolchains.add(self.library, self.image_recipe(), self.env)
        self.assertEqual(self.engine.store, {})
        self.assertFalse((self.library / 'db').exists())
        self.engine.pull_status = 0
        self.engine.check_status = 1
        with self.assertRaisesRegex(common.SetupError, 'toolchain check failed'):
            toolchains.add(self.library, self.image_recipe(), self.env)
        # The image pulled for the failed add is taken out of the store again.
        self.assertEqual(self.engine.store, {})
        self.assertIn(['rmi', DIGEST], [call[call.index('--entrypoint') + 3:] for call in self.store_helpers()])
        self.assertFalse((self.library / 'db').exists())

    def store_line(self):
        """The launcher's store line: every launch reports the library's image store."""
        return ('store', str(self.library / '.images'))

    def old_store(self):
        """Mark the library's store as an earlier Hull's helper leaves it."""
        marker = self.library / '.images/storage/overlay/.has-mount-program'
        marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker.write_text('true')
        return marker

    def test_old_format_store_refuses_image_toolchains_only(self):
        # toolchain-library: Old-format image store is refused / Add on an old-format store /
        # File toolchain beside an old-format store (use-native-overlay-in-session-engine, design D6).
        toolchains.add(self.library, self.recipe(), self.env)
        marker = self.old_store()
        index = (self.library / 'index.json').read_text()
        helpers = len(self.store_helpers())
        with self.assertRaisesRegex(common.SetupError, 'written for fuse-overlayfs.*--hull-toolchain remove'):
            toolchains.add(self.library, self.image_recipe(), self.env)
        self.assertEqual(len(self.store_helpers()), helpers)
        self.assertEqual(self.engine.store, {})
        self.assertFalse((self.library / 'db').exists())
        self.assertEqual((self.library / 'index.json').read_text(), index)
        self.assertEqual(self.leftovers(), [])
        toolchains.add(self.library, self.recipe(name='other', env={}, archive_bytes=tool_archive(command='other'),
                                                 check=['other']), self.env)
        toolchains.verify(self.library, 'other', self.env)
        self.assertEqual(sorted(toolchains.installed(self.library)), ['other', 'tool'])
        self.assertEqual(len(self.store_helpers()), helpers)
        self.assertEqual(marker.read_text(), 'true')

    def test_old_format_store_refuses_verify_and_keeps_remove(self):
        # toolchain-library: Verify on an old-format store / Remove from an old-format store.
        toolchains.add(self.library, self.recipe(), self.env)
        toolchains.add(self.library, self.image_recipe(), self.env)
        marker = self.old_store()
        started = len([call for call in self.engine.calls if '--detach' in call])
        checks = len(self.engine.calls)
        with self.assertRaisesRegex(common.SetupError, 'not verified: db.*written for fuse-overlayfs.*'
                                                       'Remove the image toolchains db'):
            toolchains.verify(self.library, None, self.env)
        # No check engine starts; the file toolchain is still checked.
        self.assertEqual(len([call for call in self.engine.calls if '--detach' in call]), started)
        self.assertGreater(len(self.engine.calls), checks)
        toolchains.remove(self.library, 'db', self.env)
        self.assertIn(['rmi', DIGEST], [call[call.index('--entrypoint') + 3:] for call in self.store_helpers()])
        self.assertEqual(self.engine.store, {})
        self.assertEqual(sorted(toolchains.installed(self.library)), ['tool'])
        self.assertEqual(marker.read_text(), 'true')

    def test_old_format_store_on_a_machine_host_restores_file_toolchains_only(self):
        # toolchain-library: Restore on an old-format store; the guidance names the machine removal.
        host_root = self.base / 'host-restore'
        host_root.mkdir(mode=0o700)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        toolchains.add(self.library, self.image_recipe(), env)
        toolchains.add(self.library, self.recipe(name='solo', env={}, archive_bytes=tool_archive(command='solo'),
                                                 check=['solo']), env)
        shutil.rmtree(self.library)
        self.engine.store.clear()
        self.library.mkdir(mode=0o700)
        self.old_store()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = toolchains.restore(self.library, None, env)
        self.assertEqual(status, 1)
        self.assertEqual(sorted(toolchains.installed(self.library)), ['solo'])
        self.assertIn('restore db failed: The image store', err.getvalue())
        self.assertIn('podman machine rm hull', err.getvalue())
        self.assertEqual(self.engine.store, {})

    def test_old_format_store_guidance_names_local_image_toolchains(self):
        # container-setup: Machine host with local-image toolchains; the same guidance from add, verify
        # and launch-env (rebuild-local-images-after-machine-recreation, design D1).
        identity = 'sha256:' + 'e' * 64
        self.engine.local_images[identity] = 'e' * 64
        host_root = self.base / 'host-local'
        host_root.mkdir(mode=0o700)
        machine = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        toolchains.add(self.library, self.recipe(), machine)
        toolchains.add(self.library, self.image_recipe(), machine)
        toolchains.add(self.library, self.image_recipe(name='dev', images=[{'local': identity,
                                                                            'name': 'localhost/runtime:dev'}]), machine)
        self.assertEqual(toolchains.local_image_toolchains(toolchains.installed(self.library)), ['dev'])
        self.old_store()
        rebuild = ('lived only in the machine: dev. Build each image again in the new machine, for example with '
                   'the kit that built it, then add the recipe that build writes with --hull-toolchain add')
        base = toolchains.base_reference(toolchains.INSTALLATION)

        def messages(env):
            found = []
            for call in (lambda: toolchains.add(self.library, self.image_recipe(name='db2'), env),
                         lambda: toolchains.verify(self.library, None, env),
                         lambda: toolchains.old_store_check(self.library, env)):
                with self.assertRaises(common.SetupError) as raised:
                    call()
                found.append(str(raised.exception))
            found += toolchains.launch_env(self.library, base, env=env)[1]
            return found

        on_machine = messages(machine)
        self.assertEqual(len(on_machine), 4)
        for message in on_machine:
            self.assertIn('podman machine rm hull', message)
            self.assertIn(rebuild, message)
        # Native Linux keeps its images in the host engine: no rebuild step.
        for message in messages(self.env):
            self.assertIn('Remove the image toolchains db, dev with --hull-toolchain remove', message)
            self.assertNotIn('lived only in the machine', message)
        # A machine host with no local-image toolchain gets the restore steps only.
        toolchains.remove(self.library, 'dev', machine)
        with self.assertRaises(common.SetupError) as raised:
            toolchains.old_store_check(self.library, machine)
        self.assertIn('podman machine rm hull', str(raised.exception))
        self.assertNotIn('lived only in the machine', str(raised.exception))

    def test_setup_store_check_on_an_old_format_store(self):
        # container-setup: Setup deletes an empty old-format image store / Setup stops on an
        # old-format store with image toolchains (use-native-overlay-in-session-engine, design D5).
        self.assertIsNone(toolchains.old_store_check(self.library, self.env))
        toolchains.add(self.library, self.recipe(), self.env)
        toolchains.add(self.library, self.image_recipe(), self.env)
        self.assertIsNone(toolchains.old_store_check(self.library, self.env))
        marker = self.old_store()
        with self.assertRaisesRegex(common.SetupError, 'list images in an old-format image store: db.*'
                                                       'Remove the image toolchains db with --hull-toolchain remove'):
            toolchains.old_store_check(self.library, self.env)
        with self.assertRaisesRegex(common.SetupError, 'podman machine stop hull, then podman machine rm hull'):
            toolchains.old_store_check(self.library, self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(self.base / 'host')})
        with self.assertRaisesRegex(common.SetupError, 'list images'):
            toolchains.delete_old_store(self.library, self.env)
        self.assertEqual(marker.read_text(), 'true')
        toolchains.remove(self.library, 'db', self.env)
        store = self.library / '.images'
        self.assertEqual(toolchains.old_store_check(self.library, self.env), store)
        # A session engine still on the store stops setup, naming it.
        self.engine.engines = [('project-0-engine', str(store))]
        with self.assertRaisesRegex(common.SetupError, 'still use the old-format image store.*project-0-engine'):
            toolchains.old_store_check(self.library, self.env)
        with self.assertRaisesRegex(common.SetupError, 'project-0-engine'):
            toolchains.delete_old_store(self.library, self.env)
        self.assertTrue(marker.exists())
        self.engine.engines = []
        self.assertEqual(toolchains.delete_old_store(self.library, self.env), store)
        self.assertIn(['unshare', 'rm', '-rf', '--', str(store)], self.engine.calls)
        self.assertFalse(store.exists())
        self.assertEqual(sorted(toolchains.installed(self.library)), ['tool'])
        self.assertIsNone(toolchains.old_store_check(self.library, self.env))
        self.assertIsNone(toolchains.delete_old_store(self.library, self.env))

    def test_shared_image_stays_until_its_last_toolchain_is_removed(self):
        # toolchain-library: Read-only image store in the library / Shared image.
        toolchains.add(self.library, self.image_recipe(), self.env)
        toolchains.add(self.library, self.image_recipe(name='db2'), self.env)
        toolchains.remove(self.library, 'db', self.env)
        self.assertIn(DIGEST, self.engine.store)
        self.assertNotIn(['rmi', DIGEST], [c[c.index('--entrypoint') + 3:] for c in self.store_helpers()])
        toolchains.remove(self.library, 'db2', self.env)
        self.assertEqual(self.engine.store, {})
        self.assertEqual(self.index()['toolchains'], [])

    def test_image_removal_waits_for_idle_engines(self):
        # toolchain-library: Image removal waits for idle engines.
        toolchains.add(self.library, self.image_recipe(), self.env)
        store = str(self.library / '.images')
        self.engine.engines = [('other-library-engine', str(self.base / 'elsewhere/.images')),
                               ('project-0-engine', store)]
        index = (self.library / 'index.json').read_text()
        with self.assertRaises(common.SetupError) as refused:
            toolchains.remove(self.library, 'db', self.env)
        # always-start-session-engine, design D4: every open session reads the store.
        self.assertEqual(str(refused.exception),
                         'Cannot delete ' + DIGEST + ' from the image store: every open session of any Hull wrapper '
                         'has a container engine that reads it, unless it was started with ' + PROFILE.env('ENGINE') +
                         '=0 or ' + PROFILE.env('TOOLCHAINS') + '=0 (project-0-engine). Close those sessions, then '
                         'run the command again. The library is unchanged.')
        self.assertTrue((self.library / 'db').is_dir())
        self.assertEqual((self.library / 'index.json').read_text(), index)
        self.assertIn(DIGEST, self.engine.store)
        # A replacement that drops the image is refused the same way, before any change.
        other = 'docker.io/library/other@sha256:' + 'c' * 64
        with self.assertRaisesRegex(common.SetupError, 'project-0-engine'):
            toolchains.add(self.library, self.image_recipe(images=[other]), self.env)
        self.assertNotIn(other, self.engine.store)
        # Adding images, or replacing a toolchain that keeps its images, proceeds while engines run.
        toolchains.add(self.library, self.image_recipe(name='cache', images=[other]), self.env)
        toolchains.add(self.library, self.image_recipe(version='16.1'), self.env)
        self.assertEqual(sorted(self.engine.store), sorted([DIGEST, other]))
        self.engine.engines = []
        toolchains.remove(self.library, 'db', self.env)
        self.assertEqual(sorted(self.engine.store), [other])

    def test_engines_without_the_store_do_not_block_removal(self):
        # toolchain-library: Engines that do not read the store (always-start-session-engine, design D2):
        # sessions started with <P>_ENGINE=0 have no engine, and those with <P>_TOOLCHAINS=0, or on
        # an old-format store, have an engine without the store label.
        toolchains.add(self.library, self.image_recipe(), self.env)
        self.engine.engines = [('project-0-engine', None), ('other-library-engine', str(self.base / 'x/.images'))]
        toolchains.remove(self.library, 'db', self.env)
        self.assertFalse((self.library / 'db').exists())
        self.assertEqual(self.engine.store, {})
        self.assertEqual(self.index()['toolchains'], [])

    def test_engine_listing_reads_the_json_listing(self):
        # toolchain-library: Image removal waits for idle engines, with any Podman version's listing.
        store = str(self.library / '.images')
        self.engine.engines = [('project-1-engine', store), ('elsewhere-engine', store + '-other')]
        self.assertEqual(toolchains.running_engines(self.library), ['project-1-engine'])
        listing = json.dumps([{'Names': ['b-engine', 'a-engine'], 'Labels': {toolchains.engine.STORE_LABEL: store}},
                              {'Names': ['unlabeled'], 'Labels': None}, {'Names': None, 'Labels': {}}])
        for stdout, expected in (('', []), ('[]\n', []), (listing, ['a-engine', 'b-engine'])):
            with self.subTest(stdout=stdout), patch.object(toolchains, 'run', return_value=subprocess.CompletedProcess(
                    [], 0, stdout, '')):
                self.assertEqual(toolchains.running_engines(self.library), expected)
        for stdout in ('{{.Names}}', '{"Names": []}', '[1]'):
            with self.subTest(stdout=stdout), patch.object(toolchains, 'run', return_value=subprocess.CompletedProcess(
                    [], 0, stdout, '')), self.assertRaisesRegex(common.SetupError, 'unreadable listing'):
                toolchains.running_engines(self.library)

    def test_image_check_runs_against_a_temporary_engine_without_network(self):
        # toolchain-library: Verified against the runtime image / Image check without network.
        default = self.base / 'default-seccomp.json'
        default.write_text(json.dumps({'syscalls': [{'names': ['read'], 'action': 'SCMP_ACT_ALLOW'}]}))
        self.engine.seccomp = str(default)
        toolchains.add(self.library, self.image_recipe(), self.env)
        started = next(call for call in self.engine.calls if call[:2] == ['run', '--detach'])
        name = started[started.index('--name') + 1]
        self.assertIn('--network=none', started)
        self.assertEqual(started[-2:], [PROFILE.image('engine', 'latest'), '2375'])
        volumes = [started[i + 1] for i, arg in enumerate(started) if arg == '--volume']
        self.assertEqual(volumes, [toolchains.ENGINE_STORAGE, str(self.library / '.images/storage') + ':/var/lib/shared:ro'])
        self.assertIn('--rm', started)
        check = next(call for call in self.engine.calls if call[:2] == ['run', '--rm'] and '/bin/sh' in call)
        self.assertIn('--network=container:' + name, check)
        self.assertNotIn('--network=none', check)
        for variable in ('CONTAINER_HOST', 'DOCKER_HOST'):
            self.assertIn(variable + '=tcp://127.0.0.1:2375', check)
        self.assertIn(['rm', '--force', '--volumes', '--time', '0', name], self.engine.calls)
        # The check engine starts like a session's, and is queried as its user.
        self.assertEqual(started[started.index('--user') + 1], '0:0')
        self.assertNotIn('--init', started)
        self.assertTrue([call for call in self.engine.calls if call[:4] == ['exec', '--user', 'podman', name]])
        # A toolchain without images is checked without network and without an engine.
        self.engine.calls.clear()
        toolchains.add(self.library, self.recipe(), self.env)
        self.assertFalse([call for call in self.engine.calls if call[:2] == ['run', '--detach']])
        check = next(call for call in self.engine.calls if call[:2] == ['run', '--rm'] and '/bin/sh' in call)
        self.assertIn('--network=none', check)

    def test_unready_check_engine_fails_and_is_removed(self):
        default = self.base / 'default-seccomp.json'
        default.write_text(json.dumps({'syscalls': []}))
        self.engine.seccomp = str(default)
        self.engine.engine_ready = 'false'
        with patch.object(toolchains.engine, 'READY_SECONDS', 2), patch.object(toolchains.time, 'sleep'):
            with self.assertRaisesRegex(common.SetupError, 'did not answer'):
                toolchains.add(self.library, self.image_recipe(), self.env)
        self.assertTrue([call for call in self.engine.calls if call[:3] == ['rm', '--force', '--volumes']])
        self.assertFalse((self.library / 'db').exists())
        self.assertEqual(self.engine.store, {})

    def test_images_are_listed_for_the_agent_and_reported_to_the_launcher(self):
        # toolchain-library: Self-describing library for the agent / Images listed for the agent.
        toolchains.add(self.library, self.recipe(), self.env)
        # always-start-session-engine: a library without images still reports its store.
        lines, _ = toolchains.launch_env(self.library, toolchains.base_reference(toolchains.INSTALLATION))
        self.assertIn(('store', str(self.library / '.images')), lines)
        toolchains.add(self.library, self.image_recipe(), self.env)
        mixed = self.image_recipe(name='mixed', sources=[{'image': DIGEST, 'path': '/opt/tool'}], path=['bin'])
        self.engine.image_tar = tool_archive(prefix='tool')
        toolchains.add(self.library, mixed, self.env)
        guide = (self.library / 'toolchains.md').read_text()
        # toolchain-library: Images listed for the agent (always-start-session-engine).
        text = ' '.join(guide.split())
        self.assertIn('Every session has a private container engine unless the operator started it without one, '
                      'in which case CONTAINER_HOST is unset.', text)
        self.assertIn('podman (CONTAINER_HOST) or a Docker-API client (DOCKER_HOST)', text)
        self.assertIn('images added during a session are available at once.', text)
        self.assertNotIn('no engine until the next session', text)
        self.assertEqual(guide.count('- Image: `' + DIGEST + '`, for example `podman run --rm ' + DIGEST + '`'), 2)
        items = {item['name']: item for item in self.index()['toolchains']}
        self.assertEqual(items['db']['images'], [{'reference': DIGEST, 'image_id': 'd' * 64}])
        self.assertNotIn('images', items['tool'])
        self.assertEqual(self.index()['schema'], toolchains.SCHEMA)
        # session-container-engine: Engine in every session / Library with an image.
        lines, _ = toolchains.launch_env(self.library, toolchains.base_reference(toolchains.INSTALLATION))
        self.assertIn(('store', str(self.library / '.images')), lines)
        # session-container-engine: Engine in every session / Store written for
        # fuse-overlayfs: no store line, a warning with the guidance, the other lines kept.
        self.old_store()
        old_lines, warnings = toolchains.launch_env(self.library, toolchains.base_reference(toolchains.INSTALLATION),
                                                    env=self.env)
        self.assertEqual(old_lines, [line for line in lines if line[0] != 'store'])
        self.assertTrue([line for line in old_lines if line[0] == 'path'])
        self.assertEqual(len(warnings), 1)
        self.assertRegex(warnings[0], 'container engine of this session runs without library images.*'
                                      'written for fuse-overlayfs.*'
                                      'Remove the image toolchains db, mixed with --hull-toolchain remove')
        warned = toolchains.launch_env(self.library, toolchains.base_reference(toolchains.INSTALLATION),
                                       env=self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(self.base / 'host')})[1]
        self.assertIn('podman machine rm hull', warned[0])

    def test_schema_two_recipe_with_target(self):
        source = self.archive_source(tool_archive(), strip_components=1, target='opt/tool')
        self.add(schema=2, sources=[source], path=['opt/tool/bin'])
        self.assertTrue((self.library / 'tool/opt/tool/bin/tool').is_file())
        manifest = json.loads((self.library / 'tool/toolchain.json').read_text())
        self.assertEqual(manifest['source'], [{'archive': 'part.tar', 'sha256': source['sha256'], 'target': 'opt/tool'}])
        self.assertNotIn('sources', manifest)
        self.assertEqual(self.index()['toolchains'][0]['commands'], ['tool'])

    def test_sources_merge_into_one_root(self):
        compiler = tar_bytes([('dist/rustc/bin/tool', 'file', b'#!/bin/sh\necho ok\n', 0o755),
                              ('dist/rustc/lib/core.rlib', 'file', b'core', 0o644),
                              ('dist/rustc/manifest.in', 'file', b'rustc', 0o644)])
        library = tar_bytes([('std/rust-std/lib/std.rlib', 'file', b'std', 0o644),
                             ('std/rust-std/manifest.in', 'file', b'std', 0o644)])
        sources = [self.archive_source(compiler, 'rustc', path='dist/rustc/bin', target='bin'),
                   self.archive_source(compiler, 'rustc', path='dist/rustc/lib', target='lib'),
                   self.archive_source(library, 'std', path='std/rust-std/lib', target='lib')]
        checked = []
        original_check = toolchains.check

        def record_tree(library_path, toolchain, root, *args):
            checked.extend(sorted(str(p.relative_to(root)) for p in Path(root).rglob('*') if p.is_file()))
            return original_check(library_path, toolchain, root, *args)
        with patch.object(toolchains, 'verified_copy', wraps=toolchains.verified_copy) as copy, \
                patch.object(toolchains, 'check', side_effect=record_tree):
            self.add(schema=2, sources=sources)
        # Each archive is read once per command, however many sources use it.
        self.assertEqual(copy.call_count, 2)
        # The check ran on the merged tree, before the manifest was written.
        self.assertEqual(checked, ['bin/tool', 'env.sh', 'lib/core.rlib', 'lib/std.rlib'])
        root = self.library / 'tool'
        self.assertFalse((root / 'manifest.in').exists())
        manifest = json.loads((root / 'toolchain.json').read_text())
        self.assertEqual([(r['archive'], r['path'], r['target']) for r in manifest['source']],
                         [('rustc.tar', 'dist/rustc/bin', 'bin'), ('rustc.tar', 'dist/rustc/lib', 'lib'),
                          ('std.tar', 'std/rust-std/lib', 'lib')])
        self.assertEqual(self.leftovers(), [])

    def test_sources_that_provide_the_same_file_fail(self):
        first = self.archive_source(tool_archive(), 'first', strip_components=1)
        cases = {
            'same file': (self.archive_source(tar_bytes([('x/bin/tool', 'file', b'x', 0o755)]), 'second',
                                              strip_components=1), 'bin/tool'),
            'file where a directory goes': (self.archive_source(tar_bytes([('x/bin', 'file', b'x', 0o644)]), 'third',
                                                                strip_components=1), 'bin'),
            'target below a file': (self.archive_source(tar_bytes([('x/y', 'file', b'x', 0o644)]), 'fourth',
                                                        strip_components=1, target='README/sub'), 'README'),
        }
        for label, (second, path) in cases.items():
            with self.subTest(label=label):
                error = self.assert_rejected('overlap', schema=2, sources=[first, second])
                self.assertIn('overlap at ' + path, str(error))
                self.assertFalse((self.library / 'tool').exists())
                self.assertEqual(self.leftovers(), [])

    def test_missing_archive_path_fails(self):
        source = self.archive_source(tool_archive(), path='tool-2.0/bin')
        self.assert_rejected('not found', schema=2, sources=[source])
        self.assertEqual(self.leftovers(), [])

    def test_archive_is_extracted_from_the_verified_copy(self):
        # A local archive changed after its check (for example in a workspace)
        # cannot reach the toolchain: extraction reads the private copy.
        source = self.archive_source(tool_archive(), strip_components=1)
        original = toolchains.verified_copy

        def replace_after_copy(item, library, env):
            copy = original(item, library, env)
            Path(item['archive']).write_bytes(tool_archive(extra=(('tool-1.0/evil', 'file', b'x', 0o755),)))
            return copy
        with patch.object(toolchains, 'verified_copy', side_effect=replace_after_copy):
            self.add(schema=2, sources=[source])
        self.assertTrue((self.library / 'tool/bin/tool').is_file())
        self.assertFalse((self.library / 'tool/evil').exists())

    def test_library_format_stays_readable_by_older_wrappers(self):
        # Wrappers on older reference tags read the shared library (design D3).
        self.add()
        entries = self.index()['toolchains']
        environment = toolchains.launch_env(self.library, BASE)
        recipe = json.loads(self.recipe().read_text())
        recipe.update(schema=2, sources=[recipe.pop('source')])
        path = self.base / 'tool-schema-2.json'
        path.write_text(json.dumps(recipe))
        toolchains.add(self.library, path, self.env)
        index = self.index()
        self.assertEqual(index['schema'], 1)
        self.assertEqual(index['toolchains'], entries)
        self.assertEqual(toolchains.launch_env(self.library, BASE), environment)
        manifest = json.loads((self.library / 'tool/toolchain.json').read_text())
        for key in ('name', 'version', 'default', 'commands', 'path', 'env', 'requires', 'notes', 'check', 'source',
                    'verified'):
            self.assertIn(key, manifest)
        self.assertEqual(manifest['source'], [{'archive': 'tool-tool.tar', 'sha256': recipe['sources'][0]['sha256']}])

    # Archive downloads

    def archive_server(self, routes):
        directory = self.base / 'server'
        directory.mkdir(exist_ok=True)
        server = ArchiveServer(directory, routes)
        self.addCleanup(server.close)
        # urllib takes proxies from the process environment, as on the host.
        patcher = patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in [key for key in os.environ if key.lower() in ('http_proxy', 'https_proxy', 'all_proxy')]:
            del os.environ[key]
        return server

    def trust(self, server):
        self.env.update({name('TRUST_HOST_CA'): '1', name('CA_BUNDLE'): str(server.cert)})

    def test_download_with_the_saved_host_ca(self):
        data = tool_archive()
        server = self.archive_server({'/tool.tar': (200, {}, data)})
        self.trust(server)
        self.assertNotIn(name('MAINTENANCE'), self.env)
        common_source = {'url': server.url('/tool.tar'), 'sha256': hashlib.sha256(data).hexdigest()}
        sources = [{**common_source, 'path': 'tool-1.0/bin', 'target': 'bin'},
                   {**common_source, 'path': 'tool-1.0', 'target': 'share/tool'}]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.add(schema=2, sources=sources)
        # Two sources share the archive: one download.
        self.assertEqual(server.requests, ['/tool.tar'])
        self.assertEqual(output.getvalue().count('Downloading ' + server.url('/tool.tar')), 1)
        self.assertTrue((self.library / 'tool/bin/tool').is_file())
        self.assertTrue((self.library / 'tool/share/tool/README').is_file())
        manifest = json.loads((self.library / 'tool/toolchain.json').read_text())
        self.assertEqual(manifest['source'][0], {'url': server.url('/tool.tar'), 'sha256': common_source['sha256'],
                                                 'path': 'tool-1.0/bin', 'target': 'bin'})
        self.assertEqual(self.leftovers(), [])

    def test_download_follows_https_redirects_only(self):
        data = tool_archive()
        server = self.archive_server({'/tool.tar': (200, {}, data)})
        server.routes['/moved'] = (302, {'Location': server.url('/tool.tar')}, b'')
        server.routes['/insecure'] = (302, {'Location': server.url('/tool.tar', scheme='http')}, b'')
        self.trust(server)
        source = {'sha256': hashlib.sha256(data).hexdigest(), 'strip_components': 1}
        error = self.assert_rejected('not https', schema=2, sources=[{**source, 'url': server.url('/insecure')}])
        self.assertIn(server.url('/insecure'), str(error))
        self.assertEqual(server.requests, ['/insecure'])
        self.assertFalse((self.library / 'tool').exists())
        self.assertEqual(self.leftovers(), [])
        self.add(schema=2, sources=[{**source, 'url': server.url('/moved')}])
        self.assertEqual(server.requests, ['/insecure', '/moved', '/tool.tar'])
        self.assertTrue((self.library / 'tool/bin/tool').is_file())

    def test_untrusted_certificate_fails_with_guidance(self):
        data = tool_archive()
        server = self.archive_server({'/tool.tar': (200, {}, data)})
        source = {'url': server.url('/tool.tar'), 'sha256': hashlib.sha256(data).hexdigest(), 'strip_components': 1}
        error = self.assert_rejected('Cannot download ' + server.url('/tool.tar'), schema=2, sources=[source])
        self.assertIn('host CA trust', str(error))
        self.assertFalse((self.library / 'tool').exists())
        self.assertEqual(self.leftovers(), [])

    def test_plain_http_url_is_refused_before_any_download(self):
        with patch.object(toolchains, 'download') as download:
            self.assert_rejected('https://', schema=2,
                                 sources=[{'url': 'http://localhost/tool.tar', 'sha256': '0' * 64}])
        download.assert_not_called()

    def test_failed_downloads_leave_nothing(self):
        data = tool_archive()
        server = self.archive_server({'/tool.tar': (200, {}, data)})
        self.trust(server)
        good = {'url': server.url('/tool.tar'), 'sha256': hashlib.sha256(data).hexdigest(), 'strip_components': 1}
        cases = {
            'checksum mismatch': ({**good, 'sha256': '0' * 64}, 'SHA-256 mismatch for ' + good['url']),
            'missing file': ({**good, 'url': server.url('/gone.tar')}, 'Cannot download ' + server.url('/gone.tar')),
        }
        for label, (source, message) in cases.items():
            with self.subTest(label=label):
                self.assert_rejected(message, schema=2, sources=[source])
                self.assertEqual(self.leftovers(), [])
        with patch.object(toolchains, 'DOWNLOAD_LIMIT', 16):
            self.assert_rejected('larger than 16 bytes', schema=2, sources=[good])
        self.assertEqual(self.leftovers(), [])
        self.assertFalse((self.library / 'tool').exists())

    # File-only add and listing

    def test_add_treats_bare_name_as_file_path_without_fetching(self):
        with self.assertRaises(common.SetupError) as raised:
            toolchains.add(self.library, 'java21', self.env)
        self.assertIn('is inside ' + str(self.cwd), str(raised.exception))
        with self.assertRaises(common.SetupError) as raised:
            toolchains.add(self.library, str(self.base / 'missing.json'), self.env)
        self.assertIn('Cannot read toolchain recipe', str(raised.exception))
        self.assertEqual(self.engine.calls, [])
        self.assertFalse(self.library.exists())

    def test_list_shows_only_installed_toolchains(self):
        lines = toolchains.listing(self.library, self.env)
        self.assertEqual(lines, ['Toolchain library: ' + str(self.library), 'No toolchains are installed.'])
        self.assertEqual(self.engine.calls, [])
        self.assertFalse(self.library.exists())
        self.add(version='1.0', default=False)
        lines = toolchains.listing(self.library, self.env)
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(lines[0], 'Toolchain library: ' + str(self.library))
        self.assertTrue(lines[1].startswith('tool\t1.0\tdefault=no\t'), lines)

    # Recipe location

    def project_recipe(self, relative, archive_inside=False):
        """A project directory, a recipe at project/relative, and its local archive."""
        project = self.base / 'projects/app'
        project.mkdir(parents=True, exist_ok=True)
        recipe_path = self.base / relative
        recipe_path.parent.mkdir(parents=True, exist_ok=True)
        data = tool_archive()
        archive = (project if archive_inside else self.base) / 'tool-archive.tar'
        archive.write_bytes(data)
        recipe = json.loads(self.recipe().read_text())
        recipe['source'] = {'archive': str(archive), 'sha256': hashlib.sha256(data).hexdigest(), 'strip_components': 1}
        recipe_path.write_text(json.dumps(recipe))
        os.chdir(project)
        return recipe_path

    def assert_location_refused(self, argument, inside):
        with self.assertRaises(common.SetupError) as raised:
            toolchains.add(self.library, argument, self.env)
        self.assertIn('is inside ' + str(inside), str(raised.exception))
        self.assertEqual(self.engine.calls, [])
        self.assertFalse(self.library.exists())

    def test_recipe_in_the_workspace_is_refused(self):
        self.project_recipe('projects/app/tools/java.json')
        self.assert_location_refused('tools/java.json', self.base / 'projects/app')

    def test_recipe_kept_outside_is_accepted(self):
        recipe = self.project_recipe('recipes/java.json')
        toolchains.add(self.library, str(recipe), self.env)
        self.assertTrue((self.library / 'tool/bin/tool').is_file())

    def test_saved_worktree_scope_widens_the_refusal(self):
        recipe = self.project_recipe('projects/sibling/java.json')
        with patch.object(toolchains, 'saved_worktree_scope', return_value=True):
            self.assert_location_refused(str(recipe), self.base / 'projects')
        # Without the scope, sessions started from the project do not mount its siblings.
        toolchains.add(self.library, str(recipe), self.env)
        self.assertTrue((self.library / 'tool').is_dir())

    def test_recipe_in_a_state_directory_is_refused(self):
        recipe = self.project_recipe('state/java.json')
        self.env[name('STATE_DIR')] = str(self.base / 'state')
        self.assert_location_refused(str(recipe), self.base / 'state')

    def test_local_archive_in_the_workspace_is_accepted(self):
        recipe = self.project_recipe('recipes/java.json', archive_inside=True)
        toolchains.add(self.library, str(recipe), self.env)
        self.assertTrue((self.library / 'tool/bin/tool').is_file())

    def test_saved_worktree_scope_is_read_from_the_release(self):
        release = self.base / 'release'
        release.mkdir()
        with patch.object(toolchains, 'INSTALLATION', release):
            self.assertFalse(toolchains.saved_worktree_scope())
            for saved, expected in (({'worktree': True}, True), ({'worktree': False}, False), ({}, False)):
                (release / 'setup.json').write_text(json.dumps(saved))
                self.assertEqual(toolchains.saved_worktree_scope(), expected, saved)
            (release / 'setup.json').write_text('{not json')
            with self.assertRaises(common.SetupError):
                toolchains.saved_worktree_scope()

    # Windows paths from the Windows entry

    def windows_entry(self):
        """A fake mountinfo with C: mounted on a directory of the test, as in a Podman machine."""
        self.drive = self.base / 'mnt/c'
        self.drive.mkdir(parents=True)
        mountinfo = self.base / 'mountinfo'
        mountinfo.write_text(
            '785 645 0:138 / ' + str(self.drive) + ' rw,noatime shared:266 - 9p C:\\134 '
            'rw,aname=drvfs;path=C:\\;uid=1000;gid=1000;symlinkroot=/mnt/,cache=0x5\n'
            '864 645 0:138 /Users/me/AppData/Roaming/containers /etc/containers rw,noatime shared:266 - 9p C:\\134 '
            'rw,aname=drvfs;path=C:\\;uid=1000;gid=1000\n')
        patcher = patch.object(toolchains, 'MOUNTINFO', mountinfo)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env[common.WINDOWS_ENTRY] = '/mnt/c/Programs/sandbox'

    def windows_recipe(self, archive, schema=1):
        """C:\\Work\\recipes\\java.json naming the given archive path, with C:\\Work\\recipes\\tool.tar present."""
        recipes = self.drive / 'Work/recipes'
        recipes.mkdir(parents=True, exist_ok=True)
        data = tool_archive()
        (recipes / 'tool.tar').write_bytes(data)
        recipe = json.loads(self.recipe().read_text())
        source = {'archive': archive, 'sha256': hashlib.sha256(data).hexdigest(), 'strip_components': 1}
        if schema == 1:
            recipe['source'] = source
        else:
            del recipe['source']
            recipe.update(schema=2, sources=[source])
        (recipes / 'java.json').write_text(json.dumps(recipe))

    def test_drive_mounts_come_from_mountinfo(self):
        mountinfo = self.base / 'mountinfo'
        mountinfo.write_text(
            '785 645 0:138 / /mnt/c rw - 9p C:\\134 rw,aname=drvfs;path=C:\\;uid=1000\n'
            '864 645 0:138 /Users/me /etc/containers rw - 9p C:\\134 rw,aname=drvfs;path=C:\\;uid=1000\n'
            '900 645 0:140 / /mnt/d\\040disk rw - 9p D:\\134 rw,aname=drvfs;path=D:\\;uid=1000\n'
            '901 645 0:141 / /mnt/e rw - 9p E:\\134Data rw,aname=drvfs;path=E:\\Data;uid=1000\n'
            '902 645 0:142 / /data rw - ext4 /dev/sdb rw\n')
        with patch.object(toolchains, 'MOUNTINFO', mountinfo):
            # Whole drives only: a bind of a subdirectory and a drive subdirectory are not drive roots.
            self.assertEqual(toolchains.drive_mounts(), {'c': '/mnt/c', 'd': '/mnt/d disk'})
        with patch.object(toolchains, 'MOUNTINFO', self.base / 'missing'):
            self.assertEqual(toolchains.drive_mounts(), {})

    def test_windows_recipe_and_archive_paths_are_translated(self):
        self.windows_entry()
        self.windows_recipe('C:\\Work\\recipes\\tool.tar')
        with patch.object(toolchains, 'drive_mounts', wraps=toolchains.drive_mounts) as mounts:
            toolchains.add(self.library, 'C:\\Work\\recipes\\java.json', self.env)
        self.assertTrue((self.library / 'tool/bin/tool').is_file())
        # The recipe path and its archive path.
        self.assertEqual(mounts.call_count, 2)
        # Schema 2, forward slashes and another letter case.
        self.windows_recipe('c:/Work/recipes/tool.tar', schema=2)
        toolchains.add(self.library, 'C:/Work/recipes/java.json', self.env)
        manifest = json.loads((self.library / 'tool/toolchain.json').read_text())
        self.assertEqual(manifest['source'][0]['archive'], 'tool.tar')
        # check translates the recipe path in the same way, and reads the archive path without opening it.
        self.windows_recipe('C:\\Work\\recipes\\tool.tar', schema=2)
        with patch.object(toolchains, 'drive_mounts', wraps=toolchains.drive_mounts) as mounts:
            self.assertEqual(toolchains.check_recipe('C:\\Work\\recipes\\java.json', self.env)['name'], 'tool')
        self.assertEqual(mounts.call_count, 2)
        with self.assertRaises(common.SetupError) as raised:
            toolchains.check_recipe('\\\\server\\share\\java.json', self.env)
        self.assertIn('network or device path', str(raised.exception))

    def test_windows_network_wsl_unmounted_and_missing_paths_are_refused(self):
        self.windows_entry()
        cases = {
            '\\\\server\\share\\java.json': 'network or device path',
            '\\\\wsl.localhost\\Ubuntu\\home\\java.json': 'inside a WSL distribution',
            '\\\\wsl$\\Ubuntu\\home\\java.json': 'inside a WSL distribution',
            'Z:\\recipes\\java.json': 'is on drive Z:, which this distribution does not mount',
            'C:\\Work\\missing.json': 'C:\\Work\\missing.json does not exist (' + str(self.drive) + '/Work/missing.json',
        }
        for argument, message in cases.items():
            with self.subTest(argument=argument), self.assertRaises(common.SetupError) as raised:
                toolchains.add(self.library, argument, self.env)
            self.assertIn(message, str(raised.exception))
        # The archive of a recipe on a Windows drive follows the same rules.
        self.windows_recipe('\\\\server\\share\\tool.tar')
        with self.assertRaises(common.SetupError) as raised:
            toolchains.add(self.library, 'C:\\Work\\recipes\\java.json', self.env)
        self.assertIn('network or device path', str(raised.exception))
        self.assertEqual(self.engine.calls, [])
        self.assertFalse(self.library.exists())

    def test_windows_paths_unchanged_outside_the_windows_entry(self):
        self.windows_entry()
        del self.env[common.WINDOWS_ENTRY]
        with patch.object(toolchains, 'drive_mounts') as mounts, self.assertRaises(common.SetupError) as raised:
            toolchains.add(self.library, 'C:\\Work\\recipes\\java.json', self.env)
        # A relative file name for Linux, like any other: no translation.
        self.assertIn(str(self.cwd / 'C:\\Work\\recipes\\java.json'), str(raised.exception))
        mounts.assert_not_called()

    def test_release_has_no_bundled_toolchain_catalog(self):
        self.assertFalse((ROOT / 'setup/toolchain-catalog').exists())
        self.assertFalse(hasattr(common, 'TOOLCHAIN_CATALOG'))
        self.assertFalse(any(path.startswith('setup/toolchain-catalog/') for path in common.MANIFEST))

    # Verification

    def test_check_runs_hardened_without_network(self):
        self.add()
        run = next(call for call in self.engine.calls if call[:1] == ['run'])
        for flag in ('--rm', '--network=none', '--read-only', '--userns=keep-id', '--cap-drop=all',
                     '--security-opt=no-new-privileges', '--pull=never'):
            self.assertIn(flag, run)
        self.assertIn(f'{os.getuid()}:{os.getgid()}', run)
        self.assertEqual(run[run.index('--workdir') + 1], '/')
        self.assertIn('localhost/runtime:test', run)
        mounts = [run[i + 1] for i, arg in enumerate(run) if arg == '--volume']
        self.assertTrue(any(m.endswith(':/toolchains/tool:ro,nosuid,nodev') for m in mounts), mounts)
        self.assertEqual(run[-1], 'tool')
        manifest = json.loads((self.library / 'tool/toolchain.json').read_text())
        self.assertEqual(manifest['verified']['base'], BASE)
        self.assertRegex(manifest['verified']['date'], r'^\d{4}-\d{2}-\d{2}$')

    def test_failed_check_leaves_library_unchanged(self):
        self.engine.check_status = 1
        error = self.assert_rejected('check')
        self.assertIn('check output', str(error))
        self.assertFalse((self.library / 'tool').exists())

    def test_missing_runtime_image_fails_without_build(self):
        self.engine.exists = False
        self.assert_rejected('runtime image')
        self.assertFalse(any(call[:1] in (['build'], ['pull']) for call in self.engine.calls))

    def test_verify_updates_record(self):
        self.add()
        manifest = self.library / 'tool/toolchain.json'
        value = json.loads(manifest.read_text())
        value['verified']['base'] = 'docker.io/library/other@sha256:' + 'd' * 64
        manifest.write_text(json.dumps(value))
        toolchains.verify(self.library, None, self.env)
        self.assertEqual(json.loads(manifest.read_text())['verified']['base'], BASE)
        self.assertEqual(self.index()['toolchains'][0]['verified']['base'], BASE)

    # Library changes, dependencies and conflicts

    def test_replace_and_remove_are_atomic(self):
        self.add()
        old = (self.library / 'tool/bin/tool').stat().st_ino
        self.add(version='2.0')
        self.assertNotEqual((self.library / 'tool/bin/tool').stat().st_ino, old)
        self.assertEqual(self.index()['toolchains'][0]['version'], '2.0')
        self.assertFalse(any(p.name.startswith(('.staging', '.old')) for p in self.library.iterdir()))
        toolchains.remove(self.library, 'tool')
        self.assertFalse((self.library / 'tool').exists())
        self.assertEqual(self.index()['toolchains'], [])
        with self.assertRaises(common.SetupError):
            toolchains.remove(self.library, 'tool')

    def test_changes_take_the_library_lock(self):
        self.add()
        with patch.object(toolchains.fcntl, 'flock', wraps=toolchains.fcntl.flock) as flock:
            self.add(name='other', path=['bin'], env={}, default=False)
            toolchains.remove(self.library, 'other')
        self.assertTrue(all(call.args[1] == toolchains.fcntl.LOCK_EX for call in flock.call_args_list))
        self.assertGreaterEqual(flock.call_count, 2)

    def test_requires(self):
        self.assert_rejected('missing', name='maven', requires=['java'])
        self.add(name='java', env={'JAVA_HOME': {'toolchain': ''}}, default=False,
                 archive_bytes=tool_archive(command='java'), check=['java'])
        self.assert_rejected('default', name='maven', requires=['java'], env={},
                             archive_bytes=tool_archive(command='mvn'), check=['mvn'])
        self.add(name='maven', requires=['java'], env={}, default=False,
                 archive_bytes=tool_archive(command='mvn'), check=['mvn'])
        script = (self.library / 'maven/env.sh').read_text()
        self.assertIn('. /toolchains/java/env.sh', script)
        self.assertLess(script.index('/toolchains/java/env.sh'), script.index("PATH='/toolchains/maven/bin'"))
        with self.assertRaises(common.SetupError) as raised:
            toolchains.remove(self.library, 'java')
        self.assertIn('maven', str(raised.exception))
        self.assert_rejected('cycle', name='java', requires=['maven'], default=False,
                             env={'JAVA_HOME': {'toolchain': ''}}, archive_bytes=tool_archive(command='java'),
                             check=['java'])

    def test_default_conflicts(self):
        self.add(name='java21', env={'JAVA_HOME': {'toolchain': ''}}, archive_bytes=tool_archive(command='java'),
                 check=['java'])
        error = self.assert_rejected('java21', name='java17', env={'OTHER': {'toolchain': ''}},
                                     archive_bytes=tool_archive(command='java'), check=['java'])
        self.assertIn('java', str(error))
        self.assert_rejected('JAVA_HOME', name='jdk', env={'JAVA_HOME': {'toolchain': ''}},
                             archive_bytes=tool_archive(command='jdk'), check=['jdk'])
        self.add(name='java17', env={'JAVA_HOME': {'toolchain': ''}}, default=False,
                 archive_bytes=tool_archive(command='java'), check=['java'])
        self.add(name='java21', version='21.1', env={'JAVA_HOME': {'toolchain': ''}},
                 archive_bytes=tool_archive(command='java'), check=['java'])

    # Generated files

    def test_generated_files(self):
        self.add(env={'TOOL_HOME': {'toolchain': ''}, 'TOOL_CACHE': {'value': "/tmp/tool cache'x"}},
                 notes=['Use GOTMPDIR under the workspace for go test.'])
        script = (self.library / 'tool/env.sh').read_text()
        self.assertIn("export TOOL_HOME='/toolchains/tool'", script)
        self.assertIn("export TOOL_CACHE='/tmp/tool cache'\"'\"'x'", script)
        self.assertIn("export PATH='/toolchains/tool/bin':\"$PATH\"", script)
        result = subprocess.run(['sh', '-c', '. "$1"; printf "%s" "$TOOL_CACHE"', 'sh', str(self.library / 'tool/env.sh')],
                                capture_output=True, text=True)
        self.assertEqual(result.stdout, "/tmp/tool cache'x")
        index = self.index()
        entry = index['toolchains'][0]
        self.assertEqual(index['schema'], 1)
        self.assertEqual(entry['commands'], ['tool'])
        self.assertEqual(entry['env']['TOOL_HOME'], '/toolchains/tool')
        self.assertEqual(entry['path'], ['/toolchains/tool/bin'])
        self.assertEqual(entry['source'], [{'archive': 'tool-tool.tar',
                                            'sha256': json.loads(self.recipe().read_text())['source']['sha256']}])
        guide = (self.library / 'toolchains.md').read_text()
        for needle in ('read-only', 'Do not install', 'ask the operator', '. /toolchains/tool/env.sh && tool',
                       'Use GOTMPDIR under the workspace for go test.', BASE, 'TOOL_HOME'):
            self.assertIn(needle, guide)
        for generated in ('toolchains.md', 'index.json', 'tool/env.sh', 'tool/toolchain.json'):
            text = (self.library / generated).read_text()
            self.assertNotIn(str(self.base), text, generated)
        self.assertNotIn(str(self.base), json.dumps(self.engine.calls[-1:]).replace(str(self.library), ''))

    def test_empty_library_guide(self):
        toolchains.prepare_library(self.library, avoid=())
        toolchains.render(self.library)
        self.assertIn('No toolchains are installed', (self.library / 'toolchains.md').read_text())
        self.assertEqual(self.index(), {'schema': 1, 'toolchains': []})

    # Launch environment

    def test_launch_env(self):
        self.add(name='java', env={'JAVA_HOME': {'toolchain': ''}}, archive_bytes=tool_archive(command='java'),
                 check=['java'])
        self.add(name='maven', requires=['java'], env={'M2': {'value': '/tmp/m2'}},
                 archive_bytes=tool_archive(command='mvn'), check=['mvn'])
        self.add(name='node24', env={}, default=False, archive_bytes=tool_archive(command='node'), check=['node'])
        lines, warnings = toolchains.launch_env(self.library, BASE)
        self.assertEqual(lines, [('path', '/toolchains/java/bin'), ('path', '/toolchains/maven/bin'), self.store_line(),
                                 ('env', 'JAVA_HOME', '/toolchains/java'), ('env', 'M2', '/tmp/m2')])
        self.assertEqual(warnings, [])
        lines, warnings = toolchains.launch_env(self.library, 'docker.io/library/other@sha256:' + 'e' * 64)
        self.assertEqual(lines, [self.store_line()])
        self.assertEqual(len(warnings), 2)
        self.assertTrue(all('verify' in warning for warning in warnings))

    def test_launch_env_lists_the_state_of_every_toolchain(self):
        # An empty library has no state lines.
        toolchains.render(toolchains.prepare_library(self.library, avoid=()))
        self.assertEqual(toolchains.launch_env(self.library, BASE), ([self.store_line()], []))
        self.add(schema=3, name='spec', sources=[self.archive_source(tool_archive(), label='spec', strip_components=1)],
                 state=['.config/spec', '.local/state/spec'], env={})
        self.add(schema=3, name='side', default=False, state=['.local/share/side'], env={},
                 sources=[self.archive_source(tool_archive(command='side'), label='side', strip_components=1)])
        self.add(name='plain', env={}, archive_bytes=tool_archive(command='plain'), check=['plain'])
        state = [('state', 'side', '1.0', str(self.library / 'side/toolchain.json'), '.local/share/side'),
                 ('state', 'spec', '1.0', str(self.library / 'spec/toolchain.json'), '.config/spec'),
                 ('state', 'spec', '1.0', str(self.library / 'spec/toolchain.json'), '.local/state/spec')]
        lines, _ = toolchains.launch_env(self.library, BASE)
        self.assertEqual([line for line in lines if line[0] == 'state'], state)
        # State does not depend on the default environment: a toolchain verified on another base keeps it.
        lines, warnings = toolchains.launch_env(self.library, 'docker.io/library/other@sha256:' + 'e' * 64)
        self.assertEqual(lines, [self.store_line(), *state])
        self.assertEqual(len(warnings), 2)
        # A host snapshot, when present, names the recipe.
        snapshots = self.base / 'snapshots'
        snapshots.mkdir()
        (snapshots / 'spec.json').write_text('{}')
        lines, _ = toolchains.launch_env(self.library, BASE, snapshots)
        self.assertIn(('state', 'spec', '1.0', str(snapshots / 'spec.json'), '.config/spec'), lines)
        self.assertIn(('state', 'side', '1.0', str(self.library / 'side/toolchain.json'), '.local/share/side'), lines)

    def test_launch_env_refuses_tampered_or_overlapping_state(self):
        self.add(schema=3, name='spec', sources=[self.archive_source(tool_archive(), label='spec', strip_components=1)],
                 state=['.config/spec'], env={})
        path = self.library / 'spec/toolchain.json'
        manifest = json.loads(path.read_text())
        for state in (['.ssh'], ['.config/a:b'], '.config/spec'):
            with self.subTest(state=state):
                path.write_text(json.dumps({**manifest, 'state': state}))
                with self.assertRaisesRegex(common.SetupError, 'Invalid toolchain state in the manifest of spec'):
                    toolchains.launch_env(self.library, BASE)
        path.write_text(json.dumps(manifest))
        shutil.copytree(self.library / 'spec', self.library / 'copy')
        (self.library / 'copy/toolchain.json').write_text(json.dumps({**manifest, 'name': 'copy',
                                                                       'state': ['.config/spec/inner']}))
        with self.assertRaisesRegex(common.SetupError, 'toolchain spec state .config/spec overlaps toolchain '
                                                        'copy state .config/spec/inner'):
            toolchains.launch_env(self.library, BASE)

    def test_state_survives_an_index_written_without_it(self):
        # A wrapper without toolchain state (hull-ref-12 and earlier) regenerates the index
        # from the manifests, without the state field, when it adds, removes or verifies;
        # it keeps every manifest key. State therefore comes from the manifests.
        self.add(schema=3, name='spec', sources=[self.archive_source(tool_archive(), label='spec', strip_components=1)],
                 state=['.config/spec'], env={})
        index = self.index()
        self.assertEqual(index['schema'], 1)
        self.assertNotIn('state', index['toolchains'][0])
        index['toolchains'][0] = {key: value for key, value in index['toolchains'][0].items() if key != 'state'}
        (self.library / 'index.json').write_text(json.dumps(index))
        lines, _ = toolchains.launch_env(self.library, BASE)
        self.assertIn(('state', 'spec', '1.0', str(self.library / 'spec/toolchain.json'), '.config/spec'), lines)

    def test_mirror_profiles_from_eligible_defaults(self):
        source = self.archive_source(tool_archive(), strip_components=1)
        self.add(schema=2, name='base', sources=[source], registries=['rpm'])
        image = self.image_recipe(registries=['image-rpm'])
        toolchains.add(self.library, image, self.env)
        entries = {item['name']: item for item in self.index()['toolchains']}
        self.assertEqual(entries['base']['registries'], ['rpm'])
        self.assertEqual(entries['db']['registries'], ['image-rpm'])
        guide = (self.library / 'toolchains.md').read_text()
        self.assertIn('Mirror profiles: image-rpm', guide)
        for token in ('GOPROXY', 'GOSUMDB', 'PIP_INDEX_URL', 'npm_config_registry', 'MAVEN_ARGS',
                      '/opt/hull-egress/client/cargo.toml'):
            self.assertIn(token, guide)
        lines, _ = toolchains.launch_env(self.library, BASE)
        self.assertEqual([item for item in lines if item[0] == 'registry'], [('registry', 'rpm')])
        lines, _ = toolchains.launch_env(self.library, 'docker.io/library/other@sha256:' + 'e' * 64)
        self.assertFalse([item for item in lines if item[0] == 'registry'])

    def test_add_command_prints_mirror_profiles_and_notes(self):
        source = self.archive_source(tool_archive(), strip_components=1)
        recipe = self.recipe(schema=2, name='guided', sources=[source], registries=['maven-central'],
                             notes=['Enable Maven Central with --hull-mirror add <profile.json>.'])
        output = io.StringIO()
        with patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(output):
            toolchains.main(['add', str(recipe)])
        printed = output.getvalue()
        self.assertIn('Added toolchain guided to ', printed)
        self.assertIn('Mirror profiles: maven-central', printed)
        self.assertIn('Note: Enable Maven Central with --hull-mirror add <profile.json>.', printed)

    def test_launch_env_rejects_xdg_variables_in_the_index(self):
        # A wrapper may place its state with XDG variables; Podman keeps the last
        # --env, so a toolchain value would silently move that state.
        self.add(name='java', env={'JAVA_HOME': {'toolchain': ''}}, archive_bytes=tool_archive(command='java'),
                 check=['java'])
        index = json.loads((self.library / 'index.json').read_text())
        index['toolchains'][0]['env']['XDG_CONFIG_HOME'] = '/tmp/elsewhere'
        (self.library / 'index.json').write_text(json.dumps(index))
        with self.assertRaises(common.SetupError) as raised:
            toolchains.launch_env(self.library, BASE)
        self.assertIn('XDG_CONFIG_HOME', str(raised.exception))

    def test_launch_env_rejects_the_bus_variable_in_the_index(self):
        # No wrapper provides a session bus, and --unsetenv does not remove a
        # value given with --env, so the variable is neutral and fails launches.
        self.add(name='java', env={'JAVA_HOME': {'toolchain': ''}}, archive_bytes=tool_archive(command='java'),
                 check=['java'])
        index = json.loads((self.library / 'index.json').read_text())
        index['toolchains'][0]['env']['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=/tmp/bus'
        (self.library / 'index.json').write_text(json.dumps(index))
        with self.assertRaises(common.SetupError) as raised:
            toolchains.launch_env(self.library, BASE)
        self.assertIn('DBUS_SESSION_BUS_ADDRESS', str(raised.exception))

    def test_launch_env_leaves_out_profile_variables_from_the_shared_index(self):
        # Another wrapper may have installed a toolchain that sets a variable
        # this profile protects: the session starts without that variable only.
        self.add(name='java', env={'JAVA_HOME': {'toolchain': ''}}, archive_bytes=tool_archive(command='java'),
                 check=['java'])
        variable = (PROFILE.credential_envs or (PROFILE.config_dir_env,))[0]
        index = json.loads((self.library / 'index.json').read_text())
        index['toolchains'][0]['env'][variable] = 'from-another-wrapper'
        index['toolchains'][0]['env'][PROFILE.env('IMAGE')] = 'from-another-wrapper'
        (self.library / 'index.json').write_text(json.dumps(index))
        lines, warnings = toolchains.launch_env(self.library, BASE)
        self.assertEqual(lines, [('path', '/toolchains/java/bin'), self.store_line(), ('env', 'JAVA_HOME', '/toolchains/java')])
        self.assertEqual(len(warnings), 2)
        for name in (variable, PROFILE.env('IMAGE')):
            self.assertTrue(any(name in warning and 'toolchain java' in warning for warning in warnings), warnings)

    @contextlib.contextmanager
    def agent_variables(self, *entries):
        # The shared tests declare their own agent variables, whatever this profile lists.
        value = json.loads(json.dumps(PROFILE.value))
        value['native']['protected_env'] = list(entries)
        names, prefixes = toolchains.profile_protection(toolchains.agent_profile.validate(value))
        with patch.multiple(toolchains, PROFILE_PROTECTED=names, PROFILE_PREFIXES=prefixes):
            yield

    def test_add_rejects_agent_variables(self):
        with self.agent_variables('AGENT_FLAG', 'AGENT_CODE_'):
            for variable in ('AGENT_FLAG', 'AGENT_CODE_MODE', 'agent_code_mode'):
                with self.subTest(variable=variable), self.assertRaises(common.SetupError) as raised:
                    self.add(name='java', env={variable: {'value': 'x'}}, archive_bytes=tool_archive(command='java'),
                             check=['java'])
                self.assertIn('protected', str(raised.exception))
                self.assertFalse((self.library / 'java').exists())
            # A name that only shares the start of an agent variable is not protected.
            self.add(name='java', env={'AGENT_FLAGS': {'value': 'x'}}, archive_bytes=tool_archive(command='java'),
                     check=['java'])

    def test_launch_env_leaves_out_agent_variables_from_the_shared_index(self):
        self.add(name='java', env={'JAVA_HOME': {'toolchain': ''}}, archive_bytes=tool_archive(command='java'),
                 check=['java'])
        index = json.loads((self.library / 'index.json').read_text())
        index['toolchains'][0]['env'].update(AGENT_FLAG='1', AGENT_CODE_MODE='allow')
        (self.library / 'index.json').write_text(json.dumps(index))
        with self.agent_variables('AGENT_FLAG', 'AGENT_CODE_'):
            lines, warnings = toolchains.launch_env(self.library, BASE)
        self.assertEqual(lines, [('path', '/toolchains/java/bin'), self.store_line(), ('env', 'JAVA_HOME', '/toolchains/java')])
        self.assertEqual(len(warnings), 2)
        for variable in ('AGENT_FLAG', 'AGENT_CODE_MODE'):
            self.assertTrue(any(variable in warning and 'toolchain java' in warning for warning in warnings), warnings)

    def test_launch_env_command_output(self):
        self.add()
        result = subprocess.run([sys.executable, '-I', str(ROOT / 'setup/toolchains.py'), 'launch-env',
                                 '--library', str(self.library), '--avoid', str(self.base / 'workspace')],
                                capture_output=True, text=True, env={'HOME': self.env['HOME'], 'PATH': os.environ['PATH']})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(),
                         ['library\t' + str(self.library), 'path\t/toolchains/tool/bin', '\t'.join(self.store_line()),
                          'env\tTOOL_HOME\t/toolchains/tool'])
        self.add(schema=3, name='spec', default=False, state=['.config/spec'], env={},
                 sources=[self.archive_source(tool_archive(command='spec'), label='spec', strip_components=1)])
        result = subprocess.run([sys.executable, '-I', str(ROOT / 'setup/toolchains.py'), 'launch-env',
                                 '--library', str(self.library)],
                                capture_output=True, text=True, env={'HOME': self.env['HOME'], 'PATH': os.environ['PATH']})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1],
                         'state\tspec\t1.0\t' + str(self.library / 'spec/toolchain.json') + '\t.config/spec')
        # The library must stay outside the toolchain state area.
        area = Path(self.env['HOME']) / '.config/hull-toolchain-state'
        result = subprocess.run([sys.executable, '-I', str(ROOT / 'setup/toolchains.py'), 'launch-env',
                                 '--library', str(area / 'library')],
                                capture_output=True, text=True, env={'HOME': self.env['HOME'], 'PATH': os.environ['PATH']})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('overlaps ' + str(area), result.stderr)
        result = subprocess.run([sys.executable, '-I', str(ROOT / 'setup/toolchains.py'), 'launch-env',
                                 '--library', str(self.library), '--avoid', str(self.library / 'x')],
                                capture_output=True, text=True, env={'HOME': self.env['HOME'], 'PATH': os.environ['PATH']})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')

    def test_launch_env_command_on_an_old_format_store(self):
        # session-container-engine: Store written for fuse-overlayfs (use-native-overlay-in-session-engine, design D6).
        self.add()
        toolchains.add(self.library, self.image_recipe(), self.env)
        command = [sys.executable, '-I', str(ROOT / 'setup/toolchains.py'), 'launch-env', '--library', str(self.library)]
        environment = {'HOME': self.env['HOME'], 'PATH': os.environ['PATH']}
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('store\t' + str(self.library / '.images'), result.stdout.splitlines())
        self.old_store()
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(),
                         ['library\t' + str(self.library), 'path\t/toolchains/tool/bin', 'env\tTOOL_HOME\t/toolchains/tool'])
        self.assertIn('the container engine of this session runs without library images', result.stderr)
        self.assertIn('Remove the image toolchains db with --hull-toolchain remove', result.stderr)

    def test_launch_env_initializes_the_image_store(self):
        # session-container-engine: Empty image store at launch (always-start-session-engine, design D3).
        command = [sys.executable, '-I', str(ROOT / 'setup/toolchains.py'), 'launch-env', '--library', str(self.library)]
        environment = {'HOME': self.env['HOME'], 'PATH': os.environ['PATH']}
        store = self.library / '.images'
        locks = [store / 'storage/overlay-images/images.lock', store / 'storage/overlay-layers/layers.lock']
        # New library: created by the launch, with the store line and the skeleton.
        self.assertFalse(self.library.exists())
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('store\t' + str(store), result.stdout.splitlines())
        self.assertTrue(all(lock.is_file() for lock in locks))
        self.assertFalse(toolchains.store_format_old(self.library))
        # A store directory left without lock files, as by a failed add, is initialized.
        shutil.rmtree(store / 'storage/overlay-images')
        shutil.rmtree(store / 'storage/overlay-layers')
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('store\t' + str(store), result.stdout.splitlines())
        self.assertTrue(all(lock.is_file() for lock in locks))
        # A store with images keeps every file unchanged.
        locks[0].write_bytes(b'lock state')
        (store / 'storage/overlay-images/images.json').write_text('[{"id": "' + 'd' * 64 + '"}]')
        (store / 'storage/overlay' / ('l' * 26)).mkdir(parents=True)
        (store / 'storage/overlay/.has-mount-program').write_text('false')

        def files():
            return {str(path): (path.lstat().st_mode, path.lstat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
                    for path in sorted(store.rglob('*')) if not path.is_dir()}
        before = files()
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('store\t' + str(store), result.stdout.splitlines())
        self.assertEqual(files(), before)
        # A .images symbolic link fails, naming the path, and nothing is created at its target.
        elsewhere = self.base / 'store-link-target'
        elsewhere.mkdir(mode=0o700)
        shutil.rmtree(store)
        store.symlink_to(elsewhere)
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertIn(str(store) + ' is a symbolic link', result.stderr)
        self.assertIn('set ' + PROFILE.env('ENGINE') + '=0 to start without a container engine', result.stderr)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_launch_env_without_an_engine_leaves_the_store_alone(self):
        # session-container-engine: Empty image store at launch / Session without an engine.
        command = [sys.executable, '-I', str(ROOT / 'setup/toolchains.py'), 'launch-env', '--library', str(self.library),
                   '--no-engine']
        environment = {'HOME': self.env['HOME'], 'PATH': os.environ['PATH']}
        store = self.library / '.images'
        # A new library gets no store and no store line.
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ['library\t' + str(self.library)])
        self.assertFalse(os.path.lexists(store))
        # A .images symbolic link is neither checked nor followed.
        elsewhere = self.base / 'store-link-target'
        elsewhere.mkdir(mode=0o700)
        store.symlink_to(elsewhere)
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ['library\t' + str(self.library)])
        self.assertEqual(list(elsewhere.iterdir()), [])
        store.unlink()
        # An old-format store with image toolchains gives no warning about an engine.
        self.add()
        toolchains.add(self.library, self.image_recipe(), self.env)
        self.old_store()
        lines, warnings = toolchains.launch_env(self.library, toolchains.base_reference(toolchains.INSTALLATION),
                                                env=self.env, engine_enabled=False)
        self.assertEqual(warnings, [])
        self.assertFalse([line for line in lines if line[0] == 'store'])
        self.assertTrue([line for line in lines if line[0] == 'path'])
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('container engine', result.stderr)
        self.assertNotIn('store\t' + str(store), result.stdout.splitlines())
        # Unknown options still fail.
        result = subprocess.run(command + ['--engine'], capture_output=True, text=True, env=environment)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--no-engine', result.stderr)

    def test_launch_env_labels_only_a_library_it_creates_on_selinux_engines(self):
        # support-enforcing-selinux-sessions, design D5: an SELinux launch labels a
        # library it creates before its index exists; an existing one is checked
        # by the launcher, never relabeled here.
        tools = self.base / 'tools'
        tools.mkdir()
        log = self.base / 'chcon.log'
        (tools / 'chcon').write_text('#!/bin/sh\n'
                                     'for last; do :; done\n'
                                     'if [ -e "$last/index.json" ]; then state=indexed; else state=empty; fi\n'
                                     'echo "$* $state" >> "$CHCON_LOG"\n'
                                     '[ -z "$CHCON_FAIL" ] || { echo "chcon: Operation not supported" >&2; exit 1; }\n')
        (tools / 'chcon').chmod(0o755)
        env = {'HOME': self.env['HOME'], 'PATH': f'{tools}:{os.environ["PATH"]}', 'CHCON_LOG': str(log)}

        def launch(library, *options, accessible=False, **extra):
            # A fixed-context workspace is already accessible. Control this one
            # filesystem probe so both labeling paths run on every host.
            with patch.object(toolchains, 'container_accessible', return_value=accessible):
                return self.run_main('launch-env', '--library', str(library), '--avoid',
                                     str(self.base / 'workspace'), *options, env=env | extra)

        def labeled():
            return log.read_text().splitlines() if log.exists() else []

        status, _, errors = launch(self.library, '--selinux')
        self.assertEqual(status, 0, errors)
        self.assertEqual(labeled(), [f'-t container_file_t -l s0 -- {self.library} empty'])
        self.assertTrue((self.library / 'index.json').is_file())
        self.assertEqual(launch(self.library, '--selinux')[0], 0)
        self.assertEqual(launch(self.base / 'fixed-context', '--selinux', accessible=True)[0], 0)
        self.assertEqual(launch(self.base / 'unlabeled')[0], 0)
        self.assertEqual(len(labeled()), 1)
        refused = self.base / 'refused'
        status, output, errors = launch(refused, '--selinux', CHCON_FAIL='1')
        self.assertNotEqual(status, 0)
        self.assertIn('Operation not supported', errors)
        self.assertEqual(output, '')
        self.assertFalse((refused / 'index.json').exists())

    def test_add_and_verify_respect_selinux_labels(self):
        # support-selinux-toolchains-and-ca, design D1: add labels only a new
        # library while empty; add and verify refuse existing unlabeled libraries
        # before any fetch or container operation and never relabel them.
        self.engine.selinux = 'true'
        recipe = self.recipe()
        labeled = []
        accessible = set()

        def fake_accessible(path):
            return Path(path).resolve() in accessible

        def fake_label(path, *, recursive=False):
            path = Path(path).resolve()
            self.assertFalse(recursive)
            self.assertEqual(list(path.iterdir()), [])
            labeled.append(path)
            accessible.add(path)

        with patch.object(toolchains, 'container_accessible', side_effect=fake_accessible), \
                patch.object(toolchains, 'label_for_containers', side_effect=fake_label):
            # New library created by add gets the shared label while empty.
            toolchains.add(self.library, str(recipe), self.env)
            self.assertEqual(labeled, [self.library.resolve()])
            # Re-adding and verifying a labeled library calls no chcon.
            toolchains.add(self.library, str(recipe), self.env)
            toolchains.verify(self.library, 'tool', self.env)
            self.assertEqual(labeled, [self.library.resolve()])

            # Existing unlabeled library is refused before any fetch or check,
            # with platform-aware setup and chcon guidance.
            unlabeled = self.base / 'unlabeled lib'
            unlabeled.mkdir(mode=0o700)
            for label_case, extra_env, expected_hint in (
                ('linux', {}, 'run --hull-setup, or label it with: '),
                ('macos', {'WRAPPER_MACOS_INSTALLATION': '/guest/install'},
                 f'run {PROFILE.wrapper} --hull-setup from its checkout on the Mac, or label it inside the machine (podman machine ssh) with: '),
                ('windows', {common.WINDOWS_ENTRY: '/mnt/c/win'},
                 f'run {PROFILE.name}.ps1 --hull-setup from Windows, or label it with: '),
            ):
                with self.subTest(case=label_case):
                    self.engine.calls.clear()
                    with self.assertRaises(common.SetupError) as raised:
                        toolchains.add(unlabeled, str(recipe), self.env | extra_env)
                    message = str(raised.exception)
                    self.assertIn(f'toolchain library has no container label on this SELinux host: {unlabeled.resolve()}',
                                  message)
                    self.assertIn(expected_hint, message)
                    self.assertIn(f"chcon -R -t container_file_t -l s0 -- '{unlabeled.resolve()}'", message)
                    self.assertEqual(self.engine.calls, [['info', '--format', '{{.Host.Security.SELinuxEnabled}}']])
                    self.assertEqual(list(unlabeled.iterdir()), [])
            self.engine.calls.clear()
            with self.assertRaises(common.SetupError) as raised:
                toolchains.verify(unlabeled, None, self.env)
            self.assertIn('has no container label on this SELinux host', str(raised.exception))
            self.assertEqual(self.engine.calls, [['info', '--format', '{{.Host.Security.SELinuxEnabled}}']])
            self.assertEqual(labeled, [self.library.resolve()])

            # Existing fixed-context / accessible library is accepted with no chcon.
            accessible.add(unlabeled.resolve())
            toolchains.add(unlabeled, str(recipe), self.env)
            self.assertEqual(labeled, [self.library.resolve()])

        # A failing chcon on a newly created library removes the empty directory
        # before any fetch or container operation.
        failing = self.base / 'failing-library'
        self.engine.calls.clear()
        with patch.object(toolchains, 'container_accessible', return_value=False), \
                patch.object(toolchains, 'label_for_containers', side_effect=common.SetupError('chcon: denied')):
            with self.assertRaisesRegex(common.SetupError, 'chcon: denied'):
                toolchains.add(failing, str(recipe), self.env)
        self.assertFalse(failing.exists())
        self.assertEqual(self.engine.calls, [['info', '--format', '{{.Host.Security.SELinuxEnabled}}']])

        # Unverifiable SELinux state fails before creating the library.
        invalid = self.base / 'invalid-selinux-library'
        for bad_value, bad_status in (('', 0), ('yes', 0), ('true\ntrue', 0), ('true', 1)):
            with self.subTest(value=bad_value, status=bad_status):
                self.engine.selinux = bad_value
                self.engine.selinux_status = bad_status
                with self.assertRaisesRegex(common.SetupError, 'unverifiable SELinux state'):
                    toolchains.add(invalid, str(recipe), self.env)
                self.assertFalse(invalid.exists())

        # With SELinux disabled, neither container_accessible nor chcon is called.
        self.engine.selinux = 'false'
        self.engine.selinux_status = 0
        disabled = self.base / 'disabled-selinux-library'
        with patch.object(toolchains, 'container_accessible', side_effect=AssertionError('unexpected check')), \
                patch.object(toolchains, 'label_for_containers', side_effect=AssertionError('unexpected chcon')):
            toolchains.add(disabled, str(recipe), self.env)
            toolchains.verify(disabled, 'tool', self.env)

    def test_list_remove_and_verify_do_not_create_a_missing_library(self):
        missing = self.base / 'missing-library'
        self.engine.calls.clear()
        lines = toolchains.listing(missing, self.env)
        self.assertFalse(missing.exists())
        self.assertEqual(self.engine.calls, [])
        self.assertIn('No toolchains are installed.', lines)
        with self.assertRaisesRegex(common.SetupError, 'toolchain is not installed: tool'):
            toolchains.remove(missing, 'tool', self.env)
        self.assertFalse(missing.exists())
        with self.assertRaisesRegex(common.SetupError, 'toolchain is not installed: tool'):
            toolchains.verify(missing, 'tool', self.env)
        self.assertFalse(missing.exists())
        toolchains.verify(missing, None, self.env)
        self.assertFalse(missing.exists())
        self.assertEqual(self.engine.calls, [])

    def test_base_reference(self):
        self.assertRegex(BASE, r'^\S+@sha256:[a-f0-9]{64}$')
        fake = self.base / 'release'
        fake.mkdir()
        for text in ('FROM example:latest\n', 'FROM a@sha256:' + 'a' * 64 + '\nFROM b@sha256:' + 'b' * 64 + '\n'):
            (fake / 'Containerfile').write_text(text)
            with self.subTest(text=text), self.assertRaises(common.SetupError):
                toolchains.base_reference(fake)

    # Host-persisted toolchain recipes & restore (persist-sandbox-data-on-host)

    def test_host_recipe_snapshot_saved_on_add_deleted_on_remove_and_unchanged_on_failure(self):
        host_root = self.base / 'host-hull'
        host_root.mkdir(mode=0o700)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        recipes = host_root / 'shared' / 'toolchains'
        # Failed add (bad check command) writes no snapshot.
        self.engine.check_status = 1
        bad = self.recipe(name='broken', check=['broken'])
        with self.assertRaises(common.SetupError):
            toolchains.add(self.library, bad, env)
        self.assertFalse((recipes / 'broken.json').exists())
        self.engine.check_status = 0
        # Successful add persists canonical schema-2 recipe JSON with mode 0600 (including image-only recipes).
        archive_recipe = self.recipe(name='java', version='21.0', env={'JAVA_HOME': {'toolchain': ''}},
                                     archive_bytes=tool_archive(command='java'), check=['java'])
        toolchains.add(self.library, archive_recipe, env)
        snapshot = recipes / 'java.json'
        self.assertTrue(snapshot.is_file())
        self.assertEqual(snapshot.stat().st_mode & 0o777, 0o600)
        parsed = json.loads(snapshot.read_text())
        self.assertEqual(parsed['schema'], 2)
        self.assertEqual(parsed['name'], 'java')
        self.assertIn('sources', parsed)
        # Image-only recipe serializes image references as strings so validate_recipe accepts it cleanly.
        img_recipe = self.image_recipe(name='db')
        toolchains.add(self.library, img_recipe, env)
        img_snapshot = recipes / 'db.json'
        self.assertTrue(img_snapshot.is_file())
        toolchains.validate_recipe(json.loads(img_snapshot.read_text()))
        # Remove deletes the snapshot.
        toolchains.remove(self.library, 'db', env)
        self.assertFalse(img_snapshot.exists())
        toolchains.remove(self.library, 'java', env)
        self.assertFalse(snapshot.exists())

    def test_remove_and_replacing_add_keep_state_data(self):
        # toolchain-state, "Removing a toolchain keeps its state".
        for env in (self.env, self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(self.base / 'host-keep')}):
            with self.subTest(host_root='WRAPPER_HOST_SANDBOX_DIR' in env):
                if 'WRAPPER_HOST_SANDBOX_DIR' in env:
                    (self.base / 'host-keep').mkdir(mode=0o700)
                marker = toolchains.state_area(env) / 'spec/.config/spec/config.json'
                marker.parent.mkdir(parents=True)
                marker.write_text('kept')

                def add(version):
                    source = self.archive_source(tool_archive(), label='spec-' + version, strip_components=1)
                    toolchains.add(self.library, self.recipe(schema=3, name='spec', version=version, sources=[source],
                                                             state=['.config/spec'], env={}), env)
                add('1.0')
                add('2.0')
                self.assertEqual(marker.read_text(), 'kept')
                toolchains.remove(self.library, 'spec', env)
                self.assertEqual(marker.read_text(), 'kept')
                add('3.0')
                self.assertEqual(marker.read_text(), 'kept')
                self.assertEqual(sorted(path.name for path in marker.parent.iterdir()), ['config.json'])
                toolchains.remove(self.library, 'spec', env)

    def test_schema_three_snapshot_and_restore_keep_state(self):
        host_root = self.base / 'host-state'
        host_root.mkdir(mode=0o700)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        state = ['.config/spec', '.local/share/spec']
        source = self.archive_source(tool_archive(), label='spec', strip_components=1)
        toolchains.add(self.library, self.recipe(schema=3, name='spec', sources=[source], state=state, env={}), env)
        snapshot = json.loads((host_root / 'shared/toolchains/spec.json').read_text())
        self.assertEqual((snapshot['schema'], snapshot['state']), (3, state))
        self.assertEqual(toolchains.validate_recipe(snapshot)['state'], state)
        # The state directories of the previous machine stay where they were.
        marker = host_root / 'shared/.config/hull-toolchain-state/spec/.config/spec/config.json'
        marker.parent.mkdir(parents=True)
        marker.write_text('{}')
        shutil.rmtree(self.library)
        self.assertEqual(toolchains.restore(self.library, None, env), 0)
        manifest = json.loads((self.library / 'spec/toolchain.json').read_text())
        self.assertEqual((manifest['schema'], manifest['state']), (3, state))
        self.assertEqual(marker.read_text(), '{}')

    def test_restore_dependency_order_single_target_skip_and_missing_local_archive(self):
        host_root = self.base / 'host-restore'
        host_root.mkdir(mode=0o700)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        # Install java, maven (requires java), and solo (independent).
        java_recipe = self.recipe(name='java', env={'JAVA_HOME': {'toolchain': ''}},
                                  archive_bytes=tool_archive(command='java'), check=['java'])
        maven_recipe = self.recipe(name='maven', requires=['java'], env={},
                                   archive_bytes=tool_archive(command='mvn'), check=['mvn'])
        solo_recipe = self.recipe(name='solo', env={},
                                  archive_bytes=tool_archive(command='solo'), check=['solo'])
        toolchains.add(self.library, java_recipe, env)
        toolchains.add(self.library, maven_recipe, env)
        toolchains.add(self.library, solo_recipe, env)
        # Simulate fresh Podman Machine: wipe guest library completely.
        shutil.rmtree(self.library)
        self.assertFalse(self.library.exists())
        # Single-target restore of maven restores java first, then maven, and does NOT install solo.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = toolchains.restore(self.library, 'maven', env)
        self.assertEqual(status, 0)
        self.assertEqual(sorted(toolchains.installed(self.library)), ['java', 'maven'])
        self.assertLess(out.getvalue().index('Restored toolchain java'),
                        out.getvalue().index('Restored toolchain maven'))
        # Full restore skips already-installed java/maven and installs solo.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = toolchains.restore(self.library, None, env)
        self.assertEqual(status, 0)
        self.assertEqual(sorted(toolchains.installed(self.library)), ['java', 'maven', 'solo'])
        self.assertIn('Skipped toolchain java', out.getvalue())
        self.assertIn('Restored toolchain solo', out.getvalue())
        # Missing local archive for java causes java and dependent maven to fail while independent solo still restores.
        shutil.rmtree(self.library)
        java_archive = Path(json.loads((host_root / 'shared/toolchains/java.json').read_text())['sources'][0]['archive'])
        java_archive.unlink()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = toolchains.restore(self.library, None, env)
        self.assertEqual(status, 1)
        self.assertEqual(sorted(toolchains.installed(self.library)), ['solo'])
        self.assertIn('local archive not found', err.getvalue())
        self.assertIn('required toolchain failed to restore: java', err.getvalue())

    def test_restore_reports_a_local_image_lost_with_the_machine(self):
        # toolchain-library: Restore reports local images lost with the machine
        # (rebuild-local-images-after-machine-recreation, design D2).
        identity = 'sha256:' + 'e' * 64
        self.engine.local_images[identity] = 'e' * 64
        host_root = self.base / 'host-local-restore'
        host_root.mkdir(mode=0o700)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        db = self.recipe(schema=2, name='db', env={}, check=['db'], default=False,
                         sources=[self.archive_source(tool_archive(command='db'), label='db-part', strip_components=1)],
                         images=[{'local': identity, 'name': 'localhost/runtime:dev'}])
        solo = self.recipe(name='solo', env={}, archive_bytes=tool_archive(command='solo'), check=['solo'])
        toolchains.add(self.library, db, env)
        toolchains.add(self.library, solo, env)
        # The machine is recreated: the library, the store and the local image are gone.
        shutil.rmtree(self.library)
        self.engine.store.clear()
        del self.engine.local_images[identity]
        helpers, pipelines = len(self.store_helpers()), len(self.engine.pipelines)
        out, err = io.StringIO(), io.StringIO()
        with patch.object(toolchains, 'extract_sources', wraps=toolchains.extract_sources) as extract, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = toolchains.restore(self.library, None, env)
        self.assertEqual(status, 1)
        self.assertEqual(sorted(toolchains.installed(self.library)), ['solo'])
        self.assertIn('restore db failed: local image ' + identity + ' (localhost/runtime:dev) is not in the '
                      "machine's engine: recreating the machine loses local images; build it again there, for "
                      'example with the kit that built it, and add the recipe that build writes', err.getvalue())
        self.assertIn('Restored toolchain solo', out.getvalue())
        # Nothing of db was fetched, copied or stored.
        self.assertEqual([call.args[0]['name'] for call in extract.call_args_list], ['solo'])
        self.assertEqual(len(self.store_helpers()), helpers)
        self.assertEqual(len(self.engine.pipelines), pipelines)
        self.assertEqual(self.engine.store, {})
        # With the image still in the machine's engine, the saved recipe is restored.
        self.engine.local_images[identity] = 'e' * 64
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = toolchains.restore(self.library, None, env)
        self.assertEqual(status, 0)
        self.assertEqual(sorted(toolchains.installed(self.library)), ['db', 'solo'])
        self.assertEqual(self.engine.store['localhost/runtime:dev'], 'e' * 64)

    def test_restore_rejects_untrusted_symlink_or_mismatched_saved_recipes(self):
        host_root = self.base / 'host-bad-recipes'
        recipes = host_root / 'shared' / 'toolchains'
        recipes.mkdir(mode=0o700, parents=True)
        env = self.env | {'WRAPPER_HOST_SANDBOX_DIR': str(host_root)}
        # Empty directory reports no saved recipes cleanly; named request fails.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(toolchains.restore(self.library, None, env), 0)
        self.assertIn('No saved toolchain recipes', out.getvalue())
        with self.assertRaisesRegex(common.SetupError, 'saved toolchain recipe is not found'):
            toolchains.restore(self.library, 'missing', env)
        # Filename mismatch rejected before any fetch.
        good_data = {'schema': 2, 'name': 'realname', 'version': '1.0',
                     'sources': [{'url': 'https://example.test/a.tar', 'sha256': 'a' * 64}],
                     'check': ['tool'], 'default': False}
        bad_file = recipes / 'othername.json'
        bad_file.write_text(json.dumps(good_data))
        bad_file.chmod(0o600)
        with self.assertRaisesRegex(common.SetupError, 'does not match its name'):
            toolchains.restore(self.library, None, env)
        bad_file.unlink()
        # Symlinked recipe file rejected before any fetch.
        outside = self.base / 'outside-recipe.json'
        outside.write_text(json.dumps(good_data))
        outside.chmod(0o600)
        (recipes / 'realname.json').symlink_to(outside)
        with self.assertRaisesRegex(common.SetupError, 'regular file'):
            toolchains.restore(self.library, None, env)

    def test_load_recipe_hardening_and_0644_compatibility(self):
        good = {'schema': 2, 'name': 'oktool', 'version': '1.0',
                'sources': [{'url': 'https://example.test/a.tar', 'sha256': 'a' * 64}],
                'check': ['tool'], 'default': False}
        # 0o644 regular file (as written by rocky9-systemd-toolchain / al2023-systemd-toolchain build.sh) is accepted.
        f644 = self.base / 'ok644.json'
        f644.write_text(json.dumps(good))
        f644.chmod(0o644)
        self.assertEqual(toolchains.load_recipe(f644)['name'], 'oktool')
        # Group/other writable rejected.
        f666 = self.base / 'bad666.json'
        f666.write_text(json.dumps(good))
        f666.chmod(0o666)
        with self.assertRaisesRegex(common.SetupError, 'group/other writable'):
            toolchains.load_recipe(f666)
        # Hardlinked recipe rejected.
        linked = self.base / 'linked.json'
        os.link(f644, linked)
        with self.assertRaisesRegex(common.SetupError, 'hard links'):
            toolchains.load_recipe(linked)
        linked.unlink()
        # Duplicate JSON key rejected.
        dup = self.base / 'dup.json'
        dup.write_text('{"schema": 2, "schema": 2, "name": "oktool"}')
        dup.chmod(0o600)
        with self.assertRaisesRegex(common.SetupError, 'Duplicate JSON key|Cannot read'):
            toolchains.load_recipe(dup)


class StoreFormatTests(unittest.TestCase):
    """toolchain-library: Old-format image store is refused (use-native-overlay-in-session-engine, design D4)."""

    def setUp(self):
        self.library = Path(tempfile.mkdtemp(dir=test_setting('TEST_TMPDIR'))).resolve()
        self.addCleanup(shutil.rmtree, self.library, ignore_errors=True)
        self.marker = self.library / '.images/storage/overlay/.has-mount-program'

    def write(self, content):
        self.marker.parent.mkdir(parents=True, exist_ok=True)
        self.marker.write_bytes(content)

    def test_missing_store_or_marker_is_not_old(self):
        self.assertFalse(toolchains.store_format_old(self.library))
        self.assertFalse((self.library / '.images').exists())
        self.marker.parent.mkdir(parents=True)
        self.assertFalse(toolchains.store_format_old(self.library))

    def test_marker_content_decides(self):
        for content, old in ((b'true', True), (b'true\n', True), (b' true \n', True), (b'false', False),
                             (b'', False), (b'yes', False), (b'True', False)):
            with self.subTest(content=content):
                self.write(content)
                self.assertIs(toolchains.store_format_old(self.library), old)

    def test_unsafe_marker_fails_closed(self):
        self.write(b'false' + b' ' * 64)
        self.assertTrue(toolchains.store_format_old(self.library))
        self.marker.unlink()
        target = self.library / 'elsewhere'
        target.write_bytes(b'false')
        self.marker.symlink_to(target)
        self.assertTrue(toolchains.store_format_old(self.library))
        self.marker.unlink()
        self.marker.mkdir()
        self.assertTrue(toolchains.store_format_old(self.library))
        self.marker.rmdir()
        self.write(b'false')
        self.marker.chmod(0)
        self.addCleanup(self.marker.chmod, 0o600)
        if os.geteuid() != 0:
            self.assertTrue(toolchains.store_format_old(self.library))


if __name__ == '__main__':
    unittest.main()
