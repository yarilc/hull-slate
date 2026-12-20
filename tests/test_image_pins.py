"""Credential-free checks that the runtime image inputs are pinned (B05).

Same parsing as the hull-amber reference. The pinned OpenCode version must
equal the policy's ``tested.cli``. OpenSpec comes from the operator toolchain
library, never from the image.
"""
import ast
import fnmatch
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
OPENSPEC = ('@fission-ai/openspec', 'OPENSPEC_VERSION')
TOOLSET = ('bash', 'bubblewrap', 'bzip2', 'ca-certificates', 'coreutils', 'curl', 'diffutils',
           'file', 'findutils', 'gawk', 'git', 'grep', 'jq', 'less', 'nano', 'patch', 'podman',
           'procps', 'python3', 'ripgrep', 'sed', 'tar', 'unzip', 'util-linux', 'xz-utils', 'zip')
VERSION = re.compile(r'\d+\.\d+\.\d+')
ARTIFACT = re.compile(r'https://github\.com/anomalyco/opencode/releases/download/'
                      r'v(\d+\.\d+\.\d+)/opencode-linux-(x64|arm64)\.tar\.gz')
ARCH_TARGETS = {'AMD64': 'x64', 'ARM64': 'arm64'}


def pins(recipe):
    """Return (base reference, {ARG name: default}, installed package specifiers)."""
    lines = recipe.replace('\\\n', ' ').splitlines()
    bases = [line.split()[1] for line in lines if line.startswith('FROM ')]
    if len(bases) != 1:
        raise ValueError('expected exactly one FROM line')
    args = dict(re.findall(r'^ARG ([A-Z0-9_]+)=(\S+)$', recipe, re.MULTILINE))
    installs = []
    for line in lines:
        if 'npm install' in line or 'npm i ' in line:
            for command in line.split('&&'):
                if 'npm install' not in command and 'npm i ' not in command:
                    continue
                for token in command.split():
                    token = token.strip('"\'')
                    if token.startswith('@') or (not token.startswith('-') and '/' not in token
                                                 and token not in ('npm', 'install', 'i')):
                        for name, value in args.items():
                            token = token.replace('${' + name + '}', value).replace('$' + name, value)
                        installs.append(token)
    return bases[0], args, installs


def violations(recipe, tested_cli):
    found = []
    base, args, installs = pins(recipe)
    if not re.fullmatch(r'[a-z0-9./:-]+@sha256:[a-f0-9]{64}', base):
        found.append('base image is not pinned by digest: ' + base)
    if 'anomalyco/opencode' in base:
        found.append('third-party OpenCode image is referenced: ' + base)
    seen = {}
    for spec in installs:
        name, _, version = spec.rpartition('@')
        if not name:
            found.append('unpinned package: ' + spec)
            continue
        if not VERSION.fullmatch(version):
            found.append('package is not pinned to an exact version: ' + spec)
        seen[name] = version
    for name in OPENSPEC:
        if name in recipe:
            found.append('OpenSpec in the wrapper image: ' + name)
    if 'NODE_EXTRA_CA_CERTS' in recipe:
        found.append('NODE_EXTRA_CA_CERTS export belongs to the removed npm step')
    instructions = '\n'.join(line for line in recipe.splitlines() if not line.lstrip().startswith('#'))
    if re.search(r'opencode\.ai/(?:v2/)?install|/releases/latest/', instructions):
        found.append('opencode must not come from an unpinned install script or latest release URL')
    cli = args.get('OPENCODE_VERSION', '')
    if not VERSION.fullmatch(cli):
        found.append('OPENCODE_VERSION is not an exact version: ' + (cli or '(missing)'))
    for arch, expected_target in ARCH_TARGETS.items():
        url = args.get('OPENCODE_URL_' + arch, '')
        match = ARTIFACT.fullmatch(url)
        if not match:
            found.append(f'OPENCODE_URL_{arch} is not a recorded release archive: {url or "(missing)"}')
        else:
            if match[1] != cli:
                found.append(f'OPENCODE_URL_{arch} version {match[1]} differs from OPENCODE_VERSION {cli}')
            if match[2] != expected_target:
                found.append(f'OPENCODE_URL_{arch} targets {match[2]}, expected {expected_target}')
        if not re.fullmatch(r'[a-f0-9]{64}', args.get('OPENCODE_SHA256_' + arch, '')):
            found.append(f'OPENCODE_SHA256_{arch} is not a SHA-256 value')
        if f'$OPENCODE_URL_{arch}' not in instructions or f'$OPENCODE_SHA256_{arch}' not in instructions:
            found.append(f'the {arch} archive is not used by the install step')
    if 'sha256sum --check --strict' not in instructions:
        found.append('the opencode archive is not verified with sha256sum --check --strict')
    apt = re.search(r'apt-get\b[^&]*?\binstall\b[^&]*', recipe.replace('\\\n', ' '))
    listed = set(apt[0].split()) if apt else set()
    for tool in TOOLSET:
        if tool not in listed:
            found.append('toolset package is missing: ' + tool)
    tested = re.match(r'(\d+\.\d+\.\d+)\b', tested_cli)
    if not tested or tested[1] != cli:
        found.append(f'pinned CLI {cli or "(none)"} differs from policy tested.cli {tested_cli!r}')
    return found


