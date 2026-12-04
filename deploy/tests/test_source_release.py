"""Cross-platform source and coordinator preflight tests; no external services."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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
            source, revision, previous, observed = source_release.prepare(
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
                source, revision, previous, _ = source_release.prepare(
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
            source, revision, previous, _ = source_release.prepare(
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

    def test_incomplete_activation_only_allows_rechecking_the_same_candidate(self):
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
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'prior activation'):
                source_release.production_sources(state, None, previous, 'c' * 40, {'static'})
            self.assertEqual(source_release.production_sources(state, None, previous, attempted, {'static'}), {'static': previous})
            with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, 'prior activation'):
                source_release.production_sources(state, None, previous, attempted, {'static'}, include_singapore=True)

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
            source_release.ensure_production_retained(root, git, git('rev-parse', 'HEAD'), {'beijing-backend': production})

    def test_beijing_success_receipt_requires_clean_matching_head(self):
        import remote_backend

        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            revision = 'a' * 40
            marker = state / 'backend-success.json'
            marker.write_text(json.dumps({'revision': revision, 'status': 'updated'}), encoding='utf-8')
            with patch.object(remote_backend, 'STATE', state):
                with patch.object(remote_backend, 'run', side_effect=[revision, '', revision]):
                    self.assertEqual(remote_backend.active_source(), {'status': 'verified', 'revision': revision})
                with patch.object(remote_backend, 'run', side_effect=[revision, ' M managed.txt']):
                    with self.assertRaisesRegex(RuntimeError, 'checkout does not match'):
                        remote_backend.active_source()
                with patch.object(remote_backend, 'run', return_value='b' * 40):
                    with self.assertRaisesRegex(RuntimeError, 'checkout does not match'):
                        remote_backend.active_source()

    def test_real_production_only_fixes_are_blocked_and_equivalent_trees_pass(self):
        root = Path(__file__).resolve().parents[2]

        def git(*args):
            return subprocess.check_output(['git', *args], cwd=root, encoding='utf-8', stderr=subprocess.DEVNULL).strip()

        samples = [
            ('5b2bb2df', 'bc6366b5', '6996311e', 'backend/app/ai/text_snapshot.py'),
            ('4e5dc5aa', 'ee3e3a8c', 'a1bca5ad', 'services/whatsapp-connector/src/manager.js'),
        ]
        for release, old, fixed, path in samples:
            with self.subTest(release=release):
                try:
                    production, missing, equivalent = (git('rev-parse', '--verify', sha + '^{commit}') for sha in (release, old, fixed))
                except subprocess.CalledProcessError:
                    self.skipTest('Full historical release objects are not present in this checkout')
                self.assertNotEqual(production, equivalent)
                receipts = {'office': production, 'beijing-backend': production}
                with self.assertRaisesRegex(source_release.ProductionSourceUnresolved, path):
                    source_release.ensure_production_retained(root, git, missing, receipts)
                source_release.ensure_production_retained(root, git, equivalent, receipts)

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
