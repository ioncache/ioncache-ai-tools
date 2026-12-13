"""Reconcile plugin-owned settings with the shipped feature catalog."""
import argparse
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import tomllib

DEFAULTS = Path(__file__).resolve().parents[2] / 'config/defaults.json'
FILENAME = 'ioncache-ai-tools.local.json'
HOSTS = ('claude', 'copilot', 'codex')
LOCK_WAIT_SECONDS = 0.25
RENAMED_FEATURES = {'skill:plugin-settings': 'skill:ioncache-ai-tools-settings'}
RETIRED_FEATURES = frozenset({
    'approval-recovery', 'claim-evidence', 'display-emdash', 'graphify',
    'never_kill_without_asking', 'review-jsdoc', 'skill:jsdoc', 'skill:plugin-settings', 'skill:task-authorization', 'task-authorization',
    'verify-state-before-claiming',
})


@dataclass(frozen=True)
class FeatureSettings:
    catalog: frozenset[str]
    disabled: frozenset[str]
    development_models: dict | None = None


def defaults():
    values = json.loads(DEFAULTS.read_text(encoding='utf-8'))['features']
    if not isinstance(values, dict) or not values or any(type(value) is not bool for value in values.values()):
        raise ValueError('shipped feature defaults must be booleans')
    return values


def paths(project):
    home = Path.home()
    return {
        'claude': (home / '.claude' / FILENAME, Path(project) / '.claude' / FILENAME),
        'copilot': (
            Path(os.environ.get('COPILOT_HOME') or home / '.copilot') / FILENAME,
            Path(project) / '.github/copilot' / FILENAME,
        ),
        'codex': (
            Path(os.environ.get('CODEX_HOME') or home / '.codex') / FILENAME,
            Path(project) / '.codex' / FILENAME,
        ),
    }


def settings(document, catalog, *, preserve_unknown=False):
    if not isinstance(document, dict):
        raise ValueError('plugin configuration must be an object')
    values = {}
    for key, enabled in (('disabledRules', False), ('enabledRules', True),
                         ('disabled_rules', False), ('enabled_rules', True)):
        names = document.get(key, [])
        if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
            raise ValueError(f'{key} must be a list of setting IDs')
        values.update({name: enabled for name in names})
    features = document.get('features', {})
    if not isinstance(features, dict):
        raise ValueError('features must be an object')
    values.update(features)
    for old, new in RENAMED_FEATURES.items():
        if old in values and old not in catalog and new in catalog:
            value = values.pop(old)
            if type(value) is not bool:
                raise ValueError(f'feature {old!r} must be true or false')
            values.setdefault(new, value)
    retained = {name: value for name, value in values.items()
                if name in catalog or (preserve_unknown and name not in RETIRED_FEATURES)}
    for name, value in retained.items():
        if type(value) is not bool:
            raise ValueError(f'feature {name!r} must be true or false')
    return retained


def model_restrictions(document, *, complete=False):
    values = document.get('development_models', {})
    if not isinstance(values, dict) or values.keys() - {'disallowed', 'advisory_only'}:
        raise ValueError('development_models supports disallowed and advisory_only lists')
    for names in values.values():
        if not isinstance(names, list) or any(
                not isinstance(name, str) or len(name) > 256 or
                not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:/-]*', name) for name in names):
            raise ValueError('model restrictions must be lists of model IDs or family names, without wildcards')
    defaults = json.loads(DEFAULTS.read_text(encoding='utf-8')).get('development_models', {}) if complete else {}
    return {**defaults, **values}


def reconcile(document, catalog, complete=True):
    values = settings(document, catalog, preserve_unknown=True)
    if complete:
        for name, enabled in catalog.items():
            values.setdefault(name, enabled)
    result = {'features': values}
    restrictions = model_restrictions(document, complete=complete)
    if restrictions:
        result['development_models'] = restrictions
    projects = document.get('projects', {})
    if not isinstance(projects, dict):
        raise ValueError('projects must be an object')
    if projects:
        result['projects'] = {
            root: reconcile(overrides, catalog, complete=False)
            for root, overrides in projects.items()
        }
    return result


def project_settings(document, project, catalog, *, model_overrides=None):
    project = Path(project).resolve()
    values = {}
    for root, overrides in document.get('projects', {}).items():
        try:
            resolved = Path(root).resolve()
        except (OSError, RuntimeError) as error:
            print(f'plugin-config: skipping unresolved embedded project {root!r}: {error}', file=sys.stderr)
            continue
        if resolved != project:
            continue
        for name, enabled in settings(overrides, catalog).items():
            values[name] = values.get(name, True) and enabled
        if model_overrides is not None:
            for key, names in model_restrictions(overrides).items():
                model_overrides.setdefault(key, set()).update(names)
    return values


def legacy_codex(path):
    if not path.exists():
        return {}
    config = tomllib.loads(path.read_text(encoding='utf-8'))
    section = config.get('ioncache-ai-tools', {})
    projects = config.get('projects', {})
    if not isinstance(section, dict) or not isinstance(projects, dict):
        raise ValueError('Codex plugin settings and projects must be tables')
    overrides = {}
    for root, data in projects.items():
        if not isinstance(data, dict):
            raise ValueError('Codex project settings must be tables')
        if 'ioncache-ai-tools' in data:
            overrides[root] = data['ioncache-ai-tools']
    result = dict(section)
    if overrides:
        result['projects'] = overrides
    return result