SOURCES = '/etc/apt/sources.list.d/debian.sources'
BOOTSTRAP_CA = '/tmp/apt-bootstrap-ca.pem'
INSECURE_APT = re.compile(r'Verify-(?:Peer|Host)\s*[= ]\s*"?(?:false|no|0)\b'
                          r'|AllowInsecureRepositories|--allow-insecure|--allow-unauthenticated'
                          r'|trusted=yes|\[trusted', re.IGNORECASE)


def transport_violations(recipe):
    """Return package-source transport violations (Debian over verified HTTPS only)."""
    text = recipe.replace('\\\n', ' ')
    found = []
    if re.search(r'http://deb\.debian\.org', text):
        found.append('plain-HTTP Debian source: http://deb.debian.org')
    for match in INSECURE_APT.finditer(text):
        found.append('apt TLS or signature verification disabled: ' + match[0])
    rewrite = re.search(r"sed -i '?s\|\^URIs: http://\|URIs: https://\|'? " + re.escape(SOURCES), text)
    update = re.search(r'apt-get\b[^&]*\bupdate\b', text)
    if not rewrite:
        found.append('Debian sources are not rewritten to HTTPS')
    elif update and update.start() < rewrite.start():
        found.append('Debian sources are rewritten to HTTPS only after apt-get update')
    # Bootstrap trust comes only from the pinned base's Node roots and is removed in the same step.
    bootstrap = re.search(r'rootCertificates[^&]*>\s*' + re.escape(BOOTSTRAP_CA), text)
    if not bootstrap or (rewrite and bootstrap.start() > rewrite.start()):
        found.append('bootstrap CA bundle is not exported from the base Node roots before the rewrite')
    for command in re.findall(r'apt-get\b[^&]*', text):
        if re.search(r'\b(update|install)\b', command) and 'Acquire::https::CAInfo=' + BOOTSTRAP_CA not in command:
            found.append('apt-get fetch without the bootstrap CA: ' + command.split(' -y')[0].strip())
    # The optional host CA arrives only as a build secret, never as a copied file.
    if not re.search(r'RUN --mount=type=secret,id=build-ca,required=false\b', text):
        found.append('optional build-ca secret mount is missing')
    for match in re.finditer(r'(?im)^(?:COPY|ADD)\b[^\n]*(?:\.pem|\.crt|ca-?bundle|certs?\b)', text):
        found.append('CA material copied into the image: ' + match[0])
    if 'build-ca' in text and not re.search(r'cat /run/secrets/build-ca >> ' + re.escape(BOOTSTRAP_CA), text):
        found.append('build-ca secret is not appended to the bootstrap CA bundle')
    steps = [line for line in text.splitlines() if BOOTSTRAP_CA in line]
    if not steps or len(steps) != 1 or 'rm -f ' + BOOTSTRAP_CA not in steps[0]:
        found.append('bootstrap CA bundle is not removed in the step that creates it')
    return found


def workdir_violations(recipe):
    """WORKDIR must name a directory created by an earlier build step, never by the engine at start."""
    text = recipe.replace('\\\n', ' ')
    found = []
    for match in re.finditer(r'(?m)^WORKDIR\s+(\S+)\s*$', text):
        path = match[1]
        before = text[:match.start()]
        created = any(re.search(r'\bmkdir\s+(?:-\S+\s+)*(?:\S+\s+)*' + re.escape(path) + r'(?=\s|$)', step)
                      for step in re.findall(r'(?m)^RUN\b.*$', before))
        if not created:
            found.append('WORKDIR is not created by a build step: ' + path)
    return found


