"""Compare a checkout's product specs with the reference requirement manifest.

The module is shared with every wrapper and reads no profile itself: callers
pass the profile, the specs and the manifest. A requirement is parsed as its
whole block, normalized with the profile's names replaced by placeholders, and
digested with SHA-256. Departures between a checkout and its manifest are
returned as data.
"""
import collections
import hashlib
import json
from pathlib import Path
import re

NORMALIZATION = 1
MANIFEST_SCHEMA = 1
EXCEPTIONS_SCHEMA = 1
EXCEPTION_KINDS = ('variant', 'omitted')

Requirement = collections.namedtuple('Requirement', 'title block')
Departure = collections.namedtuple('Departure', 'capability requirement kind')
ExceptionEntry = collections.namedtuple('ExceptionEntry', 'capability requirement kind reference reason')

_REQUIREMENT = '### Requirement:'
_SECTION_HEADING = re.compile(r'^#{1,2}(?:\s|$)')
_DIGEST = re.compile(r'^[0-9a-f]{64}$')


class SpecAlignmentError(ValueError):
    """An input of the comparison that cannot be parsed or understood."""


def _profile_value(profile, key):
    if isinstance(profile, dict):
        if key not in profile:
            raise SpecAlignmentError(f'the profile has no {key}')
        return profile[key]
    try:
        return getattr(profile, key)
    except AttributeError:
        raise SpecAlignmentError(f'the profile has no {key}') from None


def _profile_substitutions(profile):
    name = _profile_value(profile, 'name')
    display_name = _profile_value(profile, 'display_name')
    wrapper = _profile_value(profile, 'wrapper')
    env_prefix = _profile_value(profile, 'env_prefix')
    label_namespace = _profile_value(profile, 'label_namespace')
    identifiers = _profile_value(profile, 'identifiers')
    substitutions = {}

    def add(value, placeholder):
        if isinstance(value, str) and value:
            substitutions.setdefault(value, placeholder)

    add(label_namespace, '<LABELS>')
    add(env_prefix, '<PREFIX>')
    add(wrapper, '<WRAPPER>')
    add(display_name, '<DISPLAY>')
    for identifier in identifiers:
        if '-' in identifier:
            add(identifier, '<NAME>')
    add(name, '<NAME>')
    for identifier in identifiers:
        if '-' not in identifier:
            add(identifier, '<IDENT>')
    add(name.title(), '<TITLE>')
    return sorted(substitutions.items(), key=lambda item: (-len(item[0]), item[0]))


def _substitution_pattern(profile):
    substitutions = _profile_substitutions(profile)
    if not substitutions:
        return None, {}
    pattern = re.compile(r'(?<![A-Za-z0-9])(?:' + '|'.join(re.escape(value) for value, _ in substitutions)
                         + r')(?![A-Za-z0-9])')
    return pattern, dict(substitutions)


def normalize(text, profile):
    """Replace the profile's values with placeholders, collapse whitespace and strip."""
    if not isinstance(text, str):
        raise SpecAlignmentError('text to normalize must be a string')
    pattern, substitutions = _substitution_pattern(profile)
    if pattern is not None:
        text = pattern.sub(lambda match: substitutions[match.group(0)], text)
    text = text.replace('<P>', '<PREFIX>')
    return re.sub(r'\s+', ' ', text).strip()


def parse_requirements(text):
    """The requirement blocks of a spec, from each Requirement heading to the next heading."""
    if not isinstance(text, str):
        raise SpecAlignmentError('spec text must be a string')
    lines = text.splitlines(keepends=True)
    starts = []
    for index, line in enumerate(lines):
        stripped = line.rstrip('\r\n')
        if stripped.startswith(_REQUIREMENT):
            starts.append((index, stripped[len(_REQUIREMENT):].strip()))
    requirements = []
    for start, title in starts:
        end = len(lines)
        for index in range(start + 1, len(lines)):
            stripped = lines[index].rstrip('\r\n')
            if stripped.startswith(_REQUIREMENT) or _SECTION_HEADING.match(stripped):
                end = index
                break
        requirements.append(Requirement(title, ''.join(lines[start:end])))
    return requirements


