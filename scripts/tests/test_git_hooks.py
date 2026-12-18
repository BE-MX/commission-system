import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "git_hooks.py"
SPEC = importlib.util.spec_from_file_location("ark_git_hooks", SCRIPT)
HOOKS = importlib.util.module_from_spec(SPEC)
sys.modules["ark_git_hooks"] = HOOKS
SPEC.loader.exec_module(HOOKS)

ZERO = "0" * 40


def run(repo, *args, env=None, stdin=None):
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, env=env, input=stdin,
        encoding="utf-8", errors="replace",  # 钩子输出 UTF-8 中文；Windows 默认 GBK 解码会让 stderr 变 None
    )


def migration(rev, down):
    down_text = "None" if down is None else repr(down)
    return f"revision: str = {rev!r}\ndown_revision = {down_text}\n"


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.repo = self.root / "repo"
        self.repo.mkdir()
        for args in (
            ("init", "-q", "-b", "main"),
            ("config", "user.email", "t@example.com"),
            ("config", "user.name", "t"),
            ("config", "core.autocrlf", "false"),
        ):
            run(self.repo, *args)
        (self.repo / "scripts").mkdir()
        shutil.copy(SCRIPT, self.repo / "scripts" / "git_hooks.py")
        shutil.copytree(SCRIPT.parents[1] / ".githooks", self.repo / ".githooks")
        self.write("README.md", "x\n")
        self.write(f"{HOOKS.MIGRATION_DIR}/001.py", migration("001", None))
        run(self.repo, "add", ".")
        run(self.repo, "commit", "-q", "-m", "init")
        self.env = patch_env({})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, rel, text, repo=None):
        path = (repo or self.repo) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def stage(self, rel, text, repo=None):
        self.write(rel, text, repo)
        run(repo or self.repo, "add", rel)

    def pre_commit(self, repo=None, **env):
        with patch_env(env):
            return HOOKS.pre_commit(repo or self.repo)


GATE_VARS = ("ARK_AGENT", "ARK_PUSH_APPROVED", "ARK_PUSH_FORCE_APPROVED", "ARK_HOOKS_STRICT", HOOKS.DELEGATOR_VAR)
MARKER_VARS = tuple(var for var, _label in HOOKS.AGENT_MARKERS)


def patch_env(values):
    # 测试本身常在代理会话里跑，先清掉门禁变量与代理特征，默认模拟人工
    clean = {k: v for k, v in os.environ.items() if k not in GATE_VARS + MARKER_VARS}
    clean.update(values)
    return mock.patch.dict(os.environ, clean, clear=True)