ARTIFACT_CA = '/tmp/opencode-install/ca.pem'


def artifact_violations(recipe):
    """The OpenCode download verifies TLS against image roots plus the optional build-ca secret."""
    text = recipe.replace('\\\n', ' ')
    found = []
    step = next((line for line in text.splitlines() if line.startswith('RUN') and '$opencode_url' in line), '')
    if not re.search(r'^RUN --mount=type=secret,id=build-ca,required=false\b', step):
        found.append('artifact step lacks the optional build-ca secret mount')
    if 'cat /etc/ssl/certs/ca-certificates.crt > ' + ARTIFACT_CA not in step:
        found.append('artifact CA bundle does not start from the image roots')
    if 'cat /run/secrets/build-ca >> ' + ARTIFACT_CA not in step:
        found.append('build-ca secret is not appended to the artifact CA bundle')
    if not re.search(r'\bcurl\b[^&]*--cacert ' + re.escape(ARTIFACT_CA), step):
        found.append('opencode download does not verify against the artifact CA bundle')
    if re.search(r'\bcurl\b[^&]*(?:--insecure|\s-k\b)', step):
        found.append('opencode download disables TLS verification')
    if 'sha256sum --check --strict' not in step:
        found.append('opencode archive is not verified with its recorded SHA-256')
    if 'rm -rf /tmp/opencode-install' not in step:
        found.append('artifact CA bundle is not removed in the step that creates it')
    return found