def write_atomic(path, text):
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_settings(path, catalog, complete, legacy, *, updates=None):
    try:
        original = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        original = None
    document = json.loads(original) if original is not None else (legacy or {})
    result = reconcile(document, catalog, complete)
    if updates:
        result['features'].update(updates)
    return original, result, json.dumps(result, indent=2) + '\n'


def acquire_lock(lock):
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('configuration lock is busy; retry synchronization') from None
            time.sleep(min(0.02, remaining))


def sync_file(path, catalog, complete=True, legacy=None, *, strict=True, updates=None):
    if updates and any(name not in catalog or type(value) is not bool for name, value in updates.items()):
        raise ValueError('updates must use shipped feature IDs and boolean values')
    # Worktree-local settings may intentionally symlink to the main worktree.
    path = path.resolve()
    original, result, text = read_settings(path, catalog, complete, legacy, updates=updates)
    if text == original:
        return result
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with (path.parent / ('.' + path.name + '.lock')).open('a', encoding='utf-8') as lock:
            acquire_lock(lock)
            original, result, text = read_settings(path, catalog, complete, legacy, updates=updates)
            if text != original:
                write_atomic(path, text)
    except OSError as error:
        if strict:
            raise
        # A persistence failure must not mask unreadable or concurrently changed preferences.
        _, result, _ = read_settings(path, catalog, complete, legacy)
        print(f'plugin-config: could not persist {path}: {error}', file=sys.stderr)
    return result


def synchronize(project, harness=None, *, strict=False, catalog=None, persist=True, global_only=False,
                read_observer=None, model_policies=None):
    catalog = defaults() if catalog is None else catalog
    disabled = set()
    for host, (global_path, project_path) in paths(project).items():
        legacy_path = global_path.with_name('config.toml')
        legacy = {}
        try:
            if host == 'codex' and not global_path.exists():
                legacy = legacy_codex(legacy_path)
            if host == harness or global_path.exists() or legacy:
                if persist:
                    global_config = sync_file(global_path, catalog, legacy=legacy, strict=strict)
                else:
                    path = global_path.resolve()
                    original, global_config, _ = read_settings(path, catalog, True, legacy)
                    if read_observer is not None:
                        read_observer(path, original, global_config, True)
            else:
                global_config = {'features': catalog}
                if not persist and read_observer is not None:
                    read_observer(global_path.resolve(), None, global_config, True)
            values = settings(global_config, catalog)
            restrictions = model_restrictions(global_config, complete=True)
            if not global_only:
                embedded = {}
                values.update(project_settings(global_config, project, catalog, model_overrides=embedded))
                restrictions.update({key: sorted(names) for key, names in embedded.items()})
            if not global_only and project_path.exists():
                if persist:
                    project_config = sync_file(project_path, catalog, complete=False, strict=strict)
                else:
                    path = project_path.resolve()
                    original, project_config, _ = read_settings(path, catalog, False, None)
                    if read_observer is not None:
                        read_observer(path, original, project_config, False)
                values.update(settings(project_config, catalog))
                restrictions.update(model_restrictions(project_config))
            if model_policies is not None:
                model_policies.append(restrictions)
            disabled.update(name for name, enabled in values.items() if not enabled)
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            if strict:
                raise
            # Never replace unreadable or malformed preferences with defaults.
            print(f'plugin-config: failed to read/sync {host} settings: {error}', file=sys.stderr)
            print('plugin-config: plugin features paused until this configuration is repaired.', file=sys.stderr)
            return set(catalog)
    if 'skill:review-code' in disabled and 'skill:review' in catalog:
        disabled.add('skill:review')
    return disabled


def feature_settings(data, *, refresh=False):
    snapshot = data.get('_ioncache_features')
    if isinstance(snapshot, FeatureSettings) and not refresh:
        return snapshot
    catalog = defaults()
    policies = []
    disabled = synchronize(data.get('cwd') or os.getcwd(), data.get('_ioncache_harness', 'claude'),
                           catalog=catalog, model_policies=policies)
    restrictions = {key: sorted({name for policy in policies for name in policy.get(key, [])})
                    for key in ('disallowed', 'advisory_only')}
    return FeatureSettings(frozenset(catalog), frozenset(disabled), restrictions)


def enabled(name, data):
    snapshot = feature_settings(data)
    return name in snapshot.catalog and name not in snapshot.disabled


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('host', choices=HOSTS)
    parser.add_argument('--project', default=os.getcwd(), help='project root for optional overrides')
    parser.add_argument('--feature', help='print the effective enabled state of one shipped feature as JSON')
    args = parser.parse_args()
    try:
        catalog = defaults()
        if args.feature and args.feature not in catalog:
            raise ValueError('unknown feature')
        disabled = synchronize(
            str(Path(args.project).resolve()), args.host,
            strict=True, catalog=catalog, persist=not args.feature,
        )
    except (OSError, ValueError, TypeError) as error:
        print(f'plugin-config: synchronization failed: {error}', file=sys.stderr)
        sys.exit(1)
    if args.feature:
        print(json.dumps({'enabled': args.feature not in disabled}))
    else:
        print(paths(args.project)[args.host][0])


if __name__ == '__main__':
    main()
