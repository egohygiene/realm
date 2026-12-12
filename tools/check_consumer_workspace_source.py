#!/usr/bin/env python3
"""Replay public synthetic consumer inputs using actual pinned Hygiene source.

Only disposable local Git fixtures and private temporary projections are written.
This has no provider/network, actual private inventory or editor launch path.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

import realm_consumer_workspace as cw
import realm_workspace as ws

ROOT = Path(__file__).resolve().parents[1]
AS_OF = '2026-12-07T00:00:00Z'


def git_fixture(root, name):
    root.mkdir(parents=True)
    templates = root.parent / (root.name + '-empty-template')
    templates.mkdir()
    def git(*arguments):
        code, raw = ws.process(['git', '-c', 'core.hooksPath=' + os.devnull,
                                '-C', str(root), *arguments], env=ws.git_env())
        ws.require(code == 0, 'workspace.fixture-git')
        return raw
    git('init', '--quiet', '--initial-branch=main', '--template=' + str(templates))
    git('config', 'user.name', 'Workspace source fixture')
    git('config', 'user.email', 'fixture@example.invalid')
    (root / 'source.txt').write_text('fixture original\n')
    (root / 'Taskfile.yml').write_text("version: '3'\ntasks: {}\n")
    git('add', '.')
    git('commit', '--quiet', '-m', 'source fixture')
    git('remote', 'add', 'origin', 'https://github.com/' + name + '.git')
    before = {key: ws.read_bytes(root / '.git' / key) for key in ('HEAD', 'index', 'config')}
    (root / 'source.txt').write_text('retained user change\n')
    return root, before


def qualify(hygiene_source):
    filters = {'include': [], 'exclude': [], 'classes': [], 'include_archived': False,
               'include_private': True, 'offline': True}
    observations = []
    fixture_root = ROOT / 'fixtures/consumer-workspaces'
    with tempfile.TemporaryDirectory(prefix='realm-consumer-source-') as temporary:
        root = Path(temporary)
        members, originals, clones = [], {}, []
        for label in ('external', 'personal', 'ego'):
            local = root / label
            local.mkdir()
            config = {'schema_version': 'realm.workspace-local-config/v1',
                      'consumer_id': 'egohygiene' if label == 'ego' else 'example.' + ('consumer' if label == 'external' else 'personal'),
                      'root': str(local / 'clones'), 'state_directory': str(local / 'generated'),
                      'existing_clones': [], 'classifications': [], 'extensions': [], 'settings': {},
                      'profile': None, 'distribution': None, 'catalog_max_age_days': None}
            if label == 'ego':
                catalog = ROOT / 'fixtures/workspaces/hygiene.repositories.v1.json'
                receipt = ROOT / 'fixtures/workspaces/hygiene.receipt.v1.json'
                selected = dict(filters, include=['egohygiene/realm'])
                name = 'egohygiene/realm'
            else:
                catalog, receipt = fixture_root / ('catalog.' + label + '.json'), None
                selected = filters
                config = cw.configure(config, profile=fixture_root / ('consumer.' + label + '.json'),
                    distribution=fixture_root / 'distribution.source.json',
                    state=fixture_root / ('state.' + label + '.json'), catalog=catalog,
                    hygiene_source=hygiene_source, as_of=AS_OF)
                name = ws.load(catalog)['provider']['login'] + '/shared'
            clone, before = git_fixture(Path(config['root']) / ws.slot(name), name)
            clones.append((clone, before))
            config_path = local / 'config.json'
            ws.new_file(config_path, ws.canonical(config))
            plan = ws.make_plan(config, catalog, receipt, selected, AS_OF)
            first = ws.apply(config, plan, catalog, receipt)
            files = ws.state_paths(config)[1:]
            baseline = {path: ws.read_bytes(path) for path in files}
            ws.require(ws.apply(config, plan, catalog, receipt) == first, 'workspace.fixture-repeat')
            ws.require(baseline == {path: ws.read_bytes(path) for path in files}, 'workspace.fixture-repeat')
            config['settings']['editor.tabSize'] = 3
            config_path.write_bytes(ws.canonical(config))
            refreshed = ws.make_plan(config, catalog, receipt, selected, AS_OF)
            current = ws.apply(config, refreshed, catalog, receipt, refresh=True)
            ws.require(ws.load(files[0])['settings']['editor.tabSize'] == 3, 'workspace.fixture-overlay')
            ws.require(ws.owned_projection(config) == current, 'workspace.fixture-doctor')
            originals.update({path: ws.read_bytes(path) for path in files})
            members.append({'config': str(config_path), 'catalog': str(catalog),
                            'catalog_receipt': str(receipt) if receipt else None})
            observations.append({'fixture': label, 'status': current['status'],
                                 'catalog_contract': current['catalog']['contract'],
                                 'native_context': current['native_context'],
                                 'apply_repeat_refresh': True, 'initial_status': first['status'],
                                 'owner_declarations_executed': label != 'ego'})
        composition = {'schema_version': 'realm.workspace-composition/v1', 'id': 'source-selected',
                       'state_directory': str(root / 'composed'), 'members': members}
        composed = cw.apply_composition(composition)
        composed_raw = {path: ws.read_bytes(path) for path in cw.composition_paths(composition)[1:]}
        ws.require(composed == cw.apply_composition(composition), 'workspace.fixture-repeat')
        ws.require(composed_raw == {path: ws.read_bytes(path) for path in composed_raw}, 'workspace.fixture-repeat')
        folders = ws.load(cw.composition_paths(composition)[1])['folders']
        ws.require(len(folders) == 3 and len({item['name'] for item in folders}) == 3,
                   'workspace.fixture-collision')
        cw.unregister_composition(composition)
        ws.require(originals == {path: ws.read_bytes(path) for path in originals}, 'workspace.fixture-member-mutation')
        for member in members:
            ws.unregister(ws.load_config(member['config']))
        for clone, before in clones:
            ws.require(before == {key: ws.read_bytes(clone / '.git' / key) for key in before},
                       'workspace.fixture-git-mutation')
            ws.require((clone / 'source.txt').read_text() == 'retained user change\n',
                       'workspace.fixture-content-mutation')
    paths = ['tools/realm_workspace.py', 'tools/realm_consumer_workspace.py',
             'tools/check_consumer_workspace_source.py', 'catalog/portable-foundation-owner.v1.json',
             'schemas/consumer-workspace-catalog.v1.schema.json']
    paths += [str(path.relative_to(ROOT)) for path in sorted(fixture_root.glob('*.json'))]
    return {'schema_version': 'realm.consumer-workspace-source-qualification/v1',
            'observed_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
            'source_base': '920b185e2ffe98f42319baa131b7130891869991',
            'assessment_as_of': AS_OF,
            'host': {'system': platform.system(), 'machine': platform.machine(), 'python': platform.python_version()},
            'owner': ws.load(cw.OWNER_PIN),
            'source_sha256': {path: ws.sha(ws.read_bytes(ROOT / path)) for path in paths},
            'observations': observations,
            'composition': {'members': 3, 'same_short_name_isolation': True,
                            'repeat_byte_equality': True, 'member_files_preserved': True,
                            'unregister_preserved_clones_and_authored_content': True},
            'authority': 'local-source-and-synthetic-fixture-only',
            'provider_network_calls': False, 'actual_private_consumer': 'not-assessed',
            'editor_and_other_hosts': 'not-assessed', 'native_environment_conformance': 'not-assessed'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hygiene-source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        report = qualify(args.hygiene_source)
        ws.new_file(args.output, ws.canonical(report) + b'\n')
        print(json.dumps({'status': 'qualified', 'authority': report['authority']}))
        return 0
    except ws.WorkspaceError as error:
        print(json.dumps({'status': 'blocked', 'diagnostics': [str(error)]}))
        return 2
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError):
        print(json.dumps({'status': 'blocked', 'diagnostics': ['workspace.invalid-or-unavailable']}))
        return 2


if __name__ == '__main__':
    sys.exit(main())