class ImagePinTests(unittest.TestCase):
    def setUp(self):
        self.recipe = (ROOT / 'Containerfile').read_text()
        self.tested_cli = json.loads((ROOT / 'agent/policies/default.json').read_text())['tested']['cli']

    def test_shipped_recipe_is_pinned_and_matches_policy(self):
        self.assertEqual(violations(self.recipe, self.tested_cli), [])
        _, args, _ = pins(self.recipe)
        self.assertRegex(args['OPENCODE_VERSION'], VERSION)
        self.assertNotIn('OPENSPEC_VERSION', args)
        self.assertNotIn('@fission-ai/openspec', self.recipe)
        self.assertNotIn('NODE_EXTRA_CA_CERTS', self.recipe)
        self.assertEqual(args['OPENCODE_VERSION'], self.tested_cli.split()[0])

    def test_mutated_recipes_are_rejected(self):
        _, args, _ = pins(self.recipe)
        cli_version = args['OPENCODE_VERSION']
        series, _, patch = cli_version.rpartition('.')
        diverging_version = f'{series}.{int(patch) + 1}'
        version_arg = f'ARG OPENCODE_VERSION={cli_version}'
        changed_version = self.recipe.replace(version_arg, f'ARG OPENCODE_VERSION={diverging_version}')
        digest = re.search(r'@sha256:[a-f0-9]{64}', self.recipe)
        anchor = '    && rm -f /tmp/apt-bootstrap-ca.pem \\\n'

        def install(specifier):
            return self.recipe.replace(anchor, '    && npm install --global --omit=dev --ignore-scripts '
                                       + specifier + ' \\\n' + anchor, 1)

        cases = {
            'tag-only base': self.recipe.replace(digest[0], '') if digest else self.recipe,
            'pinned openspec': install('"@fission-ai/openspec@2.3.0"'),
            'unpinned openspec': install('"@fission-ai/openspec"'),
            'openspec version argument': self.recipe.replace(
                '\n# Official anomalyco/opencode', '\nARG OPENSPEC_VERSION=2.3.0\n# Official anomalyco/opencode', 1),
            'openspec ca export': self.recipe.replace(
                anchor, '    && export NODE_EXTRA_CA_CERTS=/run/secrets/build-ca \\\n' + anchor, 1),
            'third-party image': self.recipe.replace('docker.io/library/node:24-bookworm-slim',
                                                     'ghcr.io/anomalyco/opencode'),
            'install script': self.recipe.replace('# Install the recorded official OpenCode',
                                                  'RUN curl -fsSL https://opencode.ai/v2/install | bash\n# Install the recorded official OpenCode'),
            'latest release url': self.recipe.replace(
                args['OPENCODE_URL_AMD64'],
                'https://github.com/anomalyco/opencode/releases/latest/download/opencode-linux-x64.tar.gz'),
            'missing checksum': self.recipe.replace('ARG OPENCODE_SHA256_ARM64=' + args['OPENCODE_SHA256_ARM64'],
                                                    'ARG OPENCODE_SHA256_ARM64='),
            'malformed checksum': self.recipe.replace(args['OPENCODE_SHA256_AMD64'], args['OPENCODE_SHA256_AMD64'][:32]),
            'missing architecture': self.recipe.replace('ARG OPENCODE_URL_ARM64=' + args['OPENCODE_URL_ARM64'] + '\n', ''),
            'wrong architecture url': self.recipe.replace(args['OPENCODE_URL_ARM64'], args['OPENCODE_URL_AMD64']),
            'url version mismatch': changed_version,
            'no checksum verification': self.recipe.replace('sha256sum --check --strict -', 'cat >/dev/null'),
            'missing toolset package': self.recipe.replace('        nano \\\n', ''),
            'diverging cli': changed_version.replace(f'/download/v{cli_version}/', f'/download/v{diverging_version}/'),
        }
        for name, recipe in cases.items():
            with self.subTest(name=name):
                self.assertNotEqual(recipe, self.recipe)
                self.assertTrue(violations(recipe, self.tested_cli))
        message = violations(cases['pinned openspec'], self.tested_cli)
        self.assertTrue(any('OpenSpec' in item for item in message), message)
        message = violations(cases['diverging cli'], self.tested_cli)
        self.assertEqual(len(message), 1)
        self.assertIn(diverging_version, message[0])
        self.assertIn(cli_version, message[0])

    def test_artifact_download_honors_the_optional_host_ca(self):
        self.assertEqual(artifact_violations(self.recipe), [])
        cases = {
            'secret mount dropped': self.recipe.replace(
                'RUN --mount=type=secret,id=build-ca,required=false \\\n    case', 'RUN case'),
            'no cacert': self.recipe.replace('--cacert ' + ARTIFACT_CA + ' ', ''),
            'insecure': self.recipe.replace('curl --fail', 'curl --insecure --fail'),
            'secret not appended': self.recipe.replace('cat /run/secrets/build-ca >> ' + ARTIFACT_CA, 'true'),
            'bundle kept': self.recipe.replace('    && rm -rf /tmp/opencode-install \\\n', ''),
        }
        for name, recipe in cases.items():
            with self.subTest(name=name):
                self.assertNotEqual(recipe, self.recipe)
                self.assertTrue(artifact_violations(recipe))

    def test_workdir_exists_in_the_image(self):
        self.assertEqual(workdir_violations(self.recipe), [])
        self.assertIn('WORKDIR /workspace', self.recipe)
        mutated = self.recipe.replace('    && mkdir -m 1777 /hull-home \\\n    && mkdir -p /workspace\n',
                                      '    && mkdir -m 1777 /hull-home\n')
        self.assertNotEqual(mutated, self.recipe)
        self.assertEqual(workdir_violations(mutated), ['WORKDIR is not created by a build step: /workspace'])

    def test_package_sources_use_verified_https(self):
        self.assertEqual(transport_violations(self.recipe), [])

    def test_insecure_transport_recipes_are_rejected(self):
        rewrite = "sed -i 's|^URIs: http://|URIs: https://|' " + SOURCES
        option = '-o Acquire::https::CAInfo=' + BOOTSTRAP_CA
        cases = {
            'plain http restored': self.recipe.replace(rewrite, 'true'),
            'peer verification disabled': self.recipe.replace(option, option + ' -o Acquire::https::Verify-Peer=false', 1),
            'host verification disabled': self.recipe.replace(option, option + ' -o Acquire::https::Verify-Host=false', 1),
            'insecure repositories': self.recipe.replace(option, option + ' -o Acquire::AllowInsecureRepositories=true', 1),
            'rewrite after update': self.recipe.replace('    && ' + rewrite + ' \\\n', '').replace(
                '    && npm install', '    && ' + rewrite + ' \\\n    && npm install', 1),
            'literal http source': self.recipe.replace(rewrite, rewrite + ' && echo http://deb.debian.org/debian'),
            'fetch without bootstrap ca': self.recipe.replace(option + ' update', 'update', 1),
            'bootstrap ca kept': self.recipe.replace('    && rm -f ' + BOOTSTRAP_CA + ' \\\n', ''),
            'secret mount required': self.recipe.replace('id=build-ca,required=false', 'id=build-ca,required=true'),
            'secret not appended': self.recipe.replace('cat /run/secrets/build-ca >> ', 'true ', 1),
            'bundle copied': self.recipe.replace('WORKDIR /workspace', 'COPY bundle.pem /etc/ssl/certs/host.pem\nWORKDIR /workspace'),
        }
        for name, recipe in cases.items():
            with self.subTest(name=name):
                self.assertNotEqual(recipe, self.recipe)
                self.assertTrue(transport_violations(recipe))



