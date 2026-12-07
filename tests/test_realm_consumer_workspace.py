"""Consumer identity, pinned owner boundary and actual Git workspace integration.

The offline owner stub tests the adapter seam, not Hygiene conformance. A separate
source receipt records replay using the actual four pinned Hygiene files.
"""
from copy import deepcopy
from contextlib import redirect_stdout
import io
import json
import os
import importlib.util
import py_compile
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import realm_workspace as ws
import realm_consumer_workspace as cw

FIXTURES = ROOT / 'fixtures/consumer-workspaces'
AS_OF = '2026-12-07T00:00:00Z'


def declared(*args, **kwargs):
    return ({'valid': True, 'authority': 'declarations-only', 'readiness': 'gated',
             'diagnostics': ['PF-SOURCE-PREVIEW', 'PF-UNAVAILABLE'],
             'adoption_authorized': False, 'publication_authorized': False},
            {'repository': 'egohygiene/hygiene', 'revision': '1' * 40, 'pin_sha256': '2' * 64})


class ConsumerWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.filters = {'include': [], 'exclude': [], 'classes': [],
                        'include_archived': False, 'include_private': True, 'offline': True}
        self.owner = patch.object(cw, 'check_owner', side_effect=declared)
        self.owner.start()
        self.addCleanup(self.owner.stop)

    def consumer(self, label='external'):
        directory = self.root / label
        directory.mkdir()
        for name in ('consumer', 'catalog', 'state'):
            (directory / (name + '.json')).write_bytes((FIXTURES / (name + '.' + label + '.json')).read_bytes())
        distribution = directory / 'distribution.json'
        distribution.write_bytes((FIXTURES / 'distribution.source.json').read_bytes())
        catalog = directory / 'catalog.json'
        profile = ws.load(directory / 'consumer.json')
        config = {'schema_version': 'realm.workspace-local-config/v1', 'consumer_id': profile['id'],
                  'root': str(directory / 'clones'), 'state_directory': str(directory / 'generated'),
                  'existing_clones': [], 'classifications': [], 'extensions': [], 'settings': {},
                  'profile': None, 'distribution': None, 'catalog_max_age_days': None}
        config = cw.configure(config, profile=directory / 'consumer.json', distribution=distribution,
                              state=directory / 'state.json', catalog=catalog,
                              hygiene_source=self.root / 'owner', as_of=AS_OF)
        config_path = directory / 'config.json'
        ws.new_file(config_path, ws.canonical(config))
        return config, catalog, config_path

    def clone(self, config, name):
        path = Path(config['root']) / ws.slot(name)
        path.mkdir(parents=True)
        def git(*args):
            return subprocess.check_output(['git', '-C', str(path), *args], env=ws.git_env(),
                                           stderr=subprocess.DEVNULL)
        git('init', '--quiet', '--initial-branch=main')
        git('config', 'user.name', 'Workspace fixture')
        git('config', 'user.email', 'fixture@example.invalid')
        (path / 'source.txt').write_text('original\n')
        (path / 'Taskfile.yml').write_text("version: '3'\ntasks: {}\n")
        git('add', '.')
        git('commit', '--quiet', '-m', 'fixture')
        git('remote', 'add', 'origin', 'https://github.com/' + name + '.git')
        return path

    def plan(self, config, catalog):
        return ws.make_plan(config, catalog, None, self.filters, AS_OF)

    def test_org_and_user_source_preview_project_existing_clones_and_keep_git_state(self):
        for label in ('external', 'personal'):
            config, catalog, _ = self.consumer(label)
            owner = ws.load(catalog)['provider']['login']
            clone = self.clone(config, owner + '/shared')
            before = {name: (clone / '.git' / name).read_bytes() for name in ('HEAD', 'config', 'index')}
            (clone / 'source.txt').write_text('user edit\n')
            plan = self.plan(config, catalog)
            self.assertEqual('consumer-declarations-only', plan['native_context'])
            self.assertEqual('base', plan['consumer_context']['realm_selection']['native_id'])
            self.assertEqual(cw.CONTRACT, plan['catalog']['contract'])
            self.assertEqual('consumer-local-source', plan['catalog']['validation_scope'])
            self.assertEqual(['PF-SOURCE-PREVIEW', 'PF-UNAVAILABLE'],
                             plan['consumer_context']['declarations']['diagnostics'])
            result = ws.apply(config, plan, catalog, None)
            self.assertEqual('partial', result['status'])
            self.assertEqual(before, {name: (clone / '.git' / name).read_bytes() for name in before})
            workspace = ws.state_paths(config)[1]
            self.assertEqual(owner + '/shared', ws.load(workspace)['folders'][0]['name'])
            self.assertEqual(0o600, workspace.stat().st_mode & 0o777)
            raw = workspace.read_bytes()
            self.assertEqual(result, ws.apply(config, plan, catalog, None))
            self.assertEqual(raw, workspace.read_bytes())
            ws.unregister(config)
            self.assertTrue(clone.is_dir())

    def test_external_clone_stays_blocked_even_with_explicit_flag(self):
        config, catalog, _ = self.consumer()
        self.filters['offline'] = False
        plan = self.plan(config, catalog)
        self.assertNotIn('clone', [item['action'] for item in plan['repositories']])
        with patch.object(ws, 'clone_repository', side_effect=AssertionError('provider called')):
            ws.apply(config, plan, catalog, None, clone_missing=True)

    def test_catalog_raw_bytes_revision_visibility_provider_and_consumer_are_bound(self):
        config, catalog, _ = self.consumer()
        original = catalog.read_bytes()
        for key, value in [('consumer_id', 'wrong.consumer'), ('revision', '2.0.0'),
                           ('visibility', 'public'), ('provider', {'provider': 'github', 'login': 'other', 'kind': 'User'})]:
            data = json.loads(original)
            data[key] = value
            catalog.write_bytes(ws.canonical(data))
            with self.assertRaises(ws.WorkspaceError):
                self.plan(config, catalog)
        catalog.write_bytes(original + b' ')
        with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.consumer-catalog-binding'):
            self.plan(config, catalog)
        catalog.write_bytes(original)
        self.assertEqual('consumer-declarations-only', self.plan(config, catalog)['native_context'])

    def test_unknown_dialect_unknown_fields_duplicate_names_and_foreign_repository_refuse(self):
        config, catalog, _ = self.consumer()
        data = ws.load(catalog)
        for mutate in (lambda x: x.update(schema_version='invented.catalog/v1'),
                       lambda x: x.update(credential='sentinel-secret'),
                       lambda x: x['repositories'].append(deepcopy(x['repositories'][0])),
                       lambda x: x['repositories'][0].update(full_name='foreign/shared')):
            changed = deepcopy(data)
            mutate(changed)
            catalog.write_bytes(ws.canonical(changed))
            with self.assertRaises(ws.WorkspaceError):
                self.plan(config, catalog)
        self.assertFalse(Path(config['state_directory']).exists())

    def test_rebound_foreign_owner_private_classification_and_unknown_schema_refs_refuse(self):
        config, catalog, _ = self.consumer()
        def rebind(data):
            catalog.write_bytes(ws.canonical(data))
            profile_path = Path(config['consumer_inputs']['profile'])
            profile = ws.load(profile_path)
            profile['repository_catalog'].update(sha256=ws.sha(catalog.read_bytes()),
                uri='urn:sha256:' + ws.sha(catalog.read_bytes()), visibility=data['visibility'])
            profile_path.write_bytes(ws.canonical(profile))
            config['profile'] = cw.binding(profile)
        data = ws.load(catalog)
        foreign = deepcopy(data)
        foreign['repositories'][0]['full_name'] = 'foreign/shared'
        rebind(foreign)
        with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.consumer-catalog-owner'):
            self.plan(config, catalog)
        public = deepcopy(data)
        public['visibility'] = 'public'
        rebind(public)
        with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.private-catalog-classification'):
            self.plan(config, catalog)
        with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.unsupported-schema-reference'):
            ws.grammar({}, {'$ref': 'https://example.invalid/schema.json'})

    def test_real_cli_refusal_contains_only_codes_without_import_alias_traceback(self):
        config, catalog, path = self.consumer()
        data = ws.load(catalog)
        data['unrecognized-private-field'] = 'private-sentinel'
        catalog.write_bytes(ws.canonical(data))
        output = self.root / 'refused-plan.json'
        result = subprocess.run([sys.executable, str(ROOT / 'tools/realm_workspace.py'),
            'plan', '--config', str(path), '--catalog', str(catalog), '--as-of', AS_OF,
            '--output', str(output), '--offline'], capture_output=True, text=True)
        self.assertEqual(2, result.returncode)
        self.assertEqual('', result.stderr)
        self.assertEqual({'status': 'blocked', 'diagnostics': ['workspace.invalid-input']},
                         json.loads(result.stdout))
        self.assertFalse(output.exists())

    def test_current_state_changes_refuse_previously_applied_noop(self):
        config, catalog, _ = self.consumer()
        plan = self.plan(config, catalog)
        ws.apply(config, plan, catalog, None)
        state = Path(config['consumer_inputs']['state'])
        data = ws.load(state)
        data['evidence'] = [{'type': 'evidence', 'uri': 'urn:sha256:' + 'a'*64,
                             'revision': '1.0.0', 'sha256': 'a'*64, 'visibility': 'private'}]
        state.write_bytes(ws.canonical(data))
        with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.stale-plan'):
            ws.apply(config, plan, catalog, None)

    def test_refresh_overlays_ownership_and_private_stdout_remain_native_engine_behavior(self):
        config, catalog, config_path = self.consumer()
        plan = self.plan(config, catalog)
        ws.apply(config, plan, catalog, None)
        config['settings']['editor.tabSize'] = 4
        ws.apply(config, self.plan(config, catalog), catalog, None, refresh=True)
        self.assertEqual(4, ws.load(ws.state_paths(config)[1])['settings']['editor.tabSize'])
        output = self.root / 'doctor.json'
        config_path.write_bytes(ws.canonical(config))
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            result = ws.main(['doctor', '--config', str(config_path), '--catalog', str(catalog),
                              '--as-of', AS_OF, '--output', str(output), '--include-private', '--offline'])
        self.assertEqual(0, result)
        for secret in ('example-consumer', str(self.root), 'private', 'repository_count'):
            self.assertNotIn(secret, stdout.getvalue())
        projection = ws.state_paths(config)[1]
        projection.write_bytes(projection.read_bytes() + b' ')
        with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.generated-drift'):
            ws.unregister(config)

    def test_explicit_multi_org_composition_is_current_collision_safe_and_removable(self):
        members = []
        preserved = {}
        for label in ('external', 'personal'):
            config, catalog, path = self.consumer(label)
            owner = ws.load(catalog)['provider']['login']
            clone = self.clone(config, owner + '/shared')
            self.clone(config, owner + '/private')
            ws.apply(config, self.plan(config, catalog), catalog, None)
            preserved.update({p: p.read_bytes() for p in ws.state_paths(config)[1:]})
            members.append({'config': str(path), 'catalog': str(catalog), 'catalog_receipt': None})
        config = {'schema_version': 'realm.workspace-composition/v1', 'id': 'selected-local',
                  'state_directory': str(self.root / 'composed'), 'members': members}
        result = cw.apply_composition(config)
        self.assertEqual('local-projection-only', result['authority'])
        self.assertEqual({'example.consumer', 'example.personal'},
                         {member['consumer_id'] for member in result['members']})
        projection = ws.load(cw.composition_paths(config)[1])
        self.assertEqual(4, len(projection['folders']))
        self.assertEqual(4, len({x['name'] for x in projection['folders']}))
        self.assertEqual(result, cw.apply_composition(config))
        self.assertEqual(preserved, {p: p.read_bytes() for p in preserved})
        cw.unregister_composition(config)
        self.assertEqual(preserved, {p: p.read_bytes() for p in preserved})

    def test_composition_cannot_consume_workspace_or_plan_swapped_after_ownership_check(self):
        members, configs = [], []
        for label in ('external', 'personal'):
            local, catalog, path = self.consumer(label)
            ws.apply(local, self.plan(local, catalog), catalog, None)
            configs.append(local)
            members.append({'config': str(path), 'catalog': str(catalog), 'catalog_receipt': None})
        composition = {'schema_version': 'realm.workspace-composition/v1', 'id': 'swapped',
                       'state_directory': str(self.root / 'composed'), 'members': members}
        original = ws.owned_projection
        def swap_workspace(config):
            manifest = original(config)
            workspace = ws.state_paths(config)[1]
            data = ws.load(workspace)
            data['folders'].append({'name': 'foreign/secret', 'path': '../../foreign'})
            workspace.write_bytes(ws.canonical(data))
            return manifest
        with patch.object(ws, 'owned_projection', side_effect=swap_workspace):
            with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.composition-member-stale'):
                cw.apply_composition(composition)
        self.assertFalse(cw.composition_paths(composition)[1].exists())
        # Restore exact emitted projection, then substitute a valid new plan.
        for local, member in zip(configs, members):
            plan = ws.load(ws.state_paths(local)[3])
            ws.state_paths(local)[1].write_bytes(ws.render(local, plan)[0])
        def swap_plan(config):
            manifest = original(config)
            saved = ws.state_paths(config)[3]
            changed = ws.load(saved)
            changed['as_of'] = '2026-12-08T00:00:00Z'
            changed['plan_id'] = ws.sha(ws.canonical({key: value for key, value in changed.items() if key != 'plan_id'}))
            saved.write_bytes(ws.canonical(changed))
            return manifest
        with patch.object(ws, 'owned_projection', side_effect=swap_plan):
            with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.composition-member-stale'):
                cw.apply_composition(composition)
        self.assertFalse(cw.composition_paths(composition)[1].exists())

    def test_composition_library_writers_refuse_unqualified_hosts_before_state_writes(self):
        config = {'schema_version': 'realm.workspace-composition/v1', 'id': 'unqualified',
                  'state_directory': str(self.root / 'never-created'),
                  'members': [{'config': str(self.root / 'not-read-config'),
                               'catalog': str(self.root / 'not-read-catalog'), 'catalog_receipt': None}] * 2}
        with patch.object(cw.sys, 'platform', 'darwin'):
            for writer in (cw.apply_composition, cw.unregister_composition):
                with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.host-unqualified'):
                    writer(config)
        self.assertFalse(Path(config['state_directory']).exists())

    def test_composition_rejects_duplicate_stale_wrong_owner_and_drift_before_output(self):
        members = []
        configs = []
        for label in ('external', 'personal'):
            config, catalog, path = self.consumer(label)
            ws.apply(config, self.plan(config, catalog), catalog, None)
            configs.append(config)
            members.append({'config': str(path), 'catalog': str(catalog), 'catalog_receipt': None})
        config = {'schema_version': 'realm.workspace-composition/v1', 'id': 'selected-local',
                  'state_directory': str(self.root / 'composed'), 'members': members}
        duplicate = deepcopy(config)
        duplicate['members'][1] = duplicate['members'][0]
        with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.composition-duplicate-consumer'):
            cw.apply_composition(duplicate)
        ws.state_paths(configs[1])[1].write_bytes(b'changed')
        with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.generated-drift'):
            cw.apply_composition(config)
        self.assertFalse(cw.composition_paths(config)[1].exists())


