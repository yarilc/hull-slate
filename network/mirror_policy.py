"""Validate the profile data shared by the installed launcher and trusted mirror."""

import hashlib
import ipaddress
import json
import re
from urllib.parse import urlsplit, urlunsplit

from policy import PolicyError, fields, hostname, unique_object

NAME = re.compile(r'[a-z0-9][a-z0-9._-]{0,63}')
REVISION = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,63}')
SEGMENT = re.compile(r'[A-Za-z0-9._+~-]+')
ECOSYSTEMS = frozenset(('rpm', 'maven', 'pypi', 'npm', 'cargo', 'go'))
MAX_PROFILE = 65536
MAX_SELECTION = 8192
MAX_NAMES = 64


def is_name(value):
    return isinstance(value, str) and NAME.fullmatch(value) is not None


def decode(data, limit=MAX_PROFILE):
    if len(data) > limit:
        raise PolicyError('mirror input exceeds its size limit')
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=unique_object)
    except (UnicodeError, ValueError, RecursionError):
        raise PolicyError('invalid mirror JSON or duplicate keys') from None


def names(value):
    if not isinstance(value, list) or len(value) > MAX_NAMES or not all(map(is_name, value)):
        raise PolicyError('mirror profile names must be a bounded array of valid names')
    return list(dict.fromkeys(value))


def base_url(value):
    if not isinstance(value, str) or not value.isascii() or len(value) > 2048 or any(
            ord(char) <= 32 or ord(char) >= 127 or char in '\\?#' for char in value):
        raise PolicyError('invalid mirror base URL')
    try:
        url = urlsplit(value)
        port = url.port or 443
    except ValueError:
        raise PolicyError('invalid mirror base URL authority') from None
    if url.scheme != 'https' or not url.hostname or url.username is not None or url.port == 0:
        raise PolicyError('mirror upstream requires HTTPS and a credential-free authority')
    host = hostname(url.hostname)
    # A canonical directory prefix lets route checks compare path components.
    segments = url.path.removeprefix('/').removesuffix('/').split('/') if url.path not in ('', '/') else []
    if any(segment in ('.', '..') or not SEGMENT.fullmatch(segment) for segment in segments):
        raise PolicyError('invalid mirror base URL path')
    return urlunsplit(('https', host if port == 443 else f'{host}:{port}',
                       '/' + ''.join(segment + '/' for segment in segments), '', ''))