TOOLCHAIN_CA = '/tmp/apk-bootstrap-ca.pem'


def toolchain_violations(recipe):
    """The guard toolchain keeps exact pins and takes the host CA only as an optional build secret."""
    text = recipe.replace('\\\n', ' ')
    found = []
    if not re.search(r'(?m)^FROM docker\.io/library/alpine@sha256:[a-f0-9]{64}$', recipe):
        found.append('toolchain base is not pinned by digest')
    for package in re.findall(r'apk add --no-cache ([^&\n]+)', text):
        for spec in package.split():
            if not re.fullmatch(r'[a-z0-9-]+=[0-9][A-Za-z0-9._-]*', spec):
                found.append('toolchain package is not pinned: ' + spec)
    if not re.search(r'RUN --mount=type=secret,id=build-ca,required=false\b', text):
        found.append('optional build-ca secret mount is missing')
    if not re.search(r'SSL_CERT_FILE=' + re.escape(TOOLCHAIN_CA) + r' apk add\b', text):
        found.append('apk does not verify against the bootstrap bundle')
    if 'rm -f ' + TOOLCHAIN_CA not in text or len([l for l in text.splitlines() if TOOLCHAIN_CA in l]) != 1:
        found.append('toolchain bootstrap bundle is not removed in the step that creates it')
    if INSECURE_APT.search(text) or re.search(r'--allow-untrusted|--no-check-certificate|http://', text):
        found.append('toolchain fetch verification weakened')
    if re.search(r'(?im)^(?:COPY|ADD)\b', recipe):
        found.append('toolchain recipe copies host files')
    return found


class ToolchainRecipeTests(unittest.TestCase):
    def test_toolchain_recipe_is_pinned_and_takes_ca_only_as_secret(self):
        recipe = (ROOT / 'network/guard-build.Containerfile').read_text()
        self.assertEqual(toolchain_violations(recipe), [])
        cases = {
            'unpinned package': re.sub(
                r'(?m)^((?![ \t]*#)[^\n]*?\bapk add\b[^&\n]*?[ \t])gcc=\S+',
                r'\1gcc', recipe, count=1),
            'required secret': recipe.replace('required=false', 'required=true'),
            'bundle kept': recipe.replace('    && rm -f ' + TOOLCHAIN_CA, '    && true'),
            'no bootstrap trust': recipe.replace('SSL_CERT_FILE=' + TOOLCHAIN_CA + ' ', ''),
            'untrusted packages': recipe.replace('apk add --no-cache', 'apk add --allow-untrusted --no-cache'),
            'copied bundle': recipe.replace('ENV LC_ALL', 'COPY bundle.pem /etc/ssl/certs/host.pem\nENV LC_ALL'),
        }
        for name, mutated in cases.items():
            with self.subTest(name=name):
                self.assertNotEqual(mutated, recipe)
                self.assertTrue(toolchain_violations(mutated))
        ignore = (ROOT / 'network/.containerignore').read_text().splitlines()
        self.assertIn('!podman-build-secret*', ignore)


def copied_sources(recipe):
    """Return local source paths copied by COPY instructions (excluding --from stages)."""
    sources = []
    for raw in recipe.replace('\\\n', ' ').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        tokens = line.split()
        if tokens[0].upper() != 'COPY':
            continue
        flags = [tok for tok in tokens[1:] if tok.startswith('--')]
        if any(flag.startswith('--from=') for flag in flags):
            continue
        operands = [tok for tok in tokens[1:] if not tok.startswith('--')]
        if len(operands) >= 2:
            sources.extend(op.removeprefix('./').removeprefix('/') for op in operands[:-1])
    return sources


