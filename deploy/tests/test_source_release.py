"""Cross-platform source and coordinator preflight tests; no external services."""

import json
import hashlib
import io
from contextlib import nullcontext
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import publish
import schema_release
import source_release


def record_office(root, revision):
    state = root / '.deploy_state'
    state.mkdir(exist_ok=True)
    (state / 'office-success.json').write_text(json.dumps({'revision': revision}), encoding='utf-8')


class SourceReleaseTests(unittest.TestCase):
    def test_pinned_revision_does_not_publish_a_later_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True,
                                               stderr=subprocess.DEVNULL).strip()
            git("init")
            git("config", "user.name", "Deployment Test")
            git("config", "user.email", "deployment-test@example.invalid")
            (root / ".gitignore").write_text(".deploy_state/\n")
            revisions = []
            for name in ("live", "reviewed", "unrelated"):
                (root / "code.txt").write_text(name)
                git("add", ".")
                git("commit", "-m", name)
                revisions.append(git("rev-parse", "HEAD"))
            git("checkout", "--detach", revisions[0])
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'missing verified receipt for office'):
                source_release.prepare(root, root / '.deploy_state', False,
                                       pinned_revision=revisions[1], scope='office-whatsapp-connector')
            self.assertFalse((root / '.deploy_state' / 'sources').exists())
            record_office(root, revisions[0])
            source, revision, previous, observed, _ = source_release.prepare(
                root, root / ".deploy_state", False, pinned_revision=revisions[1], scope='office-whatsapp-connector')
            self.assertEqual(revision, revisions[1])
            self.assertEqual(previous, revisions[0])
            self.assertEqual((source / "code.txt").read_text(), "reviewed")
            self.assertEqual((root / "code.txt").read_text(), "live")
            self.assertEqual(observed, {'office': revisions[0]})
            with self.assertRaisesRegex(ValueError, "full commit SHA"):
                source_release.prepare(root, root / ".deploy_state", False, pinned_revision="HEAD")
            git("checkout", "--detach", revisions[2])
            with self.assertRaisesRegex(RuntimeError, "not a fast-forward"):
                source_release.prepare(root, root / ".deploy_state", False, pinned_revision=revisions[1])

    def test_preparation_never_changes_live_and_next_release_keeps_tracking(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(path, *args):
                return subprocess.check_output(["git", *args], cwd=path, text=True, stderr=subprocess.DEVNULL).strip()
            bare = root / "remote.git"
            git(root, "init", "--bare", str(bare))
            author = root / "author"
            git(root, "clone", str(bare), str(author))
            git(author, "checkout", "-b", "main")
            git(author, "config", "user.name", "Deployment Test")
            git(author, "config", "user.email", "deployment-test@example.invalid")
            (author / "code.txt").write_text("old")
            (author / ".gitignore").write_text(".deploy_state/\n")
            git(author, "add", ".")
            git(author, "commit", "-m", "Initial fixture")
            git(author, "push", "-u", "origin", "main")
            live = root / "office"
            git(root, "clone", "-b", "main", str(bare), str(live))
            for version in ("second", "third"):
                old = (live / "code.txt").read_text()
                (author / "code.txt").write_text(version)
                git(author, "commit", "-am", version)
                git(author, "push")
                record_office(live, git(live, 'rev-parse', 'HEAD'))
                source, revision, previous, _, _ = source_release.prepare(
                    live, live / ".deploy_state", True, scope='office-whatsapp-connector')
                self.assertEqual((live / "code.txt").read_text(), old)
                self.assertEqual((source / "code.txt").read_text(), version)
                self.assertEqual(git(live, "rev-parse", "HEAD"), previous)
                git(live, "merge", "--ff-only", revision)
                self.assertEqual(git(live, "symbolic-ref", "--short", "HEAD"), "main")
                self.assertEqual(git(live, "rev-parse", "--abbrev-ref", "@{upstream}"), "origin/main")

            git(live, "config", "user.name", "Deployment Test")
            git(live, "config", "user.email", "deployment-test@example.invalid")
            (live / "code.txt").write_text("reviewed local change")
            git(live, "commit", "-am", "Unpushed reviewed change")
            record_office(live, git(live, 'rev-parse', 'HEAD'))
            source, revision, previous, _, _ = source_release.prepare(
                live, live / ".deploy_state", True, scope='office-whatsapp-connector')
            self.assertEqual(revision, previous)
            self.assertEqual((source / "code.txt").read_text(), "reviewed local change")
            (author / "code.txt").write_text("divergent change")
            git(author, "commit", "-am", "Divergent change")
            git(author, "push")
            with self.assertRaisesRegex(RuntimeError, "not a fast-forward"):
                source_release.prepare(live, live / ".deploy_state", True)
            self.assertEqual(git(live, "rev-parse", "HEAD"), previous)

    def test_current_office_receipt_must_match_running_checkout(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            record_office(root, 'a' * 40)
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'missing verified receipt for office'):
                source_release.production_sources(root / '.deploy_state', None, 'b' * 40, 'c' * 40, {'office'})

    def test_skipped_or_deferred_destination_cannot_borrow_the_global_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            config = {
                'opt_in_hosts': {'singapore': ['singapore']},
                'routing_targets': {'colorwork': []},
                'static_targets': [
                    {'host': 'beijing', 'root': '/shop', 'domain': 'shop.test'},
                    {'host': 'singapore', 'root': '/site', 'domain': 'site.test'},
                ],
            }
            revision = 'a' * 40
            (state / 'publish-success.json').write_text(json.dumps({
                'revision': revision, 'scope': 'cloud-only', 'include_singapore': False,
                'deferred': ['shop.test: waiting for backend'],
                'outbound': {'revision': 'b' * 40, 'status': 'verified'},
            }), encoding='utf-8')
            self.assertEqual(source_release.verified_targets(state, lambda *_: json.dumps(config)), {
                'beijing-backend': revision, 'singapore-outbound': 'b' * 40,
            })
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'singapore:/site'):
                source_release.production_sources(state, lambda *_: json.dumps(config), revision, revision, {'singapore:/site'})

    def test_legacy_interrupted_activation_requires_confirmation_for_unknown_targets(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            previous, attempted = 'a' * 40, 'b' * 40
            (state / 'publish-success.json').write_text(json.dumps({
                'revision': previous, 'scope': 'office-and-cloud', 'source_revisions': {'static': previous},
            }), encoding='utf-8')
            (state / 'publish-current.json').write_text(json.dumps({
                'status': 'failed', 'activation_started': True, 'revision': attempted,
                'scope': 'office-and-cloud', 'include_singapore': False,
            }), encoding='utf-8')
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'missing verified receipt for static'):
                source_release.production_sources(state, None, previous, 'c' * 40, {'static'})
            self.assertEqual(source_release.production_sources(state, None, previous, attempted, {'static'}), ({'static': previous}, {}))
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'missing verified receipt for static'):
                source_release.production_sources(state, None, previous, attempted, {'static'}, include_singapore=True)

    def test_newer_legacy_recovery_receipt_supersedes_only_its_targets(self):
        old, recovered = 'a' * 40, 'b' * 40
        config = {'static_targets': [{'host': 'test', 'root': '/site', 'domain': 'test'}]}
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            with patch.object(source_release.time, 'time_ns', return_value=1):
                source_release.record_target(state, 'test:/site', old)
                source_release.record_target(state, 'skipped:/site', old)
            publish.atomic_json(state / 'publish-success.json', {'revision': recovered, 'scope': 'office-and-cloud'})
            source_release.record_target(state, 'other:/site', old)
            revisions = source_release.verified_targets(state, lambda *_: json.dumps(config))
            self.assertEqual(revisions['test:/site'], recovered)
            self.assertEqual(revisions['skipped:/site'], old)

    def test_new_candidate_uses_verified_partial_receipts_and_requires_pending_target_confirmation(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            old, interrupted, candidate = (char * 40 for char in 'abc')
            journal = state / 'publish-current.json'
            journal.write_text(json.dumps({
                'status': 'failed', 'activation_started': True, 'revision': interrupted,
                'scope': 'office-and-cloud', 'include_singapore': False,
                'completed': ['verified'], 'pending_sources': ['pending'], 'source_revisions': {'pending': old},
            }), encoding='utf-8')
            source_release.record_target(state, 'pending', None)
            required = {'verified', 'pending'}
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'missing verified receipt for pending;'):
                source_release.production_sources(state, None, old, candidate, required)
            entry = {'reviewed_by': 'Fixture reviewer', 'evidence': 'Compared live artifact', 'revision': old}
            plan = {'candidate': candidate, 'scope': 'office-and-cloud', 'include_singapore': False,
                    'journal_sha256': hashlib.sha256(journal.read_bytes()).hexdigest(), 'targets': {'pending': entry}}
            (state / 'source-confirmations.json').write_text(json.dumps(plan), encoding='utf-8')
            observed, used = source_release.production_sources(state, None, old, candidate, required)
            self.assertEqual(observed, {'verified': interrupted, 'pending': old})
            self.assertEqual(used, {'pending': {**entry, 'journal_sha256': hashlib.sha256(journal.read_bytes()).hexdigest()}})
            journal.write_text(journal.read_text(encoding='utf-8') + '\n', encoding='utf-8')
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'release journal changed'):
                source_release.production_sources(state, None, old, candidate, required)

    def test_conflicting_production_path_is_reported_and_requires_reconciliation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root, encoding='utf-8', stderr=subprocess.DEVNULL).strip()

            git('init')
            git('config', 'user.name', 'Deployment Test')
            git('config', 'user.email', 'deployment-test@example.invalid')
            path = root / 'managed.txt'
            path.write_text('shared\n', encoding='utf-8')
            git('add', 'managed.txt')
            git('commit', '-m', 'Shared origin')
            base = git('rev-parse', 'HEAD')
            path.write_text('hotfix\n', encoding='utf-8')
            git('commit', '-am', 'Production hotfix')
            production = git('rev-parse', 'HEAD')
            git('checkout', '--detach', base)
            path.write_text('conflicting edit\n', encoding='utf-8')
            git('commit', '-am', 'Conflicting edit')
            candidate = git('rev-parse', 'HEAD')

            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'conflicting paths: managed.txt'):
                source_release.ensure_production_retained(root, git, candidate, {'beijing-backend': production})
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'Production source unresolved for beijing-backend'):
                source_release.ensure_production_retained(root, git, candidate, {'beijing-backend': '0' * 40})
            self.assertEqual(git('rev-parse', 'HEAD'), candidate)
            self.assertEqual(path.read_text(encoding='utf-8'), 'conflicting edit\n')

            git('checkout', '--detach', base)
            (root / 'next.txt').write_text('unrelated change\n', encoding='utf-8')
            git('add', 'next.txt')
            git('commit', '-m', 'Unrelated candidate change')
            git('merge', '-s', 'ours', '--no-edit', production)
            candidate = git('rev-parse', 'HEAD')
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'candidate lacks production changes'):
                source_release.ensure_production_retained(root, git, candidate, {'beijing-backend': production})
            path.write_text('hotfix\n', encoding='utf-8')
            git('commit', '-am', 'Retain the reviewed hotfix content')
            replacement = git('rev-parse', 'HEAD')
            source_release.ensure_production_retained(root, git, replacement, {'beijing-backend': production})
            path.write_text('hotfix updated for a new requirement\n', encoding='utf-8')
            git('commit', '-am', 'Follow-up to retained hotfix')
            candidate = git('rev-parse', 'HEAD')
            ledger = [{'production': production, 'replacement': replacement, 'evidence': 'reviewed fixture comparison'}]
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'conflicting paths: managed.txt'):
                source_release.ensure_production_retained(root, git, candidate, {'beijing-backend': production})
            source_release.ensure_production_retained(root, git, candidate, {'beijing-backend': production}, ledger=ledger)
            invalid = [{'production': production, 'replacement': base, 'evidence': 'fixture does not contain hotfix'}]
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'Invalid hotfix registration'):
                source_release.ensure_production_retained(root, git, candidate, {'beijing-backend': production}, ledger=invalid)
            git('checkout', '--detach', production)
            (root / 'later.txt').write_text('another production-only fix\n', encoding='utf-8')
            git('add', 'later.txt')
            git('commit', '-m', 'Independent production fix')
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'candidate lacks production changes'):
                source_release.ensure_production_retained(root, git, candidate, {'beijing-backend': git('rev-parse', 'HEAD')}, ledger=ledger)

    def test_partial_merge_cannot_hide_a_discarded_hotfix(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root, encoding='utf-8', stderr=subprocess.DEVNULL).strip()

            git('init')
            git('config', 'user.name', 'Deployment Test')
            git('config', 'user.email', 'deployment-test@example.invalid')
            path = root / 'hotfix.txt'
            path.write_text('shared\n', encoding='utf-8')
            git('add', '.')
            git('commit', '-m', 'Shared origin')
            base = git('rev-parse', 'HEAD')
            path.write_text('production fix\n', encoding='utf-8')
            (root / 'other.txt').write_text('uncontested production file\n', encoding='utf-8')
            git('add', '.')
            git('commit', '-m', 'Production release')
            production = git('rev-parse', 'HEAD')
            git('checkout', '--detach', base)
            path.write_text('mainline version\n', encoding='utf-8')
            git('commit', '-am', 'Mainline edit')
            with self.assertRaises(subprocess.CalledProcessError):
                git('merge', '--no-edit', production)
            git('checkout', '--ours', '--', 'hotfix.txt')
            git('add', 'hotfix.txt')
            git('commit', '--no-edit')
            self.assertTrue((root / 'other.txt').is_file())
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'conflicting paths: hotfix.txt'):
                source_release.ensure_production_retained(root, git, git('rev-parse', 'HEAD'), {'office': production})

    def test_december_4_inventory_allows_reviewed_singapore_backfill_and_genuine_first_release(self):
        root = Path(__file__).resolve().parents[2]

        def git(*args):
            return subprocess.check_output(['git', *args], cwd=root, encoding='utf-8', stderr=subprocess.DEVNULL).strip()

        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            dec4 = git('rev-parse', '1711b7a8')
            dec3 = git('rev-parse', 'f24f05d5')
            config = json.loads(git('show', dec4 + ':deploy/platforms.json'))
            (state / 'publish-success.json').write_text(json.dumps({
                'revision': dec4, 'scope': 'office-and-cloud', 'include_singapore': False,
                'outbound': {'status': 'verified', 'revision': dec4},
                'mail_worker': {'status': 'verify', 'revision': dec4},
            }), encoding='utf-8')
            record = state / 'office-success.json'
            record.write_text(json.dumps({'revision': dec4}), encoding='utf-8')
            all_targets = source_release.target_names(config, 'office-and-cloud', True)
            default = source_release.target_names(config, 'office-and-cloud', False)
            singapore = {'colorwork-routing:office', 'root@119.28.107.92:/var/www/ark/dist',
                         'root@119.28.107.92:/var/www/pm/dist'}
            self.assertEqual(all_targets - default, singapore)
            new_target = 'test.example:/var/www/first-release'
            required = all_targets | {new_target}
            with patch('cloud_backend.active_source', return_value=dec4):
                source_release.production_sources(state, git, dec4, dec4, default)
                with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'colorwork-routing:office'):
                    source_release.production_sources(state, git, dec4, dec4, required, include_singapore=True)
                reviewed = {'reviewed_by': 'Fixture reviewer', 'evidence': '12-03 artifact verified offline'}
                rows = {target: {**reviewed, 'revision': dec3} for target in singapore}
                rows[new_target] = {**reviewed, 'first_release': True}
                plan = {'candidate': dec4, 'scope': 'office-and-cloud', 'include_singapore': True, 'targets': rows}
                (state / 'source-confirmations.json').write_text(json.dumps(plan), encoding='utf-8')
                observed, decisions = source_release.production_sources(state, git, dec4, dec4, required, include_singapore=True)
                self.assertEqual(set(decisions), singapore | {new_target})
                self.assertTrue(all(observed[target] == dec3 for target in singapore))
                self.assertNotIn(new_target, observed)
                source_release.ensure_production_retained(root, git, dec4, observed)
                rows['colorwork-routing:office'] = {**reviewed, 'first_release': True}
                (state / 'source-confirmations.json').write_text(json.dumps(plan), encoding='utf-8')
                with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'cannot be confirmed as a first release'):
                    source_release.production_sources(state, git, dec4, dec4, required, include_singapore=True)

    def test_static_target_without_source_can_be_confirmed_by_verified_serving_bytes(self):
        candidate, digest = 'a' * 40, 'b' * 64
        host, root = 'target.example', '/var/www/ark/dist'
        target = f'{host}:{root}'
        git = lambda *_: json.dumps({'static_targets': [{'host': host, 'root': root}]})
        rows = {target: {'artifact_sha256': digest, 'reviewed_by': 'Fixture reviewer',
                         'evidence': 'Compared serving files and reviewed replacement plus rollback'}}
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            publish.atomic_json(state / 'source-confirmations.json', {
                'candidate': candidate, 'scope': 'office-and-cloud', 'include_singapore': False,
                'journal_sha256': None, 'targets': rows,
            })
            with patch('static_sync.remote', return_value={'artifact_sha256': digest}) as remote:
                revisions = {}
                decisions = source_release.confirm_sources(state, git, candidate, candidate, 'office-and-cloud',
                                                           False, {target}, revisions, {})
                remote.assert_called_once_with(host, {'action': 'active-artifact', 'root': root})
                self.assertNotIn(target, revisions)
                self.assertEqual(decisions[target]['artifact_sha256'], digest)
                remote.return_value = {'artifact_sha256': 'c' * 64}
                current = {'revision': candidate, 'scope': 'office-and-cloud', 'include_singapore': False,
                           'status': 'prepared', 'source_confirmations': decisions}
                with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'active artifact changed'):
                    source_release.confirm_sources(state, git, candidate, candidate, 'office-and-cloud',
                                                   False, {target}, {}, current)

    def test_static_artifact_probe_reads_legacy_serving_tree_without_lock(self):
        import remote_static

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'dist'
            root.mkdir()
            (root / 'index.html').write_bytes(b'active html')
            (root / 'logo.png').write_bytes(b'active image')
            expected = remote_static.artifact_id({name: remote_static.sha(root / name)
                                                  for name in ('index.html', 'logo.png')})
            with patch.object(remote_static, 'ROOTS', {str(root)}), patch.object(remote_static, 'locked') as locked:
                with patch('sys.stdin', io.StringIO(json.dumps({'action': 'active-artifact', 'root': str(root)}))):
                    with patch('builtins.print') as output:
                        remote_static.main()
                self.assertEqual(json.loads(output.call_args.args[0]), {'artifact_sha256': expected})
                locked.assert_not_called()
            self.assertEqual(list(Path(folder).iterdir()), [root])

    def test_scoped_release_records_verified_sources_and_keeps_them_during_preview(self):
        import colorwork_routing
        import okki_outbound_release

        revision, old = 'a' * 40, 'b' * 40
        item = {'payload': {'region': 'office'}}
        target = 'colorwork-routing:office'
        with tempfile.TemporaryDirectory() as folder, patch.object(publish, 'deployment_lock', nullcontext):
            state = Path(folder)
            with (patch.object(publish, 'STATE', state), patch.object(source_release, 'clean_revision', return_value=revision),
                  patch.object(colorwork_routing, 'prepare', return_value=[item]),
                  patch.object(colorwork_routing, 'activate', return_value={'region': 'office'}) as activate_route,
                  patch.object(okki_outbound_release, 'artifact', return_value={}),
                  patch.object(okki_outbound_release, 'invoke', return_value={'status': 'enabled'}) as outbound):
                source_release.record_target(state, target, old)
                colorwork_routing.execute(prepare_only=True, include_singapore=True)
                okki_outbound_release.execute(prepare_only=True)
                activate_route.assert_not_called()
                self.assertEqual(outbound.call_args.args[1], 'prepare')
                self.assertEqual(source_release.recorded_revisions(state), {target: old})
                colorwork_routing.execute(prepare_only=False, include_singapore=True)
                okki_outbound_release.execute()
                self.assertEqual(source_release.recorded_revisions(state), {target: revision, 'singapore-outbound': revision})
                activate_route.side_effect = RuntimeError('triggered failure')
                with self.assertRaisesRegex(RuntimeError, 'triggered failure'):
                    colorwork_routing.execute(prepare_only=False, include_singapore=True)
                self.assertIsNone(source_release.recorded_revisions(state)[target])

    def test_beijing_success_receipt_requires_clean_matching_head(self):
        import remote_backend

        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            revision = 'a' * 40
            marker = state / 'backend-success.json'
            marker.write_text(json.dumps({'revision': revision, 'status': 'updated'}), encoding='utf-8')
            with (patch.object(remote_backend, 'STATE', state),
                  patch.object(remote_backend, 'verified_navigation_source', return_value=False)):
                with patch.object(remote_backend, 'run', side_effect=[revision, '', revision]):
                    self.assertEqual(remote_backend.active_source(), {'status': 'verified', 'revision': revision})
                with patch.object(remote_backend, 'run', side_effect=[revision, ' M managed.txt']):
                    with self.assertRaisesRegex(RuntimeError, 'checkout does not match'):
                        remote_backend.active_source()
                with patch.object(remote_backend, 'run', return_value='b' * 40):
                    with self.assertRaisesRegex(RuntimeError, 'checkout does not match'):
                        remote_backend.active_source()
                candidate = 'b' * 40
                (state / f'backend-prepared-{candidate}.json').write_text(json.dumps({
                    'revision': candidate, 'previous': revision,
                }), encoding='utf-8')
                with patch.object(remote_backend, 'run', side_effect=[candidate, '', candidate]):
                    self.assertEqual(remote_backend.active_source(candidate), {
                        'status': 'verified', 'revision': candidate, 'resume_previous': revision,
                    })

    def test_beijing_source_read_is_lockless_and_remote_prepare_rechecks_expected_source(self):
        import remote_backend
        candidate, baseline = 'a' * 40, 'b' * 40
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            with patch.object(remote_backend, 'STATE', state), patch.object(remote_backend, 'active_source', return_value={
                'status': 'verified', 'revision': candidate, 'resume_previous': baseline,
            }) as observe:
                with patch('sys.stdin', io.StringIO(json.dumps({'action': 'active-source', 'resume_revision': candidate}))):
                    remote_backend.main()
                observe.assert_called_once_with(candidate)
                self.assertFalse((state / 'backend.lock').exists())
                fake_fcntl = SimpleNamespace(flock=lambda *args: None, LOCK_EX=1, LOCK_NB=2)
                request = {'action': 'prepare', 'revision': candidate, 'expected_previous': baseline, 'resume': True}
                with patch.dict(sys.modules, {'fcntl': fake_fcntl}), patch.object(remote_backend, 'prepare', return_value={}) as stage:
                    with patch('sys.stdin', io.StringIO(json.dumps(request))):
                        with self.assertRaisesRegex(RuntimeError, 'source evidence changed'):
                            remote_backend.main()
                    stage.assert_not_called()
                    request['expected_previous'] = candidate
                    with patch('sys.stdin', io.StringIO(json.dumps(request))):
                        remote_backend.main()
                    self.assertEqual(stage.call_args.kwargs['resume_previous'], baseline)

    def test_beijing_recognizes_verified_navigation_activation_without_backend_restart(self):
        import remote_backend

        head, old, artifact = 'a' * 40, 'b' * 40, 'c' * 64
        pointer = Path('/var/www/.ark-dist-releases/versions') / artifact
        current = SimpleNamespace(is_symlink=lambda: True, resolve=lambda strict: pointer,
                                  parent=pointer.parent.parent)
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            publish.atomic_json(state / 'backend-success.json', {'revision': old, 'status': 'updated'})
            static = MagicMock()
            static.__truediv__.return_value = current
            navigation = json.dumps({'candidate': head, 'status': 'succeeded',
                                     'checkout_clean': True, 'artifact': artifact})
            checks = [head, '', head, 'backend/app/system/navigation_access_manifest.json']
            with (patch.object(remote_backend, 'STATE', state), patch.object(remote_backend, 'NAVIGATION_STATIC', static),
                  patch.object(remote_backend.subprocess, 'check_output', return_value=navigation),
                  patch.object(remote_backend.os, 'readlink', return_value=str(pointer.parent.parent / 'current'))):
                with patch.object(remote_backend, 'run', side_effect=checks):
                    self.assertEqual(remote_backend.active_source(), {'status': 'verified', 'revision': head})
                with patch.object(remote_backend, 'run', side_effect=[*checks[:3], 'backend/app/payments.py']):
                    with self.assertRaisesRegex(RuntimeError, 'checkout does not match'):
                        remote_backend.active_source()
                current.resolve = lambda strict: pointer.with_name('d' * 64)
                with patch.object(remote_backend, 'run', side_effect=checks):
                    with self.assertRaisesRegex(RuntimeError, 'checkout does not match'):
                        remote_backend.active_source()

    def test_beijing_client_requires_verified_full_revision(self):
        import cloud_backend
        with patch.object(cloud_backend, 'invoke', return_value={'status': 'verified', 'revision': 'a' * 40}) as invoke:
            self.assertEqual(cloud_backend.active_source(resume_revision='b' * 40), 'a' * 40)
            invoke.assert_called_once_with({'action': 'active-source', 'resume_revision': 'b' * 40})
            invoke.return_value['revision'] = 'short'
            with self.assertRaisesRegex(RuntimeError, 'response is invalid'):
                cloud_backend.active_source()

    def test_real_production_only_fixes_are_blocked_and_equivalent_trees_pass(self):
        root = Path(__file__).resolve().parents[2]

        def git(*args):
            return subprocess.check_output(['git', *args], cwd=root, encoding='utf-8', stderr=subprocess.DEVNULL).strip()

        ledger = json.loads((root / 'deploy/hotfix-ledger.json').read_text(encoding='utf-8'))
        later = git('rev-parse', '0feeeb59')
        samples = [
            ('5b2bb2df', 'bc6366b5', '6996311e', 'backend/app/ai/text_snapshot.py'),
            ('4e5dc5aa', 'ee3e3a8c', 'a1bca5ad', 'services/whatsapp-connector/src/manager.js'),
        ]
        for release, old, fixed, path in samples:
            with self.subTest(release=release):
                production, missing, equivalent = (git('rev-parse', '--verify', sha + '^{commit}') for sha in (release, old, fixed))
                self.assertNotEqual(production, equivalent)
                receipts = {'office': production, 'beijing-backend': production}
                with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, path):
                    source_release.ensure_production_retained(root, git, missing, receipts, ledger=ledger)
                source_release.ensure_production_retained(root, git, equivalent, receipts)
                source_release.ensure_production_retained(root, git, later, receipts, ledger=ledger)

    def test_unverified_database_writers_block_before_any_stop(self):
        with patch.object(schema_release, "control") as control:
            with self.assertRaisesRegex(RuntimeError, "no services stopped"):
                schema_release.migrate({"pending": ["138_test"]}, {"migration_writers_verified": False})
        control.assert_not_called()

    def test_database_at_target_is_noop(self):
        with patch.object(schema_release, "run") as run:
            self.assertEqual(schema_release.migrate({"pending": []}, {}), [])
        run.assert_not_called()

    def test_writer_name_on_wrong_server_cannot_satisfy_inventory(self):
        inventory = {"migration_writers_verified": True, "migration_writers": [
            {"kind": "nssm", "host": "office", "service": "CommissionSystem"},
            {"kind": "nssm", "host": "office", "service": "WhatsAppConnector"},
            {"kind": "systemd", "host": "root@119.28.107.92", "service": "ark-backend"},
        ]}
        with self.assertRaisesRegex(ValueError, "Required application writers"):
            schema_release.validate(inventory, ["138_test"])

    def test_previously_stopped_service_is_not_recorded_for_restart(self):
        with patch.object(schema_release, "run", return_value="SERVICE_STOPPED") as run:
            changed = schema_release.control({"kind": "nssm", "host": "office", "service": "CommissionSystem"}, "stop", "nssm")
        self.assertFalse(changed)
        self.assertEqual(run.call_count, 1)

    def test_external_writers_do_not_restart_during_another_migration(self):
        with patch.object(schema_release, "database_lock", side_effect=RuntimeError("locked")), patch.object(schema_release, "control") as control:
            with self.assertRaisesRegex(RuntimeError, "locked"):
                schema_release.resume_external([], {"python": Path("python"), "nssm": "nssm"})
        control.assert_not_called()

    def test_build_digest_ignores_dependency_and_output_directories(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "frontend"
            src.mkdir()
            (src / "source.js").write_text("source")
            deps = src / "node_modules"
            deps.mkdir()
            (deps / "large.js").write_text("ignored")
            with patch.object(publish, "ROOT", root):
                first = publish.input_digest([src])
                (deps / "large.js").write_text("changed ignored")
                self.assertEqual(publish.input_digest([src]), first)
                (src / "source.js").write_text("changed source")
                self.assertNotEqual(publish.input_digest([src]), first)


if __name__ == "__main__":
    unittest.main()
