import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import check_design as design
from scripts import check_conventions as conventions


PAIR = "components.button-disabled"
BASELINE = {PAIR: 2.31}


class ConventionsEntryTests(unittest.TestCase):
    def test_hook_environment_selects_staged_design(self):
        with (
            patch.dict(os.environ, {"ARK_DESIGN_STAGED": "1"}),
            patch.object(sys, "argv", ["check_conventions.py", "--strict"]),
            patch.object(conventions, "check_design", return_value=True) as check_design,
            patch.object(conventions.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)),
            patch.object(conventions, "check", return_value=[]),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(conventions.main(), 0)
        check_design.assert_called_once_with(conventions.REPO, "HEAD", staged=True)


def contrast(path, ratio):
    return {"severity": "warning", "rule": "contrast-ratio", "path": path,
            "message": f"has contrast ratio {ratio}:1"}


class DesignTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.cli = self.repo / "frontend/node_modules/@google/design.md/dist/index.js"
        self.cli.parent.mkdir(parents=True)
        self.cli.touch()
        (self.repo / "DESIGN.md").write_text("worktree design", encoding="utf-8")
        path = self.repo / design.BASELINE
        path.parent.mkdir()
        path.write_text(json.dumps(BASELINE), encoding="utf-8")
        self.output = io.StringIO()
        patches = ExitStack()
        self.addCleanup(patches.close)
        self.node = patches.enter_context(patch.object(design.shutil, "which", return_value="/local/node"))
        self.process = patches.enter_context(patch.object(design.subprocess, "run"))
        self.git = patches.enter_context(patch.object(design, "git", side_effect=self.git_response))
        patches.enter_context(redirect_stdout(self.output))

    def git_response(self, repo, command, *args):
        if command == "rev-parse":
            return "a" * 40 + "\n"
        if command == "ls-tree":
            return design.BASELINE
        if args == (":DESIGN.md",):
            return "staged design"
        return json.dumps(BASELINE)

    def lint(self, *findings, exit_code=0, expected_document="worktree design"):
        def run(command, **kwargs):
            self.assertEqual(command[0], "/local/node")
            self.assertLessEqual(kwargs["timeout"], 5)
            if command[1] == "--version":
                return subprocess.CompletedProcess(command, 0, "v20.0.0\n", "")
            self.assertEqual(command[1:4], [str(self.cli), "lint", "--format=json"])
            self.assertEqual(Path(command[4]).read_text(encoding="utf-8"), expected_document)
            return subprocess.CompletedProcess(command, exit_code, json.dumps({"findings": findings}), "")

        self.process.side_effect = run

    def test_offline_without_local_package_skips_without_running_package_manager(self):
        self.cli.unlink()
        with patch.dict(os.environ, {"npm_config_offline": "true"}):
            self.assertTrue(design.check_design(self.repo, "HEAD"))
        self.process.assert_not_called()
        self.assertIn("未安装本地 @google/design.md", self.output.getvalue())
        self.assertIn("npm --prefix frontend ci", self.output.getvalue())

    def test_offline_with_local_package_runs_local_linter(self):
        self.lint(contrast(PAIR, 2.31))
        with patch.dict(os.environ, {"npm_config_offline": "true"}):
            self.assertTrue(design.check_design(self.repo, "HEAD"))
        self.assertEqual(self.process.call_count, 2)
        self.assertIn("已登记基线", self.output.getvalue())

    def test_old_node_skips_before_lint(self):
        self.process.return_value = subprocess.CompletedProcess([], 0, "v16.20.2\n", "")
        self.assertTrue(design.check_design(self.repo, "HEAD"))
        self.process.assert_called_once()
        self.assertIn("v16.20.2 低于最低版本 18", self.output.getvalue())

    def test_missing_runtime_skips(self):
        self.node.return_value = None
        self.assertTrue(design.check_design(self.repo, "HEAD"))
        self.process.assert_not_called()
        self.assertIn("找不到 Node.js", self.output.getvalue())

    def test_timeout_skips_and_includes_reason(self):
        self.process.side_effect = [
            subprocess.CompletedProcess([], 0, "v20.0.0\n", ""),
            subprocess.TimeoutExpired("designmd", 5),
        ]
        self.assertTrue(design.check_design(self.repo, "HEAD"))
        self.assertIn("timed out", self.output.getvalue())

    def test_unusable_local_linter_exposes_stderr_and_skips(self):
        self.process.side_effect = [
            subprocess.CompletedProcess([], 0, "v20.0.0\n", ""),
            subprocess.CompletedProcess([], 1, "", "Cannot find required module"),
        ]
        self.assertTrue(design.check_design(self.repo, "HEAD"))
        self.assertIn("Cannot find required module", self.output.getvalue())

    def test_existing_pair_getting_worse_fails_with_unchanged_warning_count(self):
        self.lint(contrast(PAIR, 2.30))
        self.assertFalse(design.check_design(self.repo, "HEAD"))
        self.assertIn("低于登记基线 2.31:1", self.output.getvalue())

    def test_improved_warning_must_raise_its_floor(self):
        self.lint(contrast(PAIR, 2.5))
        self.assertFalse(design.check_design(self.repo, "HEAD"))
        self.assertIn("已改善至 2.5:1", self.output.getvalue())
        (self.repo / design.BASELINE).write_text(json.dumps({PAIR: 2.5}), encoding="utf-8")
        self.assertTrue(design.check_design(self.repo, "HEAD"))

    def test_new_warning_stays_advisory(self):
        self.lint(contrast(PAIR, 2.31), contrast("components.new", 3.1))
        self.assertTrue(design.check_design(self.repo, "HEAD"))
        self.assertIn("新增对比度提示", self.output.getvalue())

    def test_new_or_lowered_baseline_is_rejected(self):
        for change in ({PAIR: 2.2}, {**BASELINE, "components.new": 3.1}):
            with self.subTest(change=change):
                (self.repo / design.BASELINE).write_text(json.dumps(change), encoding="utf-8")
                self.lint(contrast(PAIR, 2.31), contrast("components.new", 3.1))
                self.assertFalse(design.check_design(self.repo, "HEAD"))
                self.assertIn("新增或下调", self.output.getvalue())

    def test_removal_is_accepted_after_the_warning_is_resolved(self):
        self.lint()
        self.assertFalse(design.check_design(self.repo, "HEAD"))
        (self.repo / design.BASELINE).write_text("{}", encoding="utf-8")
        self.assertTrue(design.check_design(self.repo, "HEAD"))

    def test_removing_a_warning_from_baseline_does_not_hide_it(self):
        (self.repo / design.BASELINE).write_text("{}", encoding="utf-8")
        self.lint(contrast(PAIR, 2.31))
        self.assertFalse(design.check_design(self.repo, "HEAD"))
        self.assertIn("仍有对比度警告", self.output.getvalue())

    def test_structure_errors_and_missing_frontmatter_fail(self):
        for finding, exit_code in (
            ({"severity": "error", "message": "Invalid YAML"}, 1),
            ({"severity": "warning", "message": "No YAML content found"}, 0),
        ):
            with self.subTest(finding=finding):
                self.lint(finding, exit_code=exit_code)
                self.assertFalse(design.check_design(self.repo, "HEAD"))
                self.assertIn(finding["message"], self.output.getvalue())

    def test_missing_history_is_distinguished_from_invalid_git_ref(self):
        self.git.side_effect = ["a" * 40, ""]
        self.lint(contrast(PAIR, 2.31))
        self.assertTrue(design.check_design(self.repo, "HEAD"))
        self.git.side_effect = subprocess.CalledProcessError(128, ["git"], stderr="bad revision")
        self.assertFalse(design.check_design(self.repo, "invalid"))
        self.assertIn("bad revision", self.output.getvalue())

    def test_only_staged_design_input_is_linted_in_the_commit_hook(self):
        self.lint(contrast(PAIR, 2.30), expected_document="staged design")
        self.assertFalse(design.check_design(self.repo, "HEAD", staged=True))
        self.git.assert_any_call(self.repo, "show", ":DESIGN.md")
        self.git.assert_any_call(self.repo, "show", f":{design.BASELINE}")