def lan_addresses(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 8:
        raise PolicyError('mirror LAN upstream requires a bounded address list')
    try:
        addresses = [ipaddress.ip_address(value) for value in values
                     if isinstance(value, str) and '%' not in value]
    except ValueError:
        raise PolicyError('invalid mirror LAN address') from None
    if len(set(addresses)) != len(values) or any(
        address.is_loopback or address.is_link_local or address.is_multicast
        or address.is_unspecified or address.is_reserved
        or getattr(address, 'ipv4_mapped', None) is not None
        for address in addresses
    ):
        raise PolicyError('unsafe or duplicate mirror LAN addresses')
    return [str(address) for address in addresses]


def module_prefixes(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_NAMES:
        raise PolicyError('Go mirror upstream requires a bounded list of module prefixes')
    for prefix in value:
        if not isinstance(prefix, str) or len(prefix) > 512:
            raise PolicyError('invalid Go module prefix')
        host, *parts = prefix.split('/')
        if hostname(host) != host or any(part in ('.', '..') or not SEGMENT.fullmatch(part) for part in parts):
            raise PolicyError('invalid Go module prefix')
    return list(dict.fromkeys(value))


def prefix_config(value):
    result = {'base_url': base_url(value['base_url'])}
    if 'addresses' in value:
        result['addresses'] = lan_addresses(value['addresses'])
    return result


def upstream(value):
    fields(value, ('id', 'ecosystem', 'base_url'), ('addresses', 'module_prefixes', 'artifact_bases', 'layout', 'probe_path', 'sumdb'))
    ecosystem = value['ecosystem']
    if not is_name(value['id']) or not isinstance(ecosystem, str) or ecosystem not in ECOSYSTEMS:
        raise PolicyError('invalid mirror upstream ID or unsupported ecosystem')
    result = {'id': value['id'], 'ecosystem': ecosystem, **prefix_config(value)}
    if 'probe_path' in value:
        probe = value['probe_path']
        if not isinstance(probe, str) or not probe or len(probe) > 4096 or probe.startswith('/'):
            raise PolicyError('invalid mirror index probe path')
        result['probe_path'] = probe
    if 'artifact_bases' in value:
        records = value['artifact_bases']
        if not isinstance(records, list) or not 1 <= len(records) <= 8:
            raise PolicyError('artifact bases must be a bounded list of approved prefixes')
        for entry in records:
            fields(entry, ('base_url',), ('addresses',))
        artifacts = [prefix_config(entry) for entry in records]
        urls = [item['base_url'] for item in artifacts]
        if len(set(urls)) != len(urls) or result['base_url'] in urls:
            raise PolicyError('duplicate artifact prefix')
        if ecosystem == 'rpm':
            paths = [urlsplit(url).path for url in (result['base_url'], *urls)]
            if any(left.startswith(right) or right.startswith(left)
                   for index, left in enumerate(paths) for right in paths[index + 1:]):
                raise PolicyError('ambiguous split RPM prefix paths')
        result['artifact_bases'] = artifacts
    if 'layout' in value:
        if (ecosystem != 'rpm' or value['layout'] != 'al2023-cdn'
                or not re.fullmatch(r'https://cdn\.amazonlinux\.com/al2023/core/guids/[0-9a-f]{64}/(?:x86_64|aarch64)/',
                                    result['base_url'])
                or result.get('artifact_bases') != [{'base_url': 'https://cdn.amazonlinux.com/al2023/blobstore/'}]
                or 'addresses' in result):
            raise PolicyError('invalid split Amazon Linux 2023 repository layout')
        result['layout'] = 'al2023-cdn'
    if 'module_prefixes' in value or ecosystem == 'go':
        if ecosystem != 'go':
            raise PolicyError('module prefixes require a Go upstream')
        result['module_prefixes'] = module_prefixes(value.get('module_prefixes'))
    if 'sumdb' in value:
        if ecosystem != 'go':
            raise PolicyError('sumdb requires a Go upstream')
        fields(value['sumdb'], ('base_url',), ('addresses',))
        result['sumdb'] = prefix_config(value['sumdb'])
    return result


def profile(value):
    fields(value, ('schema', 'name', 'revision', 'default', 'upstreams'))
    if type(value['schema']) is not int or value['schema'] != 1:
        raise PolicyError('unsupported mirror profile schema')
    revision = value['revision']
    if not is_name(value['name']) or not isinstance(revision, str) or not REVISION.fullmatch(revision):
        raise PolicyError('invalid mirror profile name or revision')
    if type(value['default']) is not bool or not isinstance(value['upstreams'], list) or not (
            1 <= len(value['upstreams']) <= MAX_NAMES):
        raise PolicyError('invalid default flag or upstream list')
    upstreams = [upstream(item) for item in value['upstreams']]
    if len({item['id'] for item in upstreams}) != len(upstreams):
        raise PolicyError('duplicate mirror upstream ID')
    return {**value, 'upstreams': upstreams}


def snapshot(value):
    fields(value, ('schema', 'profiles'))
    values = value['profiles']
    if type(value['schema']) is not int or value['schema'] != 1 or not isinstance(values, dict) or len(values) > MAX_NAMES:
        raise PolicyError('invalid mirror snapshot')
    result = {name: profile(data) for name, data in values.items()}
    if any(name != data['name'] for name, data in result.items()):
        raise PolicyError('mirror snapshot profile name mismatch')
    return {'schema': 1, 'profiles': result}


# Project egress ACLs (project-egress-acl): read-only web routes, each an exact
# HTTPS host and port with a path prefix that ends at a segment boundary.
MAX_ACLS = 64
MAX_TUNNELS = 64
MAX_RULE = 1024
MAX_ACL_SNAPSHOT = 262144
DEFAULT_PORT = 443
# Unreserved and sub-delimiter characters without '*', plus upper-case percent
# escapes; acl_segment() refuses escapes of characters that need none.
ACL_SEGMENT = re.compile(r"(?:[A-Za-z0-9._~!$&'()+,;=:@-]|%[0-9A-F]{2})+")
ACL_ID = re.compile(r'[a-f0-9]{8}')
GITHUB_OWNER = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})')
GITHUB_REPO = re.compile(r'[A-Za-z0-9._-]{1,100}')
GITHUB_HOSTS = ('raw.githubusercontent.com', 'github.com', 'codeload.github.com')
UNRESERVED = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~')