def _ignore_rule_matches(pattern, path):
    if pattern == '**':
        return True
    if pattern.endswith('/**'):
        prefix = pattern[:-3]
        return path.startswith(prefix + '/')
    return fnmatch.fnmatchcase(path, pattern)


def _ignore_path_admitted(rules, path):
    admitted = True
    for negated, pattern in rules:
        if _ignore_rule_matches(pattern, path):
            admitted = negated
    return admitted


def containerignore_admits(ignore_text, relative_path):
    """Evaluate a .containerignore allowlist for relative_path and its parent directories."""
    rules = []
    for raw in ignore_text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        negated = line.startswith('!')
        pattern = (line[1:] if negated else line).removeprefix('./').removeprefix('/')
        rules.append((negated, pattern))
    parts = relative_path.strip('/').split('/')
    for depth in range(1, len(parts) + 1):
        candidate = '/'.join(parts[:depth])
        if not _ignore_path_admitted(rules, candidate):
            return False
    return True


def build_context_violations(context_dir, recipe_text=None, ignore_text=None):
    """Verify Containerfile COPY inputs exist and are admitted by the sibling .containerignore."""
    recipe_text = (context_dir / 'Containerfile').read_text() if recipe_text is None else recipe_text
    ignore_text = (context_dir / '.containerignore').read_text() if ignore_text is None else ignore_text
    found = []
    for meta in ('Containerfile', '.containerignore'):
        if not containerignore_admits(ignore_text, meta):
            found.append(f'build context excludes {meta}')
    for source in copied_sources(recipe_text):
        if not (context_dir / source).is_file():
            found.append(f'missing COPY source: {source}')
        elif not containerignore_admits(ignore_text, source):
            found.append(f'COPY source excluded by .containerignore: {source}')
    return found


def copied_python_import_violations(context_dir, recipe_text, module_dir):
    """Verify every local Python module imported by copied .py files is also copied into the image."""
    py_sources = [source for source in copied_sources(recipe_text) if source.endswith('.py')]
    copied_modules = {Path(source).stem for source in py_sources}
    local_modules = {path.stem for path in module_dir.glob('*.py')}
    found = []
    for source in py_sources:
        path = context_dir / source
        if not path.is_file():
            continue
        tree = ast.parse(path.read_text(), filename=str(path))
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split('.')[0])
        for missing in sorted((imports & local_modules) - copied_modules):
            found.append(f'{source} imports uncopied local module {missing}')
    return found


class BuildContextTests(unittest.TestCase):
    def test_shipped_containerfiles_match_containerignore_and_local_imports(self):
        for relative in ('.', 'network', 'launcher/engine'):
            context_dir = ROOT if relative == '.' else ROOT / relative
            with self.subTest(context=relative):
                self.assertEqual(build_context_violations(context_dir), [])
        self.assertEqual(
            copied_python_import_violations(ROOT / 'network', (ROOT / 'network/Containerfile').read_text(), ROOT / 'network'),
            [],
        )
        self.assertEqual(
            copied_python_import_violations(ROOT, (ROOT / 'Containerfile').read_text(), ROOT / 'network'),
            [],
        )

    def test_missing_containerignore_entry_or_copied_import_is_detected(self):
        net_ignore = (ROOT / 'network/.containerignore').read_text()
        self.assertTrue(build_context_violations(ROOT / 'network', ignore_text=net_ignore.replace('!mirror.py\n', '')))

        root_ignore = (ROOT / '.containerignore').read_text()
        self.assertTrue(build_context_violations(ROOT, ignore_text=root_ignore.replace('!/network/revisions.py\n', '')))
        self.assertTrue(build_context_violations(ROOT, ignore_text=root_ignore.replace('!/network\n', '')))

        engine_ignore = (ROOT / 'launcher/engine/.containerignore').read_text()
        self.assertTrue(build_context_violations(ROOT / 'launcher/engine', ignore_text=engine_ignore.replace('!entrypoint.sh\n', '')))

        root_recipe = (ROOT / 'Containerfile').read_text()
        self.assertTrue(copied_python_import_violations(ROOT, root_recipe.replace(' network/revisions.py', ''), ROOT / 'network'))

        net_recipe = (ROOT / 'network/Containerfile').read_text()
        self.assertTrue(copied_python_import_violations(ROOT / 'network', net_recipe.replace(' mirror_metadata.py', ''), ROOT / 'network'))


if __name__ == '__main__':
    unittest.main()