class OwnerLoaderTests(unittest.TestCase):
    def test_loader_uses_retained_source_schemas_and_ignores_caller_pyc(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'owner'
            source.mkdir()
            marker = root / 'unverified-source-executed'
            paths = ['tools/portable_foundation.py', 'schemas/organization-consumer.v1alpha1.schema.json',
                     'schemas/foundation-distribution.v1alpha1.schema.json',
                     'schemas/organization-resolved-state.v1alpha1.schema.json']
            body = ("from pathlib import Path\nROOT=Path(__file__).resolve().parents[1]\n"
                    "def validate(*args, **kwargs):\n"
                    " assert (ROOT/'schemas/organization-consumer.v1alpha1.schema.json').read_bytes()==b'{}'\n"
                    " return {'valid':True,'authority':'declarations-only','adoption_authorized':False,'publication_authorized':False}\n").encode()
            files = []
            for index, relative in enumerate(paths):
                path = source / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body if index == 0 else b'{}')
                files.append({'path': relative, 'sha256': ws.sha(path.read_bytes())})
            pin = root / 'pin.json'
            pin.write_bytes(ws.canonical({'repository':'egohygiene/hygiene','revision':'1'*40,'files':files}))
            alternate = root / 'alternate.py'
            alternate.write_bytes(b'raise RuntimeError("unverified bytecode")'.ljust(len(body), b' '))
            stamp = (source / paths[0]).stat().st_mtime
            os.utime(alternate, (stamp, stamp))
            cache = Path(importlib.util.cache_from_source(str(source / paths[0])))
            cache.parent.mkdir(exist_ok=True)
            py_compile.compile(str(alternate), cfile=str(cache), doraise=True)
            original = ws.read_bytes
            def read_and_swap(path):
                raw = original(path)
                if Path(path) == source / paths[-1]:
                    (source / paths[0]).write_text('raise RuntimeError("source reopened")')
                    (source / paths[1]).write_text('changed')
                return raw
            with patch.object(cw, 'OWNER_PIN', pin), patch.object(ws, 'read_bytes', side_effect=read_and_swap):
                result, receipt = cw.check_owner({}, {}, {}, source, AS_OF)
            self.assertTrue(result['valid'])
            self.assertEqual('1'*40, receipt['revision'])
            self.assertFalse(marker.exists())
            with patch.object(cw, 'OWNER_PIN', pin):
                with self.assertRaisesRegex(ws.WorkspaceError, 'workspace.owner-pin'):
                    cw.check_owner({}, {}, {}, source, AS_OF)


if __name__ == '__main__':
    unittest.main()