class PreCommitTests(RepoCase):
    def test_shared_lock_suite_blocks_without_strict_and_reads_staged_checkout(self):
        for path in (*HOOKS.LOCK_TESTS, HOOKS.LOCK_TEST_HELPER):
            self.stage(path, "# lock regression tests\n")
        self.stage("backend/app/model.py", "staged = True\n")
        self.write("backend/app/model.py", "staged = False\n")
        self.write("backend/.env", "EXAMPLE=ignored\n")
        real_run = subprocess.run

        def run_suite(args, **kwargs):
            if args[:3] != [sys.executable, "-m", "pytest"]:
                return real_run(args, **kwargs)
            backend = kwargs["cwd"]
            self.assertEqual((backend / "app/model.py").read_text(), "staged = True\n")
            self.assertFalse((backend / ".env").exists())
            return subprocess.CompletedProcess(args, 1, b"lock failure", b"")

        with mock.patch.object(HOOKS.subprocess, "run", side_effect=run_suite):
            self.assertEqual(self.pre_commit(), 1)

    def test_shared_lock_suite_cannot_be_removed_from_index(self):
        for path in (*HOOKS.LOCK_TESTS, HOOKS.LOCK_TEST_HELPER):
            self.stage(path, "# lock regression tests\n")
        run(self.repo, "commit", "-q", "-m", "add lock tests").check_returncode()
        run(self.repo, "rm", "--", *HOOKS.LOCK_TESTS, HOOKS.LOCK_TEST_HELPER).check_returncode()
        self.assertEqual(self.pre_commit(), 1)

    def test_older_backend_branch_must_adopt_shared_lock_gate(self):
        run(self.repo, "branch", "codex/before-lock-gate").check_returncode()
        self.stage(HOOKS.LOCK_DEBT, "{}\n")
        run(self.repo, "commit", "-q", "-m", "adopt shared lock gate").check_returncode()
        run(self.repo, "switch", "codex/before-lock-gate").check_returncode()
        self.stage("backend/app/model.py", "value = 1\n")
        self.assertEqual(self.pre_commit(), 1)

    def test_staged_lock_gate_rejects_runtime_debt_growth_and_removal(self):
        for path in (*HOOKS.LOCK_TESTS, HOOKS.LOCK_TEST_HELPER):
            self.stage(path, "# lock regression tests\n")
        scanner = SCRIPT.parent / "check_shared_locks.py"
        self.stage(HOOKS.LOCK_SCANNER, scanner.read_text(encoding="utf-8"))
        self.stage(HOOKS.LOCK_DEBT, "{}\n")
        self.stage("backend/pytest.ini", "[pytest]\naddopts = -p tests.shared_lock_guard\n")
        debt = {"tests/test_fixture.py::test_old": {"scope": "test_fixture", "reason": "已有夹具持锁",
                "calls": {"image|ark_example|exclusive|example:lock+2|example:render+3|PIL.Image.open": {"hits": 1}}}}
        self.stage(HOOKS.LOCK_RUNTIME_DEBT, json.dumps(debt) + "\n")
        run(self.repo, "commit", "-q", "-m", "record runtime lock debt").check_returncode()
        widened = json.dumps(debt).replace('"hits": 1', '"hits": 2')
        self.stage(HOOKS.LOCK_RUNTIME_DEBT, widened + "\n")
        self.assertEqual(self.pre_commit(), 1)
        run(self.repo, "rm", "-f", "--", HOOKS.LOCK_RUNTIME_DEBT).check_returncode()
        self.assertEqual(self.pre_commit(), 1)

    def test_lints_single_staged_design_file_or_baseline(self):
        self.write("scripts/check_conventions.py", "import os\nraise SystemExit(os.getenv('ARK_DESIGN_STAGED') == '1')\n")
        for path in ("DESIGN.md", "scripts/design_contrast_baseline.json"):
            with self.subTest(path=path):
                self.stage(path, "pilot\n")
                self.assertEqual(self.pre_commit(ARK_HOOKS_STRICT="1"), 1)
                run(self.repo, "restore", "--staged", "--", path).check_returncode()

    def test_pinned_hook_can_call_conventions_from_an_older_worktree(self):
        self.write("scripts/check_conventions.py", "import sys\nraise SystemExit(sys.argv[1:] != ['--strict'])\n")
        self.stage("example.py", "value = 42\n")
        self.assertEqual(self.pre_commit(ARK_HOOKS_STRICT="1"), 0)

    def test_human_commit_on_main_in_main_worktree_passes(self):
        self.stage("a.txt", "ok\n")
        self.assertEqual(self.pre_commit(), 0)

    def test_non_owner_agent_blocked_on_main(self):
        self.stage("a.txt", "ok\n")
        self.assertEqual(self.pre_commit(ARK_AGENT="accio"), 1)
        self.assertEqual(self.pre_commit(ARK_AGENT="claude"), 0)

    def test_agent_must_use_own_prefix(self):
        run(self.repo, "checkout", "-q", "-b", "codex/x")
        self.stage("a.txt", "ok\n")
        self.assertEqual(self.pre_commit(ARK_AGENT="accio"), 1)
        self.assertEqual(self.pre_commit(ARK_AGENT="codex"), 0)

    def test_unknown_agent_blocked(self):
        run(self.repo, "checkout", "-q", "-b", "accio/x")
        self.stage("a.txt", "ok\n")
        self.assertEqual(self.pre_commit(ARK_AGENT="robot"), 1)

    def test_undeclared_agent_blocked_for_every_marker(self):
        self.stage("a.txt", "ok\n")
        for var, runtime in HOOKS.AGENT_MARKERS:
            agent = runtime or "kimi"  # 通用特征不指明运行时，任何合法声明都可以
            with self.subTest(var=var):
                run(self.repo, "checkout", "-q", "-B", f"{agent}/x")
                self.assertEqual(self.pre_commit(**{var: "1"}), 1)
                self.assertEqual(self.pre_commit(**{var: "1", "ARK_AGENT": agent}), 0)

    def test_falsy_marker_values_do_not_count(self):
        self.stage("a.txt", "ok\n")
        for value in ("", "0", "false", "FALSE", "no", "off", " "):
            with self.subTest(value=value):
                self.assertEqual(self.pre_commit(AI_AGENT=value), 0)
        self.assertEqual(self.pre_commit(AI_AGENT="claude-code_2-1_agent"), 1)
        self.assertEqual(self.pre_commit(AI_AGENT="1"), 1)

    def test_declared_agent_must_match_runtime(self):
        cases = [
            ({"CODEX_THREAD_ID": "t"}, "claude"),
            ({"CODEX_CI": "1"}, "antigravity"),
            ({"ANTIGRAVITY_AGENT": "1"}, "codex"),
            ({"CLAUDECODE": "1"}, "codex"),
            ({"CLAUDECODE": "1", "ORCA_AGENT_SESSION_ID": "s"}, "kimi"),
            ({"OPENCODE_SESSION_ID": "s"}, "claude"),
        ]
        self.stage("a.txt", "ok\n")
        for markers, declared in cases:
            with self.subTest(markers=markers, declared=declared):
                run(self.repo, "checkout", "-q", "-B", f"{declared}/x")
                self.assertEqual(self.pre_commit(ARK_AGENT=declared, **markers), 1)

    def test_mismatch_message_names_runtime(self):
        run(self.repo, "checkout", "-q", "-b", "claude/x")
        self.stage("a.txt", "ok\n")
        with patch_env({"ARK_AGENT": "claude", "CODEX_THREAD_ID": "t"}):
            errors = HOOKS.identity_errors("pre-commit", self.repo)
        self.assertEqual(len(errors), 1)
        self.assertIn("ARK_AGENT=claude", errors[0])
        self.assertIn("设为 codex", errors[0])

    def test_nested_runtimes_accept_any_detected_one(self):
        # Orca 里的 Claude 起了 Codex：两组特征都在，分不出内外层，声明须是其中之一
        nested = {"CLAUDECODE": "1", "CODEX_THREAD_ID": "t", "ORCA_AGENT_SESSION_ID": "s"}
        self.stage("a.txt", "ok\n")
        for agent, expected in (("codex", 0), ("claude", 0), ("antigravity", 1), ("kimi", 1)):
            with self.subTest(agent=agent):
                run(self.repo, "checkout", "-q", "-B", f"{agent}/x")
                self.assertEqual(self.pre_commit(ARK_AGENT=agent, **nested), expected)

    def test_generic_markers_only_accept_any_declared_agent(self):
        self.stage("a.txt", "ok\n")
        for agent in ("kimi", "accio"):
            run(self.repo, "checkout", "-q", "-B", f"{agent}/x")
            self.assertEqual(self.pre_commit(ARK_AGENT=agent, ORCA_AGENT_SESSION_ID="s", AI_AGENT="x"), 0)

    def test_undeclared_agent_message_says_how_to_fix(self):
        self.stage("a.txt", "ok\n")
        with patch_env({"CODEX_THREAD_ID": "t"}), mock.patch("sys.stderr") as err:
            self.assertEqual(HOOKS.pre_commit(self.repo), 1)
        text = "".join(call.args[0] for call in err.write.call_args_list)
        self.assertIn("ARK_AGENT=<claude|codex|kimi|accio|antigravity|opencode>", text)

    def test_orca_terminal_without_agent_session_counts_as_human(self):
        self.stage("a.txt", "ok\n")
        self.assertEqual(self.pre_commit(ORCA_APP_VERSION="1.0", ORCA_TERMINAL_HANDLE="h"), 0)
        self.assertEqual(self.pre_commit(CLAUDECODE=""), 0)

    def test_antigravity_prefix(self):
        run(self.repo, "checkout", "-q", "-b", "antigravity/x")
        self.stage("a.txt", "ok\n")
        self.assertEqual(self.pre_commit(ARK_AGENT="antigravity"), 0)
        self.assertEqual(self.pre_commit(ARK_AGENT="codex"), 1)
        run(self.repo, "checkout", "-q", "-b", "codex/y")
        self.assertEqual(self.pre_commit(ARK_AGENT="antigravity"), 1)
        run(self.repo, "checkout", "-q", "main")
        self.assertEqual(self.pre_commit(ARK_AGENT="antigravity"), 1)

    def test_opencode_prefix(self):
        run(self.repo, "checkout", "-q", "-b", "opencode/x")
        self.stage("a.txt", "ok\n")
        self.assertEqual(self.pre_commit(ARK_AGENT="opencode"), 0)
        self.assertEqual(self.pre_commit(ARK_AGENT="opencode", OPENCODE_SESSION_ID="s"), 0)
        self.assertEqual(self.pre_commit(OPENCODE_SESSION_ID="s"), 1)
        self.assertEqual(self.pre_commit(ARK_AGENT="antigravity"), 1)
        run(self.repo, "checkout", "-q", "-b", "codex/z")
        self.assertEqual(self.pre_commit(ARK_AGENT="opencode"), 1)
        run(self.repo, "checkout", "-q", "main")
        self.assertEqual(self.pre_commit(ARK_AGENT="opencode"), 1)

    def test_main_blocked_in_linked_worktree(self):
        run(self.repo, "checkout", "-q", "-b", "accio/side")
        linked = self.root / "linked"
        self.assertEqual(run(self.repo, "worktree", "add", "-q", str(linked), "main").returncode, 0)
        self.stage("a.txt", "ok\n", repo=linked)
        self.assertEqual(self.pre_commit(repo=linked), 1)

    def test_whitespace_errors_blocked(self):
        self.stage("a.txt", "trailing \n")
        self.assertEqual(self.pre_commit(), 1)

    def test_secret_file_blocked_but_example_allowed(self):
        self.stage("backend/.env", "K=v\n")
        self.assertEqual(self.pre_commit(), 1)
        run(self.repo, "rm", "-q", "--cached", "backend/.env")
        self.stage("backend/.env.example", "K=\n")
        self.assertEqual(self.pre_commit(), 0)

    def test_private_key_content_blocked(self):
        # Split so this test file does not trip the private-key gate itself.
        self.stage("conf/k.txt", "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nabc\n")
        self.assertEqual(self.pre_commit(), 1)

    def test_second_alembic_head_blocked(self):
        self.stage(f"{HOOKS.MIGRATION_DIR}/002.py", migration("002", "001"))
        self.assertEqual(self.pre_commit(), 0)
        self.stage(f"{HOOKS.MIGRATION_DIR}/003.py", migration("003", "001"))
        self.assertEqual(self.pre_commit(), 1)

    def test_merge_migration_with_tuple_down_revision_passes(self):
        self.stage(f"{HOOKS.MIGRATION_DIR}/002.py", migration("002", "001"))
        self.stage(f"{HOOKS.MIGRATION_DIR}/003.py", migration("003", "001"))
        self.stage(f"{HOOKS.MIGRATION_DIR}/004.py", "revision = '004'\ndown_revision = ('002', '003')\n")
        self.assertEqual(self.pre_commit(), 0)

    def test_duplicate_revision_blocked(self):
        self.stage(f"{HOOKS.MIGRATION_DIR}/001_copy.py", migration("001", None))
        self.assertEqual(self.pre_commit(), 1)