def acl_segment(segment):
    """Whether one path segment is normalized and free of dot segments and unsafe escapes."""
    if segment in ('.', '..') or not ACL_SEGMENT.fullmatch(segment):
        return False
    for escape in re.findall('%([0-9A-F]{2})', segment):
        value = int(escape, 16)
        if value < 0x20 or value >= 0x7f or chr(value) in UNRESERVED or chr(value) in '/\\%?#':
            return False
    return True


def acl_path(path, *, directory=False):
    """Validate an absolute request or prefix path; only the last segment may be empty."""
    if not isinstance(path, str) or not path.startswith('/') or len(path) > 4096:
        return False
    segments = path[1:].split('/')
    if segments[-1] == '':
        segments.pop()
    elif directory:
        return False
    return all(acl_segment(segment) for segment in segments)


def acl_authority(value):
    """Exact DNS host and port of an ACL rule: no wildcard, IP literal or userinfo."""
    if '@' in value:
        raise PolicyError('ACL rules must not contain credentials (userinfo)')
    if '*' in value:
        raise PolicyError('ACL rules must name an exact host; wildcards are not allowed')
    if value.startswith('['):
        raise PolicyError('ACL rules must name a DNS host, not an IP literal')
    host, separator, port = value.partition(':')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise PolicyError('ACL rules must name a DNS host, not an IP literal')
    if re.fullmatch(r'[0-9.]+', host):
        raise PolicyError('ACL rules must name a DNS host, not an IP literal')
    try:
        host = hostname(host)
    except PolicyError:
        raise PolicyError('ACL rules must name a valid DNS host with at least one dot') from None
    if separator:
        if not re.fullmatch(r'[1-9][0-9]{0,4}', port) or int(port) > 65535:
            raise PolicyError('ACL rule port must be a number from 1 to 65535')
        return host, int(port)
    return host, DEFAULT_PORT


def acl_origin(host, port):
    return host if port == DEFAULT_PORT else f'{host}:{port}'


def acl_routes(rule):
    """Validate one ACL rule and return its canonical text and read routes."""
    if not isinstance(rule, str) or not rule.isascii() or not 0 < len(rule) <= MAX_RULE or any(
            ord(char) <= 32 or ord(char) >= 127 for char in rule):
        raise PolicyError('ACL rules must be printable ASCII without spaces, at most 1024 characters')
    if '*' in rule:
        raise PolicyError('ACL rules must name an exact host; wildcards are not allowed')
    if '\\' in rule:
        raise PolicyError('ACL rules must not contain backslashes')
    preset = re.fullmatch(r'github\.com/([^/]+)/([^/]+)', rule)
    if preset:
        owner, repository = preset.groups()
        if (not GITHUB_OWNER.fullmatch(owner) or not GITHUB_REPO.fullmatch(repository)
                or repository in ('.', '..')):
            raise PolicyError('the GitHub preset needs github.com/<owner>/<repo> with valid names')
        base = f'/{owner}/{repository}/'
        return rule, [{'host': 'raw.githubusercontent.com', 'port': DEFAULT_PORT, 'prefix': base},
                      {'host': 'github.com', 'port': DEFAULT_PORT, 'prefix': base + 'archive/'},
                      {'host': 'codeload.github.com', 'port': DEFAULT_PORT, 'prefix': base}]
    scheme, separator, rest = rule.partition('://')
    if not separator:
        raise PolicyError('ACL rules must be https://<host>[:<port>]/<prefix> or github.com/<owner>/<repo>')
    if scheme.lower() != 'https':
        raise PolicyError('ACL rules must use https; plain HTTP and other schemes are not allowed')
    if '@' in re.split(r'[/?#]', rest, maxsplit=1)[0]:
        raise PolicyError('ACL rules must not contain credentials (userinfo)')
    if '?' in rest:
        raise PolicyError('ACL rules must not contain a query string')
    if '#' in rest:
        raise PolicyError('ACL rules must not contain a fragment')
    authority, slash, path = rest.partition('/')
    host, port = acl_authority(authority)
    path = '/' + path if slash else '/'
    if not path.endswith('/'):
        path += '/'
    if '//' in path:
        raise PolicyError('ACL rule paths must not contain empty segments')
    segments = path[1:-1].split('/') if path != '/' else []
    if any(segment in ('.', '..') for segment in segments):
        raise PolicyError('ACL rule paths must not contain dot segments')
    if not acl_path(path, directory=True):
        raise PolicyError('ACL rule paths must use normalized, safe percent-encoding')
    return f'https://{acl_origin(host, port)}{path}', [{'host': host, 'port': port, 'prefix': path}]