def read_specs(specs_root):
    """{capability: spec text} for the capability specs under an openspec/specs directory."""
    root = Path(specs_root)
    specs = {}
    if not root.is_dir():
        return specs
    for path in sorted(root.rglob('spec.md')):
        capability = path.parent.relative_to(root).as_posix()
        if not capability or capability == '.':
            continue
        try:
            specs[capability] = path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as error:
            raise SpecAlignmentError(f'cannot read spec {path}: {error}') from None
    return specs


def normalized_requirements(text, profile):
    """({normalized title: normalized block}, [duplicate titles]) for a capability spec."""
    result = {}
    duplicates = []
    for requirement in parse_requirements(text):
        title = normalize(requirement.title, profile)
        block = normalize(requirement.block, profile)
        if title in result:
            duplicates.append(title)
        else:
            result[title] = block
    return result, duplicates


def digest(text):
    """The SHA-256 hex digest of normalized or raw text, as given."""
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def parse_classes(data):
    """The capability classes of tools/spec-classes.json as {capability: 'product' or 'family'}."""
    if not isinstance(data, dict):
        raise SpecAlignmentError('tools/spec-classes.json must be an object')
    unknown = sorted(set(data) - {'schema', 'product', 'family'})
    if unknown:
        raise SpecAlignmentError('tools/spec-classes.json has unknown keys: ' + ', '.join(unknown))
    if data.get('schema') != 1:
        raise SpecAlignmentError('tools/spec-classes.json must have schema 1')
    classes = {}
    for kind in ('product', 'family'):
        values = data.get(kind)
        if not isinstance(values, list) or not all(isinstance(value, str) and value for value in values):
            raise SpecAlignmentError(f'tools/spec-classes.json {kind} must be a list of capability names')
        for capability in values:
            if capability in classes:
                raise SpecAlignmentError(f'capability {capability} is classed twice: '
                                         f'{classes[capability]} and {kind}')
            classes[capability] = kind
    return classes


def build_manifest(specs, profile, classes, tag, commit):
    """The requirement manifest of the reference's main specs at a tag."""
    if not isinstance(tag, str) or not tag or not isinstance(commit, str) or not commit:
        raise SpecAlignmentError('a manifest needs a tag and a commit')
    if not isinstance(classes, dict) or not all(kind in ('product', 'family') for kind in classes.values()):
        raise SpecAlignmentError('classes must map capabilities to product or family')
    capabilities = set(specs)
    unclassed = sorted(capability for capability in capabilities if capability not in classes)
    if unclassed:
        raise SpecAlignmentError('tools/spec-classes.json does not class: ' + ', '.join(unclassed))
    manifest = {
        'schema': MANIFEST_SCHEMA,
        'normalization': NORMALIZATION,
        'tag': tag,
        'commit': commit,
        'family': sorted(capability for capability in capabilities if classes[capability] == 'family'),
        'product': {},
    }
    for capability in sorted(capability for capability in capabilities if classes[capability] == 'product'):
        blocks, duplicates = normalized_requirements(specs[capability], profile)
        if duplicates:
            raise SpecAlignmentError(f'{capability}: duplicate requirement title {duplicates[0]!r}')
        manifest['product'][capability] = {title: digest(block) for title, block in sorted(blocks.items())}
    return manifest


def manifest_text(manifest):
    """The deterministic bytes of a manifest as text, ending with a newline."""
    return json.dumps(manifest, indent=2) + '\n'