class PrePushTests(RepoCase):
    def setUp(self):
        super().setUp()
        self.base = run(self.repo, "rev-parse", "HEAD").stdout.strip()
        self.stage("b.txt", "y\n")
        run(self.repo, "commit", "-q", "-m", "next")
        self.tip = run(self.repo, "rev-parse", "HEAD").stdout.strip()

    def push(self, ref, local, remote, **env):
        with patch_env(env):
            return HOOKS.check_push(self.repo, HOOKS.agent_name(), [("refs/heads/x", local, ref, remote)])

    def test_human_fast_forward_allowed(self):
        self.assertEqual(self.push("refs/heads/main", self.tip, self.base), [])

    def test_agent_push_requires_approval(self):
        self.assertTrue(self.push("refs/heads/accio/x", self.tip, ZERO, ARK_AGENT="accio"))
        self.assertEqual(
            self.push("refs/heads/accio/x", self.tip, ZERO, ARK_AGENT="accio", ARK_PUSH_APPROVED="1"), [])

    def test_agent_cannot_push_other_prefix(self):
        errors = self.push("refs/heads/codex/x", self.tip, ZERO, ARK_AGENT="accio", ARK_PUSH_APPROVED="1")
        self.assertTrue(any("codex" in e for e in errors))

    def test_main_rewrite_and_delete_need_force_approval(self):
        self.assertTrue(self.push("refs/heads/main", self.base, self.tip))
        self.assertTrue(self.push("refs/heads/main", ZERO, self.tip))
        self.assertEqual(self.push("refs/heads/main", self.base, self.tip, ARK_PUSH_FORCE_APPROVED="1"), [])

    def test_undeclared_agent_push_blocked_even_with_approval(self):
        for var, runtime in HOOKS.AGENT_MARKERS:
            agent = runtime or "kimi"
            ref = f"refs/heads/{agent}/x"
            with self.subTest(var=var):
                errors = self.push(ref, self.tip, self.base, **{var: "1"})
                self.assertTrue(any("ARK_AGENT" in e and "ARK_PUSH_APPROVED=1" in e for e in errors), errors)
                self.assertTrue(self.push(ref, self.tip, self.base, ARK_PUSH_APPROVED="1", **{var: "1"}))
                self.assertEqual(self.push(
                    ref, self.tip, self.base, ARK_AGENT=agent, ARK_PUSH_APPROVED="1", **{var: "1"}), [])

    def test_push_runtime_mismatch_blocked_even_with_approval(self):
        errors = self.push("refs/heads/claude/x", self.tip, ZERO,
                           ARK_AGENT="claude", ARK_PUSH_APPROVED="1", CODEX_THREAD_ID="t")
        self.assertTrue(any("运行时不符" in e for e in errors), errors)
        nested = {"CLAUDECODE": "1", "CODEX_THREAD_ID": "t"}
        self.assertEqual(self.push("refs/heads/codex/x", self.tip, ZERO,
                                   ARK_AGENT="codex", ARK_PUSH_APPROVED="1", **nested), [])
        self.assertTrue(self.push("refs/heads/kimi/x", self.tip, ZERO,
                                  ARK_AGENT="kimi", ARK_PUSH_APPROVED="1", **nested))

    def test_delegation_never_covers_push(self):
        errors = self.push("refs/heads/codex/x", self.tip, ZERO, ARK_AGENT="codex", ARK_PUSH_APPROVED="1",
                           CLAUDECODE="1", ARK_AGENT_DELEGATOR="claude")
        self.assertTrue(any("运行时不符" in e for e in errors), errors)

    def test_falsy_ai_agent_push_counts_as_human(self):
        self.assertEqual(self.push("refs/heads/main", self.tip, self.base, AI_AGENT="false"), [])
        self.assertTrue(self.push("refs/heads/main", self.tip, self.base, AI_AGENT="codex"))

    def test_human_push_in_orca_terminal_allowed(self):
        self.assertEqual(self.push("refs/heads/main", self.tip, self.base, ORCA_APP_VERSION="1.0"), [])

    def test_unknown_agent_push_blocked(self):
        self.assertTrue(self.push("refs/heads/robot/x", self.tip, ZERO, ARK_AGENT="robot", ARK_PUSH_APPROVED="1"))

    def test_antigravity_push_rules(self):
        self.assertTrue(self.push("refs/heads/antigravity/x", self.tip, ZERO, ARK_AGENT="antigravity"))
        self.assertEqual(self.push(
            "refs/heads/antigravity/x", self.tip, ZERO, ARK_AGENT="antigravity", ARK_PUSH_APPROVED="1"), [])
        errors = self.push("refs/heads/claude/x", self.tip, ZERO, ARK_AGENT="antigravity", ARK_PUSH_APPROVED="1")
        self.assertTrue(any("claude" in e for e in errors))
        errors = self.push("refs/heads/antigravity/x", self.tip, ZERO, ARK_AGENT="codex", ARK_PUSH_APPROVED="1")
        self.assertTrue(any("antigravity" in e for e in errors))

    def test_human_may_rewrite_feature_branch(self):
        self.assertEqual(self.push("refs/heads/feature", self.base, self.tip), [])

    def test_parse_push_lines(self):
        line = f"refs/heads/a {self.tip} refs/heads/a {ZERO}\n"
        self.assertEqual(HOOKS.parse_push_lines(line), [("refs/heads/a", self.tip, "refs/heads/a", ZERO)])