def acl_id(rule):
    return hashlib.sha256(rule.encode('ascii')).hexdigest()[:8]


def acl_entry(rule):
    rule, routes = acl_routes(rule)
    return {'id': acl_id(rule), 'rule': rule, 'routes': routes}


def acl_list(values):
    """Validate stored or snapshot ACL entries against their own rules."""
    if not isinstance(values, list) or len(values) > MAX_ACLS:
        raise PolicyError(f'a project holds at most {MAX_ACLS} read ACLs')
    result = []
    for value in values:
        fields(value, ('id', 'rule', 'routes'))
        entry = acl_entry(value['rule'])
        if value != entry:
            raise PolicyError('ACL entry does not match its rule')
        result.append(entry)
    if len({entry['id'] for entry in result}) != len(result):
        raise PolicyError('duplicate ACL entry')
    return result


# Tunnel grants (project-egress-acl, design D2 of add-acl-tunnel-grants): one
# exact DNS host whose CONNECT tunnels on port 443 the trusted proxy admits.
TUNNEL_PORT = 443
MAX_TUNNEL_HOST = 254


def tunnel_host(value):
    """Validate a tunnel grant host; refusals name the rule the value violates."""
    if not isinstance(value, str) or not value.isascii() or not 0 < len(value) <= MAX_TUNNEL_HOST or any(
            ord(char) <= 32 or ord(char) >= 127 for char in value):
        raise PolicyError('tunnel grants must name a printable ASCII host without spaces, '
                          f'at most {MAX_TUNNEL_HOST} characters')
    if '://' in value:
        raise PolicyError('tunnel grants name a host, not a URL; remove the scheme')
    if '@' in value:
        raise PolicyError('tunnel grants must not contain credentials (userinfo)')
    if '*' in value:
        raise PolicyError('tunnel grants must name an exact host; wildcards are not allowed')
    if any(char in value for char in '/\\?#'):
        raise PolicyError('tunnel grants name a host only; paths, queries and fragments are not allowed')
    literal = value.startswith('[') or re.fullmatch(r'[0-9.]+', value) is not None
    try:
        ipaddress.ip_address(value)
        literal = True
    except ValueError:
        pass
    if literal:
        raise PolicyError('tunnel grants must name a DNS host, not an IP literal')
    if ':' in value:
        raise PolicyError(f'tunnel grants always open port {TUNNEL_PORT}; give the host without a port')
    try:
        return hostname(value)
    except PolicyError:
        raise PolicyError('tunnel grants must name a valid DNS host with at least one dot') from None


def tunnel_entry(host):
    host = tunnel_host(host)
    # The canonical text never equals a read rule, which starts with https:// or github.com/.
    return {'id': acl_id('tunnel:' + host), 'host': host}


def tunnel_list(values):
    """Validate stored or snapshot tunnel grants against their own hosts."""
    if not isinstance(values, list) or len(values) > MAX_TUNNELS:
        raise PolicyError(f'a project holds at most {MAX_TUNNELS} tunnel grants')
    result = []
    for value in values:
        fields(value, ('id', 'host'))
        entry = tunnel_entry(value['host'])
        if value != entry:
            raise PolicyError('tunnel grant does not match its host')
        result.append(entry)
    if len({entry['id'] for entry in result}) != len(result):
        raise PolicyError('duplicate tunnel grant')
    return result


def acl_snapshot(value):
    fields(value, ('schema', 'acls'), ('tunnels',))
    if type(value['schema']) is not int or value['schema'] != 1:
        raise PolicyError('invalid ACL snapshot')
    acls, tunnels = acl_list(value['acls']), tunnel_list(value.get('tunnels', []))
    if {entry['id'] for entry in acls} & {entry['id'] for entry in tunnels}:
        raise PolicyError('duplicate ACL entry')
    return {'schema': 1, 'acls': acls, 'tunnels': tunnels}


def acl_match(acls, host, port, path):
    """Return the first active ACL and route granting a read of path, or None."""
    for entry in acls:
        for item in entry['routes']:
            prefix = item['prefix']
            if (item['host'], item['port']) == (host, port) and (
                    path.startswith(prefix) or path + '/' == prefix):
                return entry, item
    return None