def parse_manifest(value):
    """Validate the structure of a requirement manifest and return it."""
    if not isinstance(value, dict):
        raise SpecAlignmentError('the manifest must be an object')
    required = {'schema', 'normalization', 'tag', 'commit', 'family', 'product'}
    missing = sorted(required - set(value))
    unknown = sorted(set(value) - required)
    if missing:
        raise SpecAlignmentError('the manifest lacks: ' + ', '.join(missing))
    if unknown:
        raise SpecAlignmentError('the manifest has unknown keys: ' + ', '.join(unknown))
    if value['schema'] != MANIFEST_SCHEMA:
        raise SpecAlignmentError(f"the manifest schema {value['schema']!r} is not {MANIFEST_SCHEMA}")
    if type(value['normalization']) is not int:
        raise SpecAlignmentError('the manifest normalization version must be an integer')
    if not isinstance(value['tag'], str) or not value['tag']:
        raise SpecAlignmentError('the manifest needs a tag')
    if not isinstance(value['commit'], str) or not value['commit']:
        raise SpecAlignmentError('the manifest needs a commit')
    family = value['family']
    if not isinstance(family, list) or not all(isinstance(name, str) and name for name in family):
        raise SpecAlignmentError('the manifest family must be a list of capability names')
    if len(set(family)) != len(family):
        raise SpecAlignmentError('the manifest family lists a capability twice')
    product = value['product']
    if not isinstance(product, dict):
        raise SpecAlignmentError('the manifest product must map capabilities to requirements')
    for capability, requirements in product.items():
        if not isinstance(capability, str) or not capability:
            raise SpecAlignmentError('the manifest product has an invalid capability')
        if not isinstance(requirements, dict):
            raise SpecAlignmentError(f'the manifest product {capability} must map titles to digests')
        for title, digest_value in requirements.items():
            if not isinstance(title, str) or not title:
                raise SpecAlignmentError(f'the manifest product {capability} has an invalid title')
            if not isinstance(digest_value, str) or not _DIGEST.fullmatch(digest_value):
                raise SpecAlignmentError(f'the manifest digest of {capability} {title!r} is not a SHA-256 digest')
    overlap = sorted(set(family) & set(product))
    if overlap:
        raise SpecAlignmentError('the manifest classes capabilities as both family and product: '
                                 + ', '.join(overlap))
    return value


def load_manifest(path):
    path = Path(path)
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise SpecAlignmentError(f'cannot read manifest {path}: {error}') from None
    return parse_manifest(value)


def parse_exceptions(value):
    """Validate an exception file and return its entries."""
    if value is None:
        return []
    if not isinstance(value, dict):
        raise SpecAlignmentError('an exception file must be an object')
    missing = sorted({'schema', 'exceptions'} - set(value))
    unknown = sorted(set(value) - {'schema', 'exceptions'})
    if missing:
        raise SpecAlignmentError('the exception file lacks: ' + ', '.join(missing))
    if unknown:
        raise SpecAlignmentError('the exception file has unknown keys: ' + ', '.join(unknown))
    if value['schema'] != EXCEPTIONS_SCHEMA:
        raise SpecAlignmentError(f"the exception schema {value['schema']!r} is not {EXCEPTIONS_SCHEMA}")
    entries = value['exceptions']
    if not isinstance(entries, list):
        raise SpecAlignmentError('the exception file exceptions must be a list')
    parsed = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise SpecAlignmentError(f'exception {index} must be an object')
        capability = entry.get('capability')
        requirement = entry.get('requirement')
        where = f'exception {index} ({capability!r} / {requirement!r})'
        if not isinstance(capability, str) or not capability:
            raise SpecAlignmentError(f'{where} needs a capability')
        if not isinstance(requirement, str) or not requirement:
            raise SpecAlignmentError(f'{where} needs a requirement')
        if 'reason' not in entry or not isinstance(entry['reason'], str) or not entry['reason'].strip():
            raise SpecAlignmentError(f'{where} lacks a non-empty reason')
        missing = sorted({'capability', 'requirement', 'kind', 'reference', 'reason'} - set(entry))
        unknown = sorted(set(entry) - {'capability', 'requirement', 'kind', 'reference', 'reason'})
        if missing:
            raise SpecAlignmentError(f'{where} lacks: ' + ', '.join(missing))
        if unknown:
            raise SpecAlignmentError(f'{where} has unknown keys: ' + ', '.join(unknown))
        kind = entry['kind']
        if kind not in EXCEPTION_KINDS:
            raise SpecAlignmentError(f'{where} kind {kind!r} is not one of: ' + ', '.join(EXCEPTION_KINDS))
        reference = entry['reference']
        if not isinstance(reference, str) or not _DIGEST.fullmatch(reference):
            raise SpecAlignmentError(f'{where} reference is not a SHA-256 digest')
        parsed.append(ExceptionEntry(capability, requirement, kind, reference, entry['reason']))
    return parsed


