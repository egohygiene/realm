#!/usr/bin/env python3
"""Consumer admission for the existing Realm workspace engine, never a resolver.

Hygiene validates profile/distribution/overview declarations. Realm owns only its
closed workspace catalog. Neither declaration admits a native environment.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json
import os
import sys
import tempfile
import types

import realm_workspace as ws

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = 'https://schemas.egohygiene.io/realm/consumer-workspace-catalog.v1.schema.json'
OWNER_PIN = ROOT / 'catalog/portable-foundation-owner.v1.json'


def binding(value):
    return {key: value[key] for key in ('id', 'version')} | {'sha256': ws.sha(ws.canonical(value))}


def check_owner(profile, distribution, state, source, as_of):
    """Compile retained hash-verified owner bytes and use an isolated schema tree."""
    pin = ws.load(OWNER_PIN)
    verified = {}
    for item in pin['files']:
        relative = Path(item['path'])
        ws.require(not relative.is_absolute() and '..' not in relative.parts,
                   'workspace.owner-pin')
        raw = ws.read_bytes(Path(source) / relative)
        ws.require(ws.sha(raw) == item['sha256'], 'workspace.owner-pin')
        verified[item['path']] = raw
    ws.require(set(verified) == {'tools/portable_foundation.py',
                                'schemas/organization-consumer.v1alpha1.schema.json',
                                'schemas/foundation-distribution.v1alpha1.schema.json',
                                'schemas/organization-resolved-state.v1alpha1.schema.json'},
               'workspace.owner-pin')
    with tempfile.TemporaryDirectory(prefix='realm-consumer-owner-') as temporary:
        isolated = Path(temporary)
        for relative, raw in verified.items():
            path = isolated / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        module = types.ModuleType('realm_pinned_hygiene_portable_foundation')
        module.__file__ = str(isolated / 'tools/portable_foundation.py')
        prior = sys.dont_write_bytecode
        try:
            sys.dont_write_bytecode = True
            exec(compile(verified['tools/portable_foundation.py'], module.__file__, 'exec'), module.__dict__)
            result = module.validate(profile, distribution, state, as_of=as_of, public_output=False)
        except ModuleNotFoundError:
            raise ws.WorkspaceError('workspace.owner-runtime-unavailable') from None
        except Exception:
            raise ws.WorkspaceError('workspace.owner-rejected') from None
        finally:
            sys.dont_write_bytecode = prior
    ws.require(result.get('valid') is True and result.get('authority') == 'declarations-only'
               and result.get('adoption_authorized') is False
               and result.get('publication_authorized') is False,
               'workspace.owner-authority')
    return result, {'repository': pin['repository'], 'revision': pin['revision'],
                    'pin_sha256': ws.sha(ws.canonical(pin))}


def catalog_input(raw, config, as_of):
    """Admit this Realm dialect, not arbitrary opaque Hygiene catalog artifacts."""
    catalog = ws.check(ws.decode(raw), 'consumer-workspace-catalog')
    context = config.get('consumer_inputs')
    ws.require(context is not None and as_of is not None, 'workspace.consumer-inputs-required')
    profile, distribution, state = (ws.load(context[key]) for key in ('profile', 'distribution', 'state'))
    result, owner = check_owner(profile, distribution, state, context['hygiene_source'], as_of)
    ws.require(profile['id'] == config['consumer_id'] == catalog['consumer_id']
               and binding(profile) == config['profile']
               and binding(distribution) == config['distribution'], 'workspace.consumer-binding')
    ws.require(profile['provider'] is not None and profile['provider'] == catalog['provider']
               and profile['kind'] == catalog['provider']['kind'], 'workspace.consumer-provider')
    artifact = profile['repository_catalog']
    ws.require(artifact['type'] == 'catalog' and artifact['sha256'] == ws.sha(raw)
               and artifact['revision'] == catalog['revision']
               and artifact['visibility'] == catalog['visibility'], 'workspace.consumer-catalog-binding')
    names = [ws.repository(item['full_name']) for item in catalog['repositories']]
    ws.require(len(names) == len(set(names)), 'workspace.duplicate-repository')
    expected = {ws.repository(x['repository']['name']) for x in profile['repository_selections']}
    ws.require(set(names) == expected and all(name.split('/')[0] == catalog['provider']['login'].lower()
                                            for name in names), 'workspace.consumer-catalog-owner')
    ws.utc(catalog['observed_at'])
    ws.require(catalog['visibility'] != 'public'
               or all(item['visibility'] == 'public' for item in catalog['repositories']),
               'workspace.private-catalog-classification')
    ws.require(profile['privacy']['visibility'] != 'public' or catalog['visibility'] == 'public',
               'workspace.private-catalog-classification')
    choices = {x['id']: x for x in profile['capabilities']}
    realm = []
    for cap in distribution['capabilities']:
        choice = choices.get(cap['id'])
        if (cap['producer'] == {'provider': 'github', 'name': 'egohygiene/realm'}
                and choice is not None and choice['selection'] != 'disabled'):
            realm.append({'capability_id': cap['id'], 'native_id': cap['native_id'],
                          'profile': choice['profile'], 'artifact': cap['artifact'],
                          'availability': cap['availability'], 'lifecycle': cap['lifecycle']})
    ws.require(len(realm) == 1, 'workspace.realm-selection-unqualified')
    provenance = {'schema_version': 'realm.consumer-workspace-context/v1',
                  'provider': catalog['provider'], 'profile': binding(profile),
                  'distribution': binding(distribution), 'state_sha256': ws.sha(ws.canonical(state)),
                  'catalog_artifact': artifact, 'owner': owner,
                  'declarations': {'authority': result['authority'], 'readiness': result['readiness'],
                                   'diagnostics': result['diagnostics']},
                  'realm_selection': realm[0], 'native_conformance': 'not-verified'}
    normalized = {'schema_version': '1.0.0', 'organization': catalog['provider']['login'],
                  'repository_count': len(names), 'observed_at': catalog['observed_at'],
                  'repositories': [dict(item, name=ws.repository(item['full_name']).split('/')[1])
                                   for item in catalog['repositories']]}
    receipt = {'schema_version': 'realm.workspace-catalog-validation/v1',
               'catalog_contract': CONTRACT, 'validator_owner': 'egohygiene/realm',
               'validator_sha256': ws.sha(ws.read_bytes(Path(__file__))),
               'source_revision': catalog['revision'], 'source_sha256': ws.sha(raw),
               'result': 'valid', 'visibility': catalog['visibility'],
               'validation_scope': 'consumer-local-source', 'consumer_context': provenance}
    return normalized, receipt


def configure(config, *, profile, distribution, state, catalog, hygiene_source, as_of):
    value = deepcopy(config)
    value['consumer_inputs'] = {key: str(ws.no_links(path)) for key, path in {
        'profile': profile, 'distribution': distribution, 'state': state,
        'catalog': catalog, 'hygiene_source': hygiene_source}.items()}
    value['profile'] = binding(ws.load(profile))
    value['distribution'] = binding(ws.load(distribution))
    catalog_input(ws.read_bytes(catalog), value, as_of)
    return ws.validate_config(value)


def composition_paths(config):
    return ws.state_paths({'state_directory': config['state_directory'],
                           'consumer_id': 'composition-' + config['id']})


def validate_composition(config):
    ws.require(set(config) == {'schema_version', 'id', 'state_directory', 'members'}
               and config['schema_version'] == 'realm.workspace-composition/v1'
               and isinstance(config['id'], str) and ws.IDENTITY.fullmatch(config['id'])
               and len(config['id']) <= 100, 'workspace.composition-input')
    ws.require(isinstance(config['members'], list) and 2 <= len(config['members']) <= 16,
               'workspace.composition-members')
    ws.require(Path(config['state_directory']).is_absolute(), 'workspace.absolute-local-root-required')
    ws.external_path(Path(config['state_directory']) / 'placeholder')
    for member in config['members']:
        ws.require(isinstance(member, dict) and set(member) == {'config', 'catalog', 'catalog_receipt'},
                   'workspace.composition-input')
        ws.require(all(isinstance(member[key], str) and Path(member[key]).is_absolute()
                       for key in ('config', 'catalog')), 'workspace.composition-input')
        ws.require(member['catalog_receipt'] is None or
                   isinstance(member['catalog_receipt'], str)
                   and Path(member['catalog_receipt']).is_absolute(), 'workspace.composition-input')
    return ws.check(config, 'workspace-composition')


def owned_composition(config):
    _, workspace, state, saved = composition_paths(config)
    if not any(path.exists() or path.is_symlink() for path in (workspace, state, saved)):
        return None
    ws.require(all(path.is_file() and not path.is_symlink() for path in (workspace, state, saved)),
               'workspace.partial-generated-state')
    previous = validate_composition(ws.load(saved))
    manifest = ws.load(state)
    ws.require(set(manifest) == {'schema_version', 'id', 'config_sha256', 'workspace_sha256',
                                'authority', 'members'}
               and manifest['schema_version'] == 'realm.composed-workspace/v1'
               and manifest['id'] == config['id'] == previous['id']
               and manifest['authority'] == 'local-projection-only'
               and manifest['config_sha256'] == ws.sha(ws.canonical(previous))
               and manifest['workspace_sha256'] == ws.sha(ws.read_bytes(workspace)),
               'workspace.generated-drift')
    return ws.check(manifest, 'composed-workspace')


def render_composition(config):
    """Explicitly selected, current, separately owned projections only."""
    validate_composition(config)
    directory, *_ = composition_paths(config)
    folders, tasks, extensions, manifests, consumers, repositories = [], [], set(), [], set(), set()
    for member in config['members']:
        local = ws.load_config(member['config'])
        consumer = local['consumer_id']
        ws.require(consumer not in consumers, 'workspace.composition-duplicate-consumer')
        consumers.add(consumer)
        manifest = ws.owned_projection(local)
        ws.require(manifest is not None, 'workspace.composition-member-unregistered')
        previous = ws.decode(ws.read_bytes(ws.state_paths(local)[3]))
        ws.verify_plan(previous)
        ws.require(previous['plan_id'] == manifest['plan_id'], 'workspace.composition-member-stale')
        current = ws.make_plan(local, Path(member['catalog']), member['catalog_receipt'],
                               previous['filters'], previous['as_of'])
        ws.require(current == previous and manifest['config_sha256'] == ws.sha(ws.canonical(local)),
                   'workspace.composition-member-stale')
        workspace_raw = ws.read_bytes(ws.state_paths(local)[1])
        ws.require(ws.sha(workspace_raw) == manifest['workspace_sha256'],
                   'workspace.composition-member-stale')
        projection = ws.check(ws.decode(workspace_raw), 'vscode-workspace')
        for folder in projection['folders']:
            name = folder['name']
            ws.require(name not in repositories, 'workspace.composition-duplicate-repository')
            repositories.add(name)
            absolute = ws.no_links(ws.state_paths(local)[0] / folder['path'])
            relative = os.path.relpath(absolute, directory)
            label = name
            folders.append({'name': label, 'path': relative})
            for task in projection['tasks']['tasks']:
                if task['options']['cwd'] == '${workspaceFolder:' + name + '}':
                    value = deepcopy(task)
                    value['label'] = task['label']
                    value['options']['cwd'] = '${workspaceFolder:' + label + '}'
                    tasks.append(value)
        extensions.update(projection['extensions']['recommendations'])
        manifests.append(manifest)
    projection = {'folders': folders,
                  'settings': {'git.autofetch': False, 'task.allowAutomaticTasks': 'off'},
                  'extensions': {'recommendations': sorted(extensions)},
                  'tasks': {'version': '2.0.0', 'tasks': tasks}}
    ws.check(projection, 'vscode-workspace')
    raw = json.dumps(projection, indent=2, ensure_ascii=False).encode() + b'\n'
    manifest = {'schema_version': 'realm.composed-workspace/v1', 'id': config['id'],
                'config_sha256': ws.sha(ws.canonical(config)), 'workspace_sha256': ws.sha(raw),
                'authority': 'local-projection-only', 'members': manifests}
    return raw, ws.check(manifest, 'composed-workspace')


def apply_composition(config, *, refresh=False):
    validate_composition(config)
    ws.require(sys.platform == 'linux', 'workspace.host-unqualified')
    lock_config = {'state_directory': config['state_directory'], 'consumer_id': 'composition-' + config['id']}
    with ws.workspace_lock(lock_config):
        old = owned_composition(config)
        raw, manifest = render_composition(config)
        if old == manifest:
            return old
        ws.require(old is not None if refresh else old is None, 'workspace.registration-state')
        _, workspace, state, saved = composition_paths(config)
        ws.publish_payloads([(workspace, raw), (saved, ws.canonical(config) + b'\n'),
                             (state, ws.canonical(manifest) + b'\n')], replace=old is not None)
        return manifest


def unregister_composition(config):
    validate_composition(config)
    ws.require(sys.platform == 'linux', 'workspace.host-unqualified')
    lock_config = {'state_directory': config['state_directory'], 'consumer_id': 'composition-' + config['id']}
    with ws.workspace_lock(lock_config):
        ws.require(owned_composition(config) is not None, 'workspace.not-registered')
        for path in composition_paths(config)[1:]:
            path.unlink()
    return {'status': 'unregistered', 'repositories_removed': False, 'members_removed': False}
