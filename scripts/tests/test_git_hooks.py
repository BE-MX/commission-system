import importlib.util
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
            errors = HOOKS.identity_errors("pre-commit")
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

    def test_dispatch_delegation_allows_commit_only_from_named_runtime(self):
        run(self.repo, "checkout", "-q", "-b", "codex/x")
        self.stage("a.txt", "ok\n")
        base = {"ARK_AGENT": "codex", "CLAUDECODE": "1"}
        self.assertEqual(self.pre_commit(**base), 1)
        self.assertEqual(self.pre_commit(**base, ARK_AGENT_DELEGATOR="claude"), 0)
        self.assertEqual(self.pre_commit(**base, ARK_AGENT_DELEGATOR="antigravity"), 1)
        # 代理委托只覆盖唯一运行时；多出一个运行时就不认
        self.assertEqual(self.pre_commit(**base, ARK_AGENT_DELEGATOR="claude", ANTIGRAVITY_AGENT="1"), 1)

    def test_undeclared_agent_message_says_how_to_fix(self):
        self.stage("a.txt", "ok\n")
        with patch_env({"CODEX_THREAD_ID": "t"}), mock.patch("sys.stderr") as err:
            self.assertEqual(HOOKS.pre_commit(self.repo), 1)
        text = "".join(call.args[0] for call in err.write.call_args_list)
        self.assertIn("ARK_AGENT=<claude|codex|kimi|accio|antigravity>", text)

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