class PinnedCase(RepoCase):
    def install(self, repo=None):
        with mock.patch("sys.stdout"):
            self.assertEqual(HOOKS.install(repo or self.repo, force=False), 0)
        return HOOKS.pin_dir(self.repo)

    def git_env(self, **extra):
        return {**os.environ, **extra}

    def commit_as_claude(self, repo, message):
        result = run(repo, "commit", "-q", "-m", message, env=self.git_env(ARK_AGENT="claude"))
        self.assertEqual(result.returncode, 0, result.stderr)


class AiPresetHookTests(PinnedCase):
    test_dir = "backend/tests/contracts"
    application_file = "backend/app/example.py"
    case_file = f"{test_dir}/test_ai_preset_contract.py"

    def install_contract(self):
        self.stage(self.case_file, '''
from pathlib import Path
import os
import unittest

class Contract(unittest.TestCase):
    def test_staged_application(self):
        self.assertEqual(Path("app/example.py").read_text().splitlines()[0], "good")
        self.assertFalse(Path(".env").exists())
        self.assertNotIn("ARK_FIXTURE_PRODUCTION_SECRET", os.environ)
''')
        for name in ("ai_preset_samples.py", "ai_preset_references.py"):
            self.stage(f"{self.test_dir}/{name}", "# fixture\n")
        self.stage(self.application_file, "good\n")
        self.commit_as_claude(self.repo, "Add contract fixture")

    def test_commit_uses_the_index_and_blocks_contract_failure(self):
        self.install_contract()
        self.install()
        self.write("backend/.env", "# ignored by the staged checkout\n")
        env = self.git_env(ARK_FIXTURE_PRODUCTION_SECRET="fixture")
        self.stage(self.application_file, "bad\n")
        self.write(self.application_file, "good\n")
        blocked = run(self.repo, "commit", "-m", "bad index", env=env)
        self.assertEqual(blocked.returncode, 1, blocked.stderr)
        self.assertIn("暂存版本的 AI 预设契约失败", blocked.stderr)
        self.stage(self.application_file, "good\n# valid staged change\n")
        self.write(self.application_file, "bad\n")
        passed = run(self.repo, "commit", "-m", "good index", env=env)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertIn("AI 预设契约通过", passed.stdout + passed.stderr)

    def test_contract_cannot_be_removed_from_an_adopted_branch(self):
        self.install_contract()
        run(self.repo, "rm", "-r", self.test_dir).check_returncode()
        errors = HOOKS.check_ai_preset_contract(self.repo)
        self.assertEqual(len(errors), 1)
        self.assertIn("缺少暂存文件", errors[0])
        self.assertIn("ai_preset_references.py", errors[0])

    def test_unrelated_commit_skips_the_contract(self):
        self.install_contract()
        self.stage("README.md", "documentation\n")
        with mock.patch.object(HOOKS.subprocess, "run", wraps=subprocess.run) as calls:
            self.assertEqual(HOOKS.check_ai_preset_contract(self.repo), [])
        self.assertEqual(calls.call_count, 1)
        self.assertEqual(calls.call_args.args[0][0], "git")

    def test_older_branch_without_a_contract_can_commit(self):
        self.install()
        self.stage(self.application_file, "legacy\n")
        result = run(self.repo, "commit", "-m", "legacy backend", env=self.git_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("AI 预设契约", result.stdout + result.stderr)

    def test_merge_commit_cannot_introduce_a_contract_failure(self):
        self.install_contract()
        run(self.repo, "checkout", "-b", "claude/topic").check_returncode()
        self.stage(self.application_file, "bad\n")
        self.commit_as_claude(self.repo, "Create a pre-install topic")
        run(self.repo, "checkout", "main").check_returncode()
        self.install()
        result = run(self.repo, "merge", "--no-ff", "-m", "merge bad topic", "claude/topic", env=self.git_env())
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("pre-merge-commit", result.stderr)
        self.assertIn("暂存版本的 AI 预设契约失败", result.stderr)


class ShimTests(PinnedCase):
    def test_real_git_commit_runs_hook(self):
        self.install()
        self.stage("bad.txt", "trailing \n")
        blocked = run(self.repo, "commit", "-q", "-m", "bad", env=self.git_env())
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ark-hooks", blocked.stderr)
        self.stage("bad.txt", "clean\n")
        passed = run(self.repo, "commit", "-q", "-m", "good", env=self.git_env())
        self.assertEqual(passed.returncode, 0, passed.stderr)

    def test_real_git_commit_blocks_undeclared_agent(self):
        self.install()
        self.stage("c.txt", "clean\n")
        blocked = run(self.repo, "commit", "-q", "-m", "c", env=self.git_env(CLAUDECODE="1"))
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ARK_AGENT", blocked.stderr)
        passed = run(self.repo, "commit", "-q", "-m", "c", env=self.git_env(CLAUDECODE="1", ARK_AGENT="claude"))
        self.assertEqual(passed.returncode, 0, passed.stderr)

    def test_real_merge_commit_runs_identity_check(self):
        self.install()
        run(self.repo, "checkout", "-q", "-b", "claude/m")
        self.stage("m.txt", "m\n")
        self.commit_as_claude(self.repo, "m")
        run(self.repo, "checkout", "-q", "main")
        self.stage("n.txt", "n\n")
        self.commit_as_claude(self.repo, "n")
        blocked = run(self.repo, "merge", "--no-ff", "-q", "-m", "merge", "claude/m", env=self.git_env(CLAUDECODE="1"))
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("pre-merge-commit", blocked.stderr)
        run(self.repo, "merge", "--abort")
        wrong = run(self.repo, "merge", "--no-ff", "-q", "-m", "merge", "claude/m",
                    env=self.git_env(CLAUDECODE="1", ARK_AGENT="codex"))
        self.assertNotEqual(wrong.returncode, 0, wrong.stderr)
        run(self.repo, "merge", "--abort")
        passed = run(self.repo, "merge", "--no-ff", "-q", "-m", "merge", "claude/m",
                     env=self.git_env(CLAUDECODE="1", ARK_AGENT="claude"))
        self.assertEqual(passed.returncode, 0, passed.stderr)

    def test_real_push_blocks_undeclared_agent(self):
        self.install()
        remote = self.root / "remote.git"
        self.assertEqual(run(self.root, "init", "-q", "--bare", str(remote)).returncode, 0)
        run(self.repo, "checkout", "-q", "-b", "claude/p")
        agent_env = self.git_env(CLAUDECODE="1", ARK_PUSH_APPROVED="1")
        blocked = run(self.repo, "push", "-q", str(remote), "claude/p", env=agent_env)
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ARK_AGENT", blocked.stderr)
        passed = run(self.repo, "push", "-q", str(remote), "claude/p", env={**agent_env, "ARK_AGENT": "claude"})
        self.assertEqual(passed.returncode, 0, passed.stderr)

    def plant_permissive_gate(self, repo):
        """旧分支上的门禁：脚本与垫片都什么都放行。"""
        self.write("scripts/git_hooks.py", "import sys\nsys.exit(0)\n", repo=repo)
        for name in HOOKS.HOOK_NAMES:
            self.write(f".githooks/{name}", "#!/bin/sh\nexit 0\n", repo=repo)

    def test_main_worktree_on_old_branch_or_detached_keeps_pinned_gate(self):
        self.install()
        run(self.repo, "checkout", "-q", "-b", "claude/old")
        self.plant_permissive_gate(self.repo)
        run(self.repo, "add", ".")
        self.commit_as_claude(self.repo, "old gate")
        self.stage("x.txt", "x\n")
        blocked = run(self.repo, "commit", "-q", "-m", "x", env=self.git_env(CLAUDECODE="1"))
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ARK_AGENT", blocked.stderr)
        run(self.repo, "checkout", "-q", "--detach", "main")
        self.stage("y.txt", "y\n")
        blocked = run(self.repo, "commit", "-q", "-m", "y", env=self.git_env(CLAUDECODE="1"))
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)

    def test_linked_worktree_with_old_gate_uses_pinned_gate(self):
        self.install()
        linked = self.root / "linked"
        self.assertEqual(run(self.repo, "worktree", "add", "-q", "-b", "claude/old", str(linked)).returncode, 0)
        self.plant_permissive_gate(linked)
        self.stage("w.txt", "w\n", repo=linked)
        blocked = run(linked, "commit", "-q", "-m", "w", env=self.git_env(CLAUDECODE="1"))
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ARK_AGENT", blocked.stderr)

    def test_missing_pinned_files_block_with_install_hint(self):
        for missing in ("git_hooks.py", "manifest.json"):
            with self.subTest(missing=missing):
                pinned = self.install()
                (pinned / missing).unlink()
                self.stage("z.txt", f"{missing}\n")
                blocked = run(self.repo, "commit", "-q", "-m", "z", env=self.git_env())
                self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
                self.assertIn("install", blocked.stderr)

    def test_tampered_pinned_script_blocks(self):
        pinned = self.install()
        with open(pinned / "git_hooks.py", "a", encoding="utf-8") as fh:
            fh.write("\n# tampered\n")
        self.stage("t.txt", "t\n")
        blocked = run(self.repo, "commit", "-q", "-m", "t", env=self.git_env(ARK_AGENT="claude"))
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("已被改动", blocked.stderr)

    # ---- 固定标记 ark.hooksPinned：无标记跑主目录脚本并提示；有标记只跑固定那份

    def use_checkout_shims(self):
        run(self.repo, "config", "core.hooksPath", ".githooks")  # 从未 install 时的状态

    def test_marker_absent_runs_main_worktree_script_with_warning(self):
        self.use_checkout_shims()
        self.stage("h.txt", "h\n")
        human = run(self.repo, "commit", "-q", "-m", "h", env=self.git_env())
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("gate is not pinned", human.stderr)
        linked = self.root / "linked"
        self.assertEqual(run(self.repo, "worktree", "add", "-q", "-b", "claude/old", str(linked)).returncode, 0)
        self.plant_permissive_gate(linked)  # 链接 worktree 自己的脚本放行一切，也不该被用到
        self.write(".githooks/pre-commit", (SCRIPT.parents[1] / ".githooks" / "pre-commit").read_text(encoding="utf-8"),
                   repo=linked)
        self.stage("a.txt", "a\n", repo=linked)
        blocked = run(linked, "commit", "-q", "-m", "a", env=self.git_env(CLAUDECODE="1"))
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ARK_AGENT", blocked.stderr)
        self.assertIn("gate is not pinned", blocked.stderr)

    def test_marker_absent_and_main_script_missing_blocks(self):
        self.use_checkout_shims()
        (self.repo / "scripts" / "git_hooks.py").rename(self.repo / "scripts" / "moved.py")
        self.stage("m.txt", "m\n")
        blocked = run(self.repo, "commit", "-q", "-m", "m", env=self.git_env())
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("was not found", blocked.stderr)

    def test_marker_present_but_copy_missing_blocks(self):
        self.use_checkout_shims()
        run(self.repo, "config", HOOKS.PIN_MARKER, "true")  # 标记在、固定副本不在（含垫片仍在检出目录的情况）
        self.stage("p.txt", "p\n")
        blocked = run(self.repo, "commit", "-q", "-m", "p", env=self.git_env(ARK_AGENT="claude"))
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("marked as pinned", blocked.stderr)

    def test_marker_present_and_copy_present_runs_pinned_copy(self):
        self.install()
        self.assertEqual(run(self.repo, "config", "--get", HOOKS.PIN_MARKER).stdout.strip(), "true")
        self.write("scripts/git_hooks.py", "import sys\nsys.exit(0)\n")  # 主目录检出的脚本被换成放行版
        self.stage("q.txt", "q\n")
        blocked = run(self.repo, "commit", "-q", "-m", "q", env=self.git_env(CLAUDECODE="1"))
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ARK_AGENT", blocked.stderr)
        self.assertNotIn("not pinned", blocked.stderr)
        passed = run(self.repo, "commit", "-q", "-m", "q", env=self.git_env(CLAUDECODE="1", ARK_AGENT="claude"))
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertNotIn("not pinned", passed.stderr)

    def test_uninstall_clears_marker(self):
        self.install()
        with mock.patch("sys.stdout"):
            HOOKS.uninstall(self.repo)
        self.assertEqual(run(self.repo, "config", "--get", HOOKS.PIN_MARKER).stdout.strip(), "")

    def sh_only_path(self):
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("no sh")
        git_exe = shutil.which("git")
        dirs = [Path(sh).parent] + ([Path(git_exe).parent] if git_exe else [])  # 垫片要用 git 读标记
        names = ("python", "python3", "python.exe", "python3.exe", "py.exe")
        if any((d / name).exists() for d in dirs for name in names):
            self.skipTest("python lives next to sh or git")
        return sh, dirs

    def run_pinned_shim(self, sh, path_dirs):
        pinned = self.install()
        env = {"PATH": os.pathsep.join(str(d) for d in path_dirs), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        return subprocess.run([sh, str(pinned / "pre-commit")], cwd=self.repo, capture_output=True,
                              encoding="utf-8", errors="replace", env=env)

    def test_shim_fails_without_python(self):
        sh, dirs = self.sh_only_path()
        result = self.run_pinned_shim(sh, dirs)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("no Python 3.10+", result.stderr)

    def test_shim_rejects_old_python(self):
        sh, dirs = self.sh_only_path()
        fake = self.root / "fakebin"
        fake.mkdir()
        (fake / "python3").write_text("#!/bin/sh\nprintf '3 9'\n", encoding="utf-8", newline="\n")
        (fake / "python3").chmod(0o755)
        result = self.run_pinned_shim(sh, [fake, *dirs])
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("needs Python 3.10+, found only python3 3.9", result.stderr)

    def test_script_rejects_old_python(self):
        code = ("import runpy, sys; sys.version_info = (3, 9, 0, 'final', 0); "
                f"runpy.run_path({str(SCRIPT)!r}, run_name='__main__')")
        result = subprocess.run([sys.executable, "-c", code, "pre-commit"], cwd=self.repo, capture_output=True,
                                encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Python 3.10+", result.stderr)


class InstallTests(PinnedCase):
    def config(self, repo=None):
        return run(repo or self.repo, "config", "--get", "core.hooksPath").stdout.strip()

    def test_install_pins_main_copy_for_every_worktree(self):
        linked = self.root / "linked"
        run(self.repo, "worktree", "add", "-q", "-b", "claude/i", str(linked))
        self.write("scripts/git_hooks.py", "import sys\nsys.exit(0)\n", repo=linked)  # 未提交的本地改动不进固定版本
        run(self.repo, "config", "core.hooksPath", ".githooks")  # 旧的相对路径无需 --force 即可升级
        pinned = self.install(repo=linked)
        self.assertTrue(HOOKS.same_path(Path(self.config(linked)), pinned))
        self.assertEqual(self.config(linked), self.config())
        self.assertEqual((pinned / "git_hooks.py").read_bytes(), SCRIPT.read_bytes())
        manifest = json.loads((pinned / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["source_commit"], run(self.repo, "rev-parse", "main").stdout.strip())
        ok, lines = HOOKS.pinned_status(linked)
        self.assertTrue(ok, lines)

    def test_install_refuses_foreign_hooks_path_without_force(self):
        run(self.repo, "config", "core.hooksPath", "other-hooks")
        with mock.patch("sys.stdout"):
            self.assertEqual(HOOKS.install(self.repo, force=False), 1)
            self.assertEqual(self.config(), "other-hooks")
            self.assertEqual(HOOKS.install(self.repo, force=True), 0)
        self.assertTrue(self.config().endswith("/ark-hooks"))

    def test_install_fails_when_main_lacks_gate(self):
        run(self.repo, "rm", "-q", "scripts/git_hooks.py")
        self.commit_as_claude(self.repo, "drop gate")
        with mock.patch("sys.stdout"):
            self.assertEqual(HOOKS.install(self.repo, force=False), 1)
        self.assertEqual(self.config(), "")

    def test_status_and_sweep_flag_drift_from_main(self):
        self.install()
        self.assertTrue(HOOKS.pinned_status(self.repo)[0])
        with open(self.repo / "scripts" / "git_hooks.py", "ab") as fh:
            fh.write(b"# newer gate on main\n")
        run(self.repo, "add", "scripts/git_hooks.py")
        self.commit_as_claude(self.repo, "newer gate")
        ok, lines = HOOKS.pinned_status(self.repo)
        self.assertFalse(ok)
        self.assertTrue(any("不一致" in line for line in lines), lines)
        sweep = load_git_sweep()
        self.assertIn("不一致", sweep.collect_gate_warning(self.repo))
        self.install()
        self.assertTrue(HOOKS.pinned_status(self.repo)[0])
        self.assertEqual(sweep.collect_gate_warning(self.repo), "")

    def test_status_flags_unpinned_and_tampered(self):
        ok, lines = HOOKS.pinned_status(self.repo)
        self.assertFalse(ok)
        pinned = self.install()
        (pinned / "pre-push").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        ok, lines = HOOKS.pinned_status(self.repo)
        self.assertFalse(ok)
        self.assertTrue(any("pre-push" in line for line in lines), lines)


def load_git_sweep():
    spec = importlib.util.spec_from_file_location("ark_git_sweep", SCRIPT.parent / "git_sweep.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["ark_git_sweep"] = module  # dataclass 需要能从 sys.modules 找到模块
    spec.loader.exec_module(module)
    return module


class DelegationTests(PinnedCase):
    """agent-dispatch 代提交例外：只认 Claude 在 <repo>-codex-<topic> worktree 的 codex/ 分支上的普通提交。"""

    ENV = {"CLAUDECODE": "1", "ARK_AGENT": "codex", "ARK_AGENT_DELEGATOR": "claude"}

    def worktree(self, name, branch, parent=None):
        path = (parent or self.root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        self.assertEqual(run(self.repo, "worktree", "add", "-q", "-b", branch, str(path)).returncode, 0)
        self.stage("d.txt", "d\n", repo=path)
        return path

    def identity(self, repo, stage="pre-commit", **env):
        with patch_env({**self.ENV, **env}):
            return HOOKS.identity_errors(stage, repo)

    def test_pipeline_commit_allowed(self):
        wt = self.worktree("repo-codex-x", "codex/x")
        self.assertEqual(self.identity(wt), [])
        self.assertEqual(self.pre_commit(repo=wt, **self.ENV), 0)

    def test_real_pipeline_commit_through_pinned_gate(self):
        self.install()
        wt = self.worktree("repo-codex-real", "codex/real")
        result = run(wt, "commit", "-q", "-m", "dispatch", env=self.git_env(**self.ENV))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_forged_delegation_blocked_in_merge_and_push(self):
        wt = self.worktree("repo-codex-x", "codex/x")
        self.assertTrue(self.identity(wt, stage="pre-merge-commit"))
        self.assertTrue(self.identity(wt, stage="pre-push"))
        with patch_env({**self.ENV, "ARK_PUSH_APPROVED": "1"}):
            errors = HOOKS.check_push(wt, "codex", [("refs/heads/codex/x", ZERO, "refs/heads/codex/x", ZERO)])
        self.assertTrue(any("运行时不符" in e for e in errors), errors)
        with patch_env(self.ENV), mock.patch("sys.stderr"):
            self.assertEqual(HOOKS.pre_merge_commit(wt), 1)

    def test_forged_delegation_blocked_during_conflicted_merge(self):
        wt = self.worktree("repo-codex-x", "codex/x")
        merge_head = run(wt, "rev-parse", "--git-path", "MERGE_HEAD").stdout.strip()
        (wt / merge_head).write_text(run(wt, "rev-parse", "HEAD").stdout, encoding="utf-8")
        self.assertTrue(self.identity(wt))

    def test_forged_delegation_blocked_off_codex_branch(self):
        wt = self.worktree("repo-codex-x", "claude/x")
        self.assertTrue(self.identity(wt))

    def test_forged_delegation_blocked_outside_pipeline_worktree(self):
        for wt in (
            self.worktree("elsewhere", "codex/a"),
            self.worktree("other-codex-b", "codex/b"),
            self.worktree("repo-codex-", "codex/c"),
            self.worktree("repo-codex-d", "codex/d", parent=self.root / "nested"),
        ):
            with self.subTest(worktree=wt.name):
                self.assertTrue(self.identity(wt))

    def test_forged_delegation_blocked_in_main_worktree(self):
        run(self.repo, "checkout", "-q", "-b", "codex/m")
        self.stage("d.txt", "d\n")
        self.assertTrue(self.identity(self.repo))

    def test_delegation_needs_exactly_claude_and_codex(self):
        wt = self.worktree("repo-codex-x", "codex/x")
        self.assertTrue(self.identity(wt, ARK_AGENT_DELEGATOR=""))
        self.assertTrue(self.identity(wt, ARK_AGENT_DELEGATOR="antigravity"))
        self.assertTrue(self.identity(wt, ANTIGRAVITY_AGENT="1"))
        self.assertTrue(self.identity(wt, CLAUDECODE="", ANTIGRAVITY_AGENT="1"))
        self.assertTrue(self.identity(wt, ARK_AGENT="kimi"))


class PreMergeCommitTests(RepoCase):
    def merge_check(self, repo=None, **env):
        with patch_env(env), mock.patch("sys.stderr"):
            return HOOKS.pre_merge_commit(repo or self.repo)

    def test_identity_and_branch_checked(self):
        self.assertEqual(self.merge_check(), 0)
        self.assertEqual(self.merge_check(CLAUDECODE="1"), 1)
        self.assertEqual(self.merge_check(CLAUDECODE="1", ARK_AGENT="claude"), 0)
        self.assertEqual(self.merge_check(CODEX_THREAD_ID="t", ARK_AGENT="codex"), 1)  # main 只归 claude
        self.assertEqual(self.merge_check(CODEX_THREAD_ID="t", ARK_AGENT="claude"), 1)  # 运行时不符

    def test_main_merge_blocked_in_linked_worktree(self):
        run(self.repo, "checkout", "-q", "-b", "claude/side")
        linked = self.root / "linked"
        run(self.repo, "worktree", "add", "-q", str(linked), "main")
        self.assertEqual(self.merge_check(repo=linked, ARK_AGENT="claude", CLAUDECODE="1"), 1)


if __name__ == "__main__":
    unittest.main()