def load_exceptions(path):
    """Read an exception file; a missing file means no exceptions."""
    path = Path(path)
    if not path.is_file():
        return []
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise SpecAlignmentError(f'cannot read exceptions {path}: {error}') from None
    try:
        return parse_exceptions(value)
    except SpecAlignmentError as error:
        raise SpecAlignmentError(f'{path}: {error}') from None


def compare_specs(specs, profile, manifest, exceptions=()):
    """Every departure of a checkout's specs from its manifest, as Departure data."""
    manifest = parse_manifest(manifest)
    if manifest['normalization'] != NORMALIZATION:
        raise SpecAlignmentError(
            f"the manifest normalization version {manifest['normalization']} differs from "
            f'the module normalization version {NORMALIZATION}')
    if isinstance(exceptions, dict):
        exceptions = parse_exceptions(exceptions)
    else:
        exceptions = list(exceptions or ())
    family = set(manifest['family'])
    product = manifest['product']
    departures = []

    valid = {}
    for entry in exceptions:
        if not isinstance(entry, ExceptionEntry):
            entry = ExceptionEntry(*entry)
        if entry.capability not in product or entry.requirement not in product[entry.capability]:
            departures.append(Departure(entry.capability, entry.requirement, 'unknown-exception'))
            continue
        expected = product[entry.capability][entry.requirement]
        if entry.reference != expected:
            departures.append(Departure(entry.capability, entry.requirement, 'stale-exception'))
            continue
        valid.setdefault((entry.capability, entry.requirement), []).append(entry)

    for capability in sorted(family):
        if capability in specs:
            departures.append(Departure(capability, None, 'family-capability'))

    for capability in sorted(product):
        expected_requirements = product[capability]
        if capability not in specs:
            departures.append(Departure(capability, None, 'missing-capability'))
            continue
        blocks, duplicates = normalized_requirements(specs[capability], profile)
        actual = {title: digest(block) for title, block in blocks.items()}
        for title in sorted(set(duplicates)):
            departures.append(Departure(capability, title, 'duplicate'))
        for title in sorted(expected_requirements):
            expected_digest = expected_requirements[title]
            covered = valid.get((capability, title), ())
            variants = [entry for entry in covered if entry.kind == 'variant']
            omitted = [entry for entry in covered if entry.kind == 'omitted']
            if title in actual:
                if actual[title] == expected_digest:
                    if variants:
                        departures.append(Departure(capability, title, 'unneeded-exception'))
                    if omitted:
                        departures.append(Departure(capability, title, 'omitted-present'))
                else:
                    if not variants:
                        departures.append(Departure(capability, title, 'different'))
                    if omitted:
                        departures.append(Departure(capability, title, 'omitted-present'))
            elif not omitted:
                departures.append(Departure(capability, title, 'missing'))
        for title in sorted(actual):
            if title not in expected_requirements:
                departures.append(Departure(capability, title, 'extra'))
    return sorted(departures, key=lambda departure: (
        departure.capability, departure.requirement or '', departure.kind))


def compare_checkout(root, profile, manifest, exceptions=()):
    """Compare the checkout's openspec/specs with its manifest."""
    specs = read_specs(Path(root) / 'openspec/specs')
    return compare_specs(specs, profile, manifest, exceptions)