class ShimTests(RepoCase):
    def test_real_git_commit_runs_hook(self):
        hooks_src = SCRIPT.parents[1] / ".githooks"
        shutil.copytree(hooks_src, self.repo / ".githooks")
        run(self.repo, "config", "core.hooksPath", ".githooks")
        self.write("bad.txt", "trailing \n")
        run(self.repo, "add", "bad.txt")
        blocked = run(self.repo, "commit", "-q", "-m", "bad", env=os.environ.copy())
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ark-hooks", blocked.stderr)
        self.write("bad.txt", "clean\n")
        run(self.repo, "add", "bad.txt")
        passed = run(self.repo, "commit", "-q", "-m", "good", env=os.environ.copy())
        self.assertEqual(passed.returncode, 0, passed.stderr)

    def test_real_git_commit_blocks_undeclared_agent(self):
        shutil.copytree(SCRIPT.parents[1] / ".githooks", self.repo / ".githooks")
        run(self.repo, "config", "core.hooksPath", ".githooks")
        self.write("c.txt", "clean\n")
        run(self.repo, "add", "c.txt")
        env = {**os.environ, "CLAUDECODE": "1"}
        blocked = run(self.repo, "commit", "-q", "-m", "c", env=env)
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ARK_AGENT", blocked.stderr)
        passed = run(self.repo, "commit", "-q", "-m", "c", env={**env, "ARK_AGENT": "claude"})
        self.assertEqual(passed.returncode, 0, passed.stderr)

    def install_shims(self, commit=False):
        shutil.copytree(SCRIPT.parents[1] / ".githooks", self.repo / ".githooks")
        run(self.repo, "config", "core.hooksPath", ".githooks")
        if commit:
            run(self.repo, "add", ".githooks")
            run(self.repo, "commit", "-q", "-m", "hooks", env={**os.environ, "ARK_AGENT": "claude"})

    def test_real_merge_commit_runs_identity_check(self):
        self.install_shims()
        run(self.repo, "checkout", "-q", "-b", "claude/m")
        self.stage("m.txt", "m\n")
        self.assertEqual(run(self.repo, "commit", "-q", "-m", "m",
                             env={**os.environ, "ARK_AGENT": "claude"}).returncode, 0)
        run(self.repo, "checkout", "-q", "main")
        self.stage("n.txt", "n\n")
        self.assertEqual(run(self.repo, "commit", "-q", "-m", "n",
                             env={**os.environ, "ARK_AGENT": "claude"}).returncode, 0)
        agent_env = {**os.environ, "CLAUDECODE": "1"}
        blocked = run(self.repo, "merge", "--no-ff", "-q", "-m", "merge", "claude/m", env=agent_env)
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("pre-merge-commit", blocked.stderr)
        run(self.repo, "merge", "--abort")
        wrong = run(self.repo, "merge", "--no-ff", "-q", "-m", "merge", "claude/m",
                    env={**agent_env, "ARK_AGENT": "codex"})
        self.assertNotEqual(wrong.returncode, 0, wrong.stderr)
        run(self.repo, "merge", "--abort")
        passed = run(self.repo, "merge", "--no-ff", "-q", "-m", "merge", "claude/m",
                     env={**agent_env, "ARK_AGENT": "claude"})
        self.assertEqual(passed.returncode, 0, passed.stderr)

    def test_real_push_blocks_undeclared_agent(self):
        self.install_shims()
        remote = self.root / "remote.git"
        self.assertEqual(run(self.root, "init", "-q", "--bare", str(remote)).returncode, 0)
        run(self.repo, "checkout", "-q", "-b", "claude/p")
        agent_env = {**os.environ, "CLAUDECODE": "1", "ARK_PUSH_APPROVED": "1"}
        blocked = run(self.repo, "push", "-q", str(remote), "claude/p", env=agent_env)
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ARK_AGENT", blocked.stderr)
        passed = run(self.repo, "push", "-q", str(remote), "claude/p", env={**agent_env, "ARK_AGENT": "claude"})
        self.assertEqual(passed.returncode, 0, passed.stderr)

    def test_linked_worktree_runs_main_worktree_script(self):
        self.install_shims(commit=True)
        linked = self.root / "linked"
        self.assertEqual(run(self.repo, "worktree", "add", "-q", "-b", "claude/old", str(linked)).returncode, 0)
        # 旧分支上的门禁脚本：什么都放行
        self.write("scripts/git_hooks.py", "import sys\nsys.exit(0)\n", repo=linked)
        self.stage("w.txt", "w\n", repo=linked)
        agent_env = {**os.environ, "CLAUDECODE": "1"}
        blocked = run(linked, "commit", "-q", "-m", "w", env=agent_env)
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("ARK_AGENT", blocked.stderr)
        # 主目录拿不到脚本时退回当前 worktree，并提示
        (self.repo / "scripts" / "git_hooks.py").rename(self.repo / "scripts" / "moved.py")
        fallback = run(linked, "commit", "-q", "-m", "w", env=agent_env)
        self.assertEqual(fallback.returncode, 0, fallback.stderr)
        self.assertIn("main worktree scripts/git_hooks.py not found", fallback.stderr)

    def test_shim_fails_without_python(self):
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("no sh")
        bin_dir = str(Path(sh).parent)
        if any(Path(bin_dir, name).exists() for name in ("python", "python3", "python.exe", "python3.exe")):
            self.skipTest("python lives next to sh")
        self.install_shims()
        env = {"PATH": bin_dir, "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        result = subprocess.run([sh, ".githooks/pre-commit"], cwd=self.repo, capture_output=True,
                                encoding="utf-8", errors="replace", env=env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("no Python 3.9+", result.stderr)


class InstallTests(RepoCase):
    def config(self, repo=None):
        return run(repo or self.repo, "config", "--get", "core.hooksPath").stdout.strip()

    def test_install_points_every_worktree_at_main_hooks(self):
        linked = self.root / "linked"
        run(self.repo, "worktree", "add", "-q", "-b", "claude/i", str(linked))
        run(self.repo, "config", "core.hooksPath", ".githooks")  # 旧的相对路径无需 --force 即可升级
        with mock.patch("sys.stdout"):
            self.assertEqual(HOOKS.install(linked, force=False), 0)
        expected = (self.repo.resolve() / ".githooks").as_posix()
        self.assertEqual(Path(self.config(linked)).resolve(), Path(expected).resolve())
        self.assertEqual(self.config(linked), self.config())

    def test_install_refuses_foreign_hooks_path_without_force(self):
        run(self.repo, "config", "core.hooksPath", "other-hooks")
        with mock.patch("sys.stdout"):
            self.assertEqual(HOOKS.install(self.repo, force=False), 1)
            self.assertEqual(self.config(), "other-hooks")
            self.assertEqual(HOOKS.install(self.repo, force=True), 0)
        self.assertTrue(self.config().endswith("/.githooks"))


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
