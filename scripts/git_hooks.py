#!/usr/bin/env python3
"""跨代理共享的 Git 门禁（Claude Code / Codex / Kimi / Accio / Antigravity / 人工 通用）。

Claude Code 的 PreToolUse hooks 只约束 Claude 自己；这里把 AGENTS.md 中能机器判定的规则
下沉到 git 本身，任何代理或人提交、推送时都会经过。本地钩子只防误操作，挡不住刻意绕过的代理；
推送的硬限制要靠远端。

固定门禁：install 把 main 分支上的本脚本与 .githooks/* 垫片复制到 <git 公共目录>/ark-hooks/（附 manifest
记录来源提交与 sha256），并把 core.hooksPath 指向那里，再在共享 git 配置写标记 ark.hooksPinned=true。
有标记时垫片只跑固定那份，门禁不随任何 worktree 切分支、游离提交而变；那份缺失或被改动时直接拦，提示重新
install。没有标记（从未 install，包括合并后、install 前）时垫片跑主目录的 scripts/git_hooks.py 并提示。
门禁有改动合入 main 后必须重新 install。
钩子要求 Python 3.10+。

用法：
    python scripts/git_hooks.py install     # 固定 main 上的门禁并启用（全部 worktree 生效）
    python scripts/git_hooks.py status      # 显示固定版本、是否与 main 一致、当前身份
    python scripts/git_hooks.py uninstall

身份（identity_errors）：ARK_AGENT 声明代理；未声明但环境里有代理特征（AGENT_MARKERS）的「未声明身份的代理」
一律阻断；声明与检测到的运行时不一致也阻断；两者都没有才按人工处理。

pre-commit 拦截：身份；main 只能在主 worktree 提交；ARK_AGENT 与分支前缀不符；暂存区空白/冲突标记；
密钥文件与私钥内容；暂存后 Alembic 出现多个 head 或重复 revision；暂存后端的共享锁回归失败。
check_conventions 默认只提示，
ARK_HOOKS_STRICT=1 时阻断。
pre-merge-commit 拦截：身份、分支与共享锁检查（无冲突的自动合并提交不经过 pre-commit）。
pre-push 拦截：身份；未知 ARK_AGENT；代理推送须 ARK_PUSH_APPROVED=1；推送他人前缀分支；推送源码的共享锁回归；
main/master/tag 的删除或非快进（代理对任何分支）须 ARK_PUSH_FORCE_APPROVED=1。
代理不得使用 --no-verify 绕过（AGENTS.md）。
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MIN_PYTHON = (3, 10)
if sys.version_info < MIN_PYTHON:
    sys.stderr.write(
        f"[ark-hooks] 拦截：门禁需要 Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+，当前是 "
        f"{sys.version_info[0]}.{sys.version_info[1]}；请把 3.10+ 放到 PATH 前面后重试\n"
    )
    sys.exit(1)

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

HOOKS_PATH = ".githooks"          # 仓库里垫片的源目录（install 从 main 分支读取）
SCRIPT_PATH = "scripts/git_hooks.py"
PIN_DIR_NAME = "ark-hooks"         # 固定门禁目录：<git 公共目录>/ark-hooks
PIN_SCRIPT = "git_hooks.py"
MANIFEST = "manifest.json"
HOOK_NAMES = ("pre-commit", "pre-merge-commit", "pre-push")
SOURCE_REF = "main"
PIN_MARKER = "ark.hooksPinned"    # 共享 git 配置里的「已固定」标记，垫片据此决定只跑固定那份
ZERO_SHA = "0" * 40
AGENT_PREFIXES = ("claude", "codex", "kimi", "accio", "antigravity", "opencode")
# 代理运行时给子进程设置的环境变量 → 运行时名（None = 通用特征，只说明「是代理」，不说明是哪个）。
# 2026-12-03 本机实测：在 Claude Code 会话、`codex exec`、`agy -p` 里执行命令读取环境。
# Kimi Code（订阅 403 跑不起来）与 Accio Work（桌面应用，无命令行）未实测，没有特征，只能靠自行声明。
# OpenCode（2026-12-17 加入，经 T3 派活运行 Step 5 等模型）：2026-12-18 实测子 shell 有 OPENCODE_SESSION_ID。
# 不收只要在 Orca 终端就有的变量（如 ORCA_APP_VERSION / ORCA_TERMINAL_HANDLE），以免拦住人工推送。
# 值为空或 0/false/no/off 的变量不算特征。
AGENT_MARKERS = (
    ("CLAUDECODE", "claude"),
    ("CODEX_THREAD_ID", "codex"),
    ("CODEX_CI", "codex"),
    ("ANTIGRAVITY_AGENT", "antigravity"),
    ("ANTIGRAVITY_CONVERSATION_ID", "antigravity"),
    ("OPENCODE_SESSION_ID", "opencode"),
    ("ORCA_AGENT_SESSION_ID", None),
    ("AI_AGENT", None),
)
FALSY_VALUES = ("", "0", "false", "no", "off")
# 调度流水线（AGENTS.md「调度流水线」）由 Claude 以 ARK_AGENT=codex 代为提交审查过的代码，提交时带
# ARK_AGENT_DELEGATOR=claude。例外条件全部满足才放行，见 delegated_dispatch_commit：
# 普通 pre-commit（不在合并中）、检测到的运行时只有 claude、ARK_AGENT=codex、分支 codex/…、
# 当前目录是主目录旁的 <主目录名>-codex-<topic> 链接 worktree。pre-merge-commit 与 pre-push 一律不认。
DELEGATOR_VAR = "ARK_AGENT_DELEGATOR"
MAIN_OWNER = "claude"
PROTECTED_BRANCHES = ("refs/heads/main", "refs/heads/master")
MIGRATION_DIR = "backend/alembic/versions"
CODE_SUFFIXES = (".py", ".vue", ".js")
DESIGN_PATHS = ("DESIGN.md", "scripts/design_contrast_baseline.json")
LOCK_TESTS = (
    "backend/tests/test_shared_lock_guard.py",
    "backend/tests/portal/test_shared_lock_guard_portal.py",
    "backend/tests/test_whatsapp_baileys_sync.py",
    "backend/tests/portal/test_employee_authorization.py",
    "backend/tests/portal/test_contact_images.py",
)
LOCK_TEST_HELPER = "backend/tests/shared_lock_guard.py"
LOCK_SCANNER = "scripts/check_shared_locks.py"
LOCK_DEBT = "backend/tests/shared_lock_debt.json"
LOCK_RUNTIME_DEBT = "backend/tests/shared_lock_runtime_debt.json"
LOCK_TEST_INPUTS = ("backend/app", "backend/tests", "backend/pytest.ini", "backend/config", "backend/assets", LOCK_SCANNER)

SECRET_PATH = re.compile(
    r"(^|/)(\.env(\.[\w.-]+)?|id_(rsa|dsa|ecdsa|ed25519)|[^/]+\.(pem|p12|pfx|keystore|jks))$"
)
SECRET_PATH_ALLOW = re.compile(r"(^|/)\.env\.(example|sample|template)$")
PRIVATE_KEY_LINE = re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")
REVISION_RE = re.compile(r"^revision\s*(?::[^=]*)?=\s*['\"]([^'\"]+)['\"]", re.M)
DOWN_RE = re.compile(r"^down_revision\s*(?::[^=]*)?=\s*(.+)$", re.M)
QUOTED_RE = re.compile(r"['\"]([^'\"]+)['\"]")


def git(repo: Path, *args: str, check: bool = True, stdin: bytes | None = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, input=stdin, capture_output=True,
    )
    if check and result.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout.decode("utf-8", "replace")


def git_ok(repo: Path, *args: str) -> int:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True).returncode


def git_path_exists(repo: Path, name: str) -> bool:
    return (repo / git(repo, "rev-parse", "--git-path", name).strip()).exists()


def common_dir(repo: Path) -> Path | None:
    out = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False).strip()
    return Path(out) if out else None


def current_branch(repo: Path) -> str:
    return git(repo, "symbolic-ref", "--short", "-q", "HEAD", check=False).strip()


def is_main_worktree(repo: Path) -> bool:
    git_dir = (repo / git(repo, "rev-parse", "--git-dir").strip()).resolve()
    common = (repo / git(repo, "rev-parse", "--git-common-dir").strip()).resolve()
    return git_dir == common


def in_merge(repo: Path) -> bool:
    return git_path_exists(repo, "MERGE_HEAD")


def agent_name() -> str:
    return os.environ.get("ARK_AGENT", "").strip().lower()


def detected_markers() -> list[tuple[str, str | None]]:
    """环境里命中的代理特征 (变量, 运行时名或 None)。"""
    return [
        (var, runtime) for var, runtime in AGENT_MARKERS
        if os.environ.get(var, "").strip().lower() not in FALSY_VALUES
    ]


def detected_runtimes() -> list[str]:
    """能确定名字的代理运行时（去重，按 AGENT_MARKERS 顺序）。"""
    found: list[str] = []
    for _var, runtime in detected_markers():
        if runtime and runtime not in found:
            found.append(runtime)
    return found


def main_worktree(repo: Path) -> Path | None:
    """由 git 公共目录推出主 worktree 根目录；裸仓库等推不出时返回 None。"""
    common = common_dir(repo)
    return common.parent if common is not None and common.name == ".git" else None


def same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def delegated_dispatch_commit(repo: Path, stage: str, agent: str, runtimes: list[str]) -> bool:
    """agent-dispatch 的 `dispatch commit`：Claude 在 <主目录名>-codex-<topic> worktree 里代 Codex 提交。"""
    if stage != "pre-commit" or agent != "codex" or runtimes != ["claude"]:
        return False
    if os.environ.get(DELEGATOR_VAR, "").strip().lower() != "claude":
        return False
    if not current_branch(repo).startswith("codex/") or in_merge(repo) or is_main_worktree(repo):
        return False
    main = main_worktree(repo)
    top = git(repo, "rev-parse", "--show-toplevel", check=False).strip()
    if main is None or not top:
        return False
    top_path = Path(top)
    prefix = f"{main.name}-codex-"
    return (
        top_path.name.lower().startswith(prefix.lower()) and len(top_path.name) > len(prefix)
        and same_path(top_path.parent, main.parent)
    )


def identity_errors(stage: str, repo: Path) -> list[str]:
    """身份检查，pre-commit / pre-merge-commit / pre-push 共用。

    - 未声明 ARK_AGENT：有任一特征 → 未声明身份的代理，阻断；无特征 → 人工，放行。
    - 已声明：与检测到的运行时比对。环境变量会被子进程继承（如 Orca 里的 Claude 起了 Codex，
      Codex 里同时看得到 CLAUDECODE 和 CODEX_THREAD_ID），变量本身不带嵌套先后，所以只有检测到
      唯一一个运行时时才算「最内层可确定」，声明必须等于它；检测到多个时声明须等于其中之一；
      只有通用特征（ORCA_AGENT_SESSION_ID / AI_AGENT）时不比对。
    - 例外：调度流水线代提交，见 DELEGATOR_VAR 与 delegated_dispatch_commit。
    """
    agent = agent_name()
    markers = detected_markers()
    if not agent:
        return [undeclared_agent_error(stage, [var for var, _ in markers])] if markers else []
    runtimes = detected_runtimes()
    if not runtimes or agent in runtimes:
        return []
    if delegated_dispatch_commit(repo, stage, agent, runtimes):
        return []
    expected = runtimes[0] if len(runtimes) == 1 else "/".join(runtimes) + " 之一"
    return [
        f"ARK_AGENT={agent} 与当前运行时不符（检测到 {', '.join(runtimes)}）；"
        f"请把 ARK_AGENT 设为 {expected}，并在对应的 <代理名>/<topic> 分支上操作"
    ]


def undeclared_agent_error(stage: str, markers: list[str]) -> str:
    action = "推送" if stage == "pre-push" else "提交"
    text = (
        f"检测到 AI 代理会话（{', '.join(markers)}）但未设置 ARK_AGENT，未声明身份的代理一律禁止{action}。"
        f"请在执行 git 的 shell 里设置 ARK_AGENT=<{'|'.join(AGENT_PREFIXES)}>，"
        "并在 <代理名>/<topic> 分支上操作"
    )
    if stage == "pre-push":
        text += "；推送还须亮哥明确授权，获授权后对该次推送带 ARK_PUSH_APPROVED=1"
    return text


# ---------------------------------------------------------------- pre-commit

def check_branch(repo: Path, agent: str) -> list[str]:
    errors: list[str] = []
    branch = current_branch(repo)
    if branch == "main" and not is_main_worktree(repo):
        errors.append("main 只能在主目录 worktree 提交或合并（AGENTS.md：merge 回 main 只能在主目录做）")
    if not agent:
        return errors
    if agent not in AGENT_PREFIXES:
        errors.append(f"未知 ARK_AGENT={agent}，应为 {'/'.join(AGENT_PREFIXES)}")
        return errors
    if not branch:
        return errors  # rebase/bisect 等分离 HEAD 场景交由分支提交时把关
    if branch == "main":
        if agent != MAIN_OWNER:
            errors.append(f"{agent} 不能在 main 上提交；请在 {agent}/<topic> 分支的独立 worktree 开发")
    elif not branch.startswith(f"{agent}/"):
        errors.append(f"分支 {branch} 不属于 {agent}；禁止在别的代理的分支提交（应为 {agent}/<topic>）")
    return errors


def check_whitespace(repo: Path) -> list[str]:
    result = subprocess.run(["git", "diff", "--cached", "--check"], cwd=repo, capture_output=True)
    if result.returncode == 0:
        return []
    lines = result.stdout.decode("utf-8", "replace").strip().splitlines()
    shown = "\n    ".join(lines[:20]) + ("\n    ..." if len(lines) > 20 else "")
    return [f"暂存区存在空白错误或冲突标记（git diff --cached --check）：\n    {shown}"]


def staged_files(repo: Path) -> list[str]:
    out = git(repo, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    return [p for p in out.split("\0") if p]


def check_secrets(repo: Path, files: list[str]) -> list[str]:
    errors = [
        f"禁止提交密钥类文件：{path}"
        for path in files
        if SECRET_PATH.search(path) and not SECRET_PATH_ALLOW.search(path)
    ]
    diff = git(repo, "diff", "--cached", "-U0", "--no-color", "--diff-filter=ACMR")
    current = ""
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++") and PRIVATE_KEY_LINE.search(line):
            errors.append(f"新增内容包含私钥：{current}")
    return errors


def read_blobs(repo: Path, specs: list[str]) -> dict[str, str]:
    if not specs:
        return {}
    out = subprocess.run(
        ["git", "cat-file", "--batch"], cwd=repo, capture_output=True,
        input="".join(f"{s}\n" for s in specs).encode("utf-8"),
    ).stdout
    blobs: dict[str, str] = {}
    pos = 0
    for spec in specs:
        end = out.index(b"\n", pos)
        header = out[pos:end].decode("utf-8", "replace").split()
        pos = end + 1
        if len(header) < 3 or header[-1] == "missing":
            continue
        size = int(header[2])
        blobs[spec] = out[pos:pos + size].decode("utf-8", "replace")
        pos += size + 1
    return blobs


def migration_graph(sources: list[str]) -> tuple[set[str], list[str]]:
    """返回 (heads, 重复 revision 列表)。"""
    revisions: list[str] = []
    downs: set[str] = set()
    for text in sources:
        rev = REVISION_RE.search(text)
        if not rev:
            continue
        revisions.append(rev.group(1))
        down = DOWN_RE.search(text)
        if down:
            downs.update(QUOTED_RE.findall(down.group(1)))
    duplicates = sorted({r for r in revisions if revisions.count(r) > 1})
    return set(revisions) - downs, duplicates


def check_migrations(repo: Path, files: list[str]) -> list[str]:
    if not any(f.startswith(MIGRATION_DIR + "/") for f in files):
        return []
    index_paths = [p for p in git(repo, "ls-files", "--", MIGRATION_DIR).splitlines() if p.endswith(".py")]
    has_head = git_ok(repo, "rev-parse", "--verify", "-q", "HEAD") == 0
    head_paths = (
        [p for p in git(repo, "ls-tree", "-r", "--name-only", "HEAD", "--", MIGRATION_DIR).splitlines()
         if p.endswith(".py")] if has_head else []
    )
    index_heads, duplicates = migration_graph(list(read_blobs(repo, [f":{p}" for p in index_paths]).values()))
    head_heads, _ = migration_graph(list(read_blobs(repo, [f"HEAD:{p}" for p in head_paths]).values()))
    errors: list[str] = []
    if duplicates:
        errors.append(f"Alembic revision 重复：{', '.join(duplicates)}")
    if len(index_heads) > max(1, len(head_heads)):
        errors.append(
            f"提交后 Alembic 将出现 {len(index_heads)} 个 head：{', '.join(sorted(index_heads))}。"
            "先查全部分支最新编号（git log --all --oneline -- backend/alembic/versions/）再接链"
        )
    return errors


def run_conventions(repo: Path, files: list[str]) -> tuple[bool, str]:
    script = repo / "scripts" / "check_conventions.py"
    if not script.is_file():
        return True, ""
    if not any(f.endswith(CODE_SUFFIXES) for f in files) and not git(
        repo, "diff", "--cached", "--name-only", "-z", "--", *DESIGN_PATHS
    ):
        return True, ""
    result = subprocess.run(
        [sys.executable, str(script), "--strict"], cwd=repo, capture_output=True,
        env={**os.environ, "ARK_DESIGN_STAGED": "1"},
    )
    output = (result.stdout + result.stderr).decode("utf-8", "replace").strip().splitlines()
    ok = result.returncode == 0
    relevant = [line for line in output if "design_check: 跳过" in line] if ok else output[-15:]
    return ok, "\n    ".join(relevant)


def shared_lock_test_python(repo: Path) -> str:
    executable = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    for root in (repo, main_worktree(repo)):
        if root is not None:
            candidate = root / "backend" / ".venv" / executable
            if candidate.is_file():
                return str(candidate)
    return sys.executable


def check_shared_locks(repo: Path, base: str = "HEAD") -> list[str]:
    core_tests = (*LOCK_TESTS[:2], LOCK_TEST_HELPER)
    extended = (LOCK_SCANNER, LOCK_DEBT)
    has_base = git_ok(repo, "rev-parse", "--verify", "-q", base) == 0
    diff_base = [base] if has_base else []
    changed = git(repo, "diff", "--cached", "--name-only", "-z", "--no-renames", *diff_base, "--",
                  *LOCK_TEST_INPUTS, "backend/requirements.txt", SCRIPT_PATH)
    if not changed:
        return []

    paths = git(repo, "ls-files", "-z", "--", *LOCK_TEST_INPUTS)
    indexed = set(paths.split("\0"))
    previous_paths = set(git(repo, "ls-tree", "-r", "--name-only", base, "--", *core_tests, *extended,
                             check=False).splitlines()) if has_base else set()
    adopted = git_ok(repo, "cat-file", "-e", f"{SOURCE_REF}:{LOCK_DEBT}") == 0
    expanded = adopted or any(path in indexed | previous_paths for path in extended)
    runtime_base = next((ref for ref in (base, SOURCE_REF)
                         if git_ok(repo, "cat-file", "-e", f"{ref}:{LOCK_RUNTIME_DEBT}") == 0), None)
    required = (*LOCK_TESTS, LOCK_TEST_HELPER, *extended) if expanded else core_tests
    if runtime_base is not None:
        required = (*required, LOCK_RUNTIME_DEBT)
    missing = set(required) - indexed
    if missing:
        if len(missing) == len(required) and not previous_paths and not adopted:
            return []
        return [f"共享锁检查缺少暂存文件：{', '.join(sorted(missing))}。请恢复检查文件，"
                "旧分支请先同步包含共享锁检查的 main。"]

    # Exercise exactly the index contents in a temporary checkout with no local .env.
    # Use only environment entries needed to start Python and locate its temp directory.
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR"}}
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONIOENCODING="utf-8", ARK_LOCK_TEST_OFFLINE="1")
    try:
        with tempfile.TemporaryDirectory(prefix="ark-shared-locks-") as directory:
            snapshot = Path(directory)
            git(repo, "checkout-index", "--ignore-skip-worktree-bits", f"--prefix={snapshot.as_posix()}/",
                "-z", "--stdin", stdin=paths.encode("utf-8"))
            if LOCK_SCANNER in indexed:
                command = [sys.executable, str(snapshot / LOCK_SCANNER), str(snapshot)]
                if LOCK_DEBT in previous_paths:
                    previous_debt = snapshot / "previous-shared-lock-debt.json"
                    previous_debt.write_text(git(repo, "show", f"{base}:{LOCK_DEBT}"), encoding="utf-8")
                    command += ["--previous-debt", str(previous_debt)]
                if runtime_base is not None:
                    previous_runtime = snapshot / "previous-shared-lock-runtime-debt.json"
                    previous_runtime.write_text(git(repo, "show", f"{runtime_base}:{LOCK_RUNTIME_DEBT}"), encoding="utf-8")
                    command += ["--previous-runtime-debt", str(previous_runtime)]
                static = subprocess.run(command, cwd=snapshot, env=env, capture_output=True, timeout=90)
                if static.returncode:
                    return ["暂存版本的共享锁静态检查失败。\n" +
                            (static.stdout + static.stderr).decode("utf-8", "replace").strip()]
            result = subprocess.run(
                [shared_lock_test_python(repo), "-m", "pytest", "-q", "-p", "pytest_asyncio.plugin",
                 *(path.removeprefix("backend/") for path in LOCK_TESTS if path in indexed)],
                cwd=snapshot / "backend", env=env, capture_output=True, timeout=180,
            )
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        return [f"共享锁检查无法完成：{error}。请修复测试环境后重新提交。"]

    if result.returncode == 0:
        return []
    output = (result.stdout + result.stderr).decode("utf-8", "replace").strip()
    return [f"暂存版本的共享锁检查失败。请按测试报错调整锁范围。"
            f"若缺依赖，请让钩子使用已安装 backend/requirements.txt 的 Python。\n{output}"]


def pre_commit(repo: Path) -> int:
    agent = agent_name()
    merging = in_merge(repo)
    files = staged_files(repo)
    errors = identity_errors("pre-commit", repo) + check_branch(repo, agent)
    warnings: list[str] = []
    whitespace = check_whitespace(repo)
    # 合并提交带入的是对方分支已提交内容，空白问题只提示，避免合并被旧账卡死
    (warnings if merging else errors).extend(whitespace)
    errors += check_secrets(repo, files)
    errors += check_migrations(repo, files)
    if not errors:
        errors += check_shared_locks(repo)
    if not merging:
        ok, tail = run_conventions(repo, files)
        if not ok:
            message = f"check_conventions --strict 未通过（设计检查读取暂存区，其他检查读取工作区）：\n    {tail}"
            (errors if os.environ.get("ARK_HOOKS_STRICT") == "1" else warnings).append(message)
        elif tail:
            warnings.append(tail)
    return report("pre-commit", errors, warnings)


# ---------------------------------------------------------------- pre-merge-commit

def pre_merge_commit(repo: Path) -> int:
    """自动生成的合并提交（无冲突的 git merge）不走 pre-commit，在这里补身份与分支检查。"""
    errors = identity_errors("pre-merge-commit", repo) + check_branch(repo, agent_name())
    if not errors:
        errors += check_shared_locks(repo)
    return report("pre-merge-commit", errors, [])


# ---------------------------------------------------------------- pre-push

def parse_push_lines(text: str) -> list[tuple[str, str, str, str]]:
    updates = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 4:
            updates.append((parts[0], parts[1], parts[2], parts[3]))
    return updates


def is_fast_forward(repo: Path, remote_sha: str, local_sha: str) -> bool:
    return git_ok(repo, "merge-base", "--is-ancestor", remote_sha, local_sha) == 0


def check_push(repo: Path, agent: str, updates: list[tuple[str, str, str, str]]) -> list[str]:
    errors: list[str] = []
    approved = os.environ.get("ARK_PUSH_APPROVED") == "1"
    force_approved = os.environ.get("ARK_PUSH_FORCE_APPROVED") == "1"
    if updates:
        errors += identity_errors("pre-push", repo)
    if agent and agent not in AGENT_PREFIXES:
        errors.append(f"未知 ARK_AGENT={agent}，应为 {'/'.join(AGENT_PREFIXES)}")
    if agent and updates and not approved:
        errors.append(
            f"代理（ARK_AGENT={agent}）推送须亮哥明确授权；获授权后以 ARK_PUSH_APPROVED=1 执行本次推送"
        )
    for _local_ref, local_sha, remote_ref, remote_sha in updates:
        deleting = local_sha == ZERO_SHA
        rewriting = not deleting and remote_sha != ZERO_SHA and not is_fast_forward(repo, remote_sha, local_sha)
        protected = remote_ref in PROTECTED_BRANCHES or remote_ref.startswith("refs/tags/")
        if (deleting or rewriting) and (protected or agent) and not force_approved:
            action = "删除" if deleting else "非快进覆盖"
            errors.append(f"{action} {remote_ref} 须单独授权（ARK_PUSH_FORCE_APPROVED=1）")
        if agent and remote_ref.startswith("refs/heads/"):
            prefix = remote_ref[len("refs/heads/"):].split("/", 1)[0]
            if prefix in AGENT_PREFIXES and prefix != agent:
                errors.append(f"{agent} 不能推送别的代理的分支 {remote_ref}")
    return errors


def pre_push(repo: Path, stdin_text: str) -> int:
    updates = parse_push_lines(stdin_text)
    errors = check_push(repo, agent_name(), updates)
    if not errors:
        errors += check_pushed_shared_locks(repo, updates)
    return report("pre-push", errors, [])


def check_pushed_shared_locks(repo: Path, updates: list[tuple[str, str, str, str]]) -> list[str]:
    """Validate the pushed tree, including changes that arrived via a fast-forward."""
    errors: list[str] = []
    for _local_ref, local, remote_ref, remote in updates:
        if local == ZERO_SHA or not remote_ref.startswith("refs/heads/"):
            continue
        base = (remote if remote != ZERO_SHA and git_ok(repo, "cat-file", "-e", remote) == 0
                else (git(repo, "merge-base", SOURCE_REF, local, check=False).strip() or f"{local}^"))
        if all(git_ok(repo, "cat-file", "-e", f"{ref}:{LOCK_DEBT}") != 0 for ref in (base, local, SOURCE_REF)):
            continue
        with tempfile.TemporaryDirectory(prefix="ark-push-locks-") as directory:
            old_index = os.environ.get("GIT_INDEX_FILE")
            try:
                os.environ["GIT_INDEX_FILE"] = str(Path(directory) / "index")
                git(repo, "read-tree", local)
                errors.extend(check_shared_locks(repo, base))
            except RuntimeError as error:
                errors.append(f"无法核对 {remote_ref} 的共享锁检查：{error}")
            finally:
                if old_index is None:
                    os.environ.pop("GIT_INDEX_FILE", None)
                else:
                    os.environ["GIT_INDEX_FILE"] = old_index
    return errors


# ---------------------------------------------------------------- output / install

def report(stage: str, errors: list[str], warnings: list[str]) -> int:
    for message in warnings:
        print(f"[ark-hooks] {stage} 提示：{message}", file=sys.stderr)
    if not errors:
        return 0
    for message in errors:
        print(f"[ark-hooks] {stage} 拦截：{message}", file=sys.stderr)
    print("[ark-hooks] 规则见 AGENTS.md；代理不得用 --no-verify 绕过。", file=sys.stderr)
    return 1


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pin_dir(repo: Path) -> Path | None:
    common = common_dir(repo)
    return common / PIN_DIR_NAME if common is not None else None


def source_files(repo: Path, ref: str = SOURCE_REF) -> tuple[str, dict[str, bytes]]:
    """main 分支上的门禁脚本与垫片原文：(提交 sha, {固定目录里的文件名: 内容})。"""
    commit = git(repo, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}", check=False).strip()
    if not commit:
        raise RuntimeError(f"找不到分支 {ref}")
    files: dict[str, bytes] = {}
    for name, path in [(PIN_SCRIPT, SCRIPT_PATH)] + [(h, f"{HOOKS_PATH}/{h}") for h in HOOK_NAMES]:
        result = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=repo, capture_output=True)
        if result.returncode:
            raise RuntimeError(f"{ref} 上没有 {path}")
        files[name] = result.stdout
    return commit, files


def read_manifest(directory: Path) -> dict | None:
    try:
        data = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("files"), dict) else None


def verify_pinned(directory: Path) -> list[str]:
    """固定门禁目录的完整性问题；空列表表示完好。"""
    manifest = read_manifest(directory)
    if manifest is None:
        return [f"固定门禁缺少或无法读取 {directory / MANIFEST}"]
    problems = []
    for name in (PIN_SCRIPT, *HOOK_NAMES):
        expected = manifest["files"].get(name)
        try:
            actual = sha256((directory / name).read_bytes())
        except OSError:
            problems.append(f"固定门禁缺少 {name}")
            continue
        if actual != expected:
            problems.append(f"固定门禁的 {name} 与安装时不一致（已被改动）")
    return problems


def pinned_status(repo: Path) -> tuple[bool, list[str]]:
    """(是否完好且与 main 一致, 说明行)。git_sweep 也调用它。"""
    directory = pin_dir(repo)
    if directory is None:
        return False, ["推不出 git 公共目录"]
    current = git(repo, "config", "--get", "core.hooksPath", check=False).strip()
    lines: list[str] = []
    ok = True
    if git(repo, "config", "--get", PIN_MARKER, check=False).strip() != "true":
        ok = False
        lines.append(f"门禁未固定（{PIN_MARKER} 未设置），钩子在跑主目录检出的脚本；请在主目录运行 install")
    if not current or not same_path(Path(current) if Path(current).is_absolute() else repo / current, directory):
        ok = False
        lines.append(f"core.hooksPath={current or '(未设置)'}，未指向固定门禁 {directory.as_posix()}；请在主目录运行 install")
    problems = verify_pinned(directory)
    if problems:
        return False, lines + problems + ["请在主目录运行 python scripts/git_hooks.py install"]
    manifest = read_manifest(directory) or {}
    pinned = str(manifest.get("source_commit", ""))[:8]
    try:
        commit, files = source_files(repo)
    except RuntimeError as error:
        return False, lines + [f"固定于 {SOURCE_REF}@{pinned}；无法读取当前 {SOURCE_REF}：{error}"]
    if any(manifest["files"].get(name) != sha256(data) for name, data in files.items()):
        ok = False
        lines.append(f"固定门禁（{SOURCE_REF}@{pinned}）与当前 {SOURCE_REF}@{commit[:8]} 的门禁不一致；请在主目录重新运行 install")
    else:
        lines.append(f"固定门禁 {SOURCE_REF}@{pinned}，与当前 {SOURCE_REF}@{commit[:8]} 的门禁一致")
    return ok, lines


def install(repo: Path, force: bool) -> int:
    directory = pin_dir(repo)
    if directory is None:
        print("推不出 git 公共目录，未安装")
        return 1
    current = git(repo, "config", "--get", "core.hooksPath", check=False).strip()
    main = main_worktree(repo)
    known = {HOOKS_PATH, directory.as_posix()} | ({(main / HOOKS_PATH).as_posix()} if main else set())
    if current and current not in known and not force:
        print(f"core.hooksPath 已是 {current}，未覆盖（确认后加 --force）")
        return 1
    try:
        commit, files = source_files(repo)
    except RuntimeError as error:
        print(f"安装失败：{error}")
        return 1
    staging = directory.with_name(PIN_DIR_NAME + ".new")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    for name, data in files.items():
        target = staging / name
        target.write_bytes(data)
        if name in HOOK_NAMES:
            target.chmod(0o755)
    manifest = {"source_ref": SOURCE_REF, "source_commit": commit,
                "files": {name: sha256(data) for name, data in files.items()}}
    (staging / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    problems = verify_pinned(staging)
    if problems:
        print("安装失败，复制结果校验不通过：" + "；".join(problems))
        return 1
    shutil.rmtree(directory, ignore_errors=True)
    staging.rename(directory)
    problems = verify_pinned(directory)
    if problems:
        print("安装失败，复制结果校验不通过：" + "；".join(problems))
        return 1
    git(repo, "config", "core.hooksPath", directory.as_posix())
    git(repo, "config", PIN_MARKER, "true")
    print(f"已启用：固定 {SOURCE_REF}@{commit[:8]} 的门禁到 {directory.as_posix()}（本仓库全部 worktree 生效）")
    return 0


def uninstall(repo: Path) -> int:
    directory = pin_dir(repo)
    current = git(repo, "config", "--get", "core.hooksPath", check=False).strip()
    main = main_worktree(repo)
    known = {HOOKS_PATH} | ({directory.as_posix()} if directory else set()) | (
        {(main / HOOKS_PATH).as_posix()} if main else set())
    if current in known:
        git(repo, "config", "--unset", "core.hooksPath")
        git(repo, "config", "--unset", PIN_MARKER, check=False)
        print("已停用 ark git hooks")
    else:
        print("ark git hooks 未启用，无需操作")
    return 0


def status(repo: Path) -> int:
    _ok, lines = pinned_status(repo)
    for line in lines:
        print(line)
    agent, markers = agent_name(), [var for var, _ in detected_markers()]
    problems = identity_errors("pre-commit", repo)
    if problems:
        print("身份：" + "；".join(problems))
    elif agent:
        print(f"ARK_AGENT={agent}（检测到的运行时：{', '.join(detected_runtimes()) or '无'}）")
    else:
        print("ARK_AGENT=(未设置，未检测到代理特征，按人工处理)")
    if markers:
        print(f"代理特征：{', '.join(markers)}")
    return 0


def pinned_self_check() -> list[str]:
    """以固定门禁身份运行时（脚本旁有 manifest），先核对自身完整性。"""
    here = Path(__file__).resolve().parent
    if not (here / MANIFEST).exists():
        return []
    return verify_pinned(here)


def check_ai_preset_contract(repo: Path) -> list[str]:
    from tempfile import TemporaryDirectory

    test_dir = "backend/tests/contracts"
    test_file = "test_ai_preset_contract.py"
    required = {f"{test_dir}/{name}" for name in (test_file, "ai_preset_samples.py", "ai_preset_references.py")}
    inputs = ("backend/app", test_dir)
    if not git(repo, "diff", "--cached", "--name-only", "-z", "--no-renames", "--",
               *inputs, MIGRATION_DIR, "backend/requirements.txt", SCRIPT_PATH):
        return []

    paths = git(repo, "ls-files", "-z", "--", *inputs)
    missing = required.difference(paths.split("\0"))
    if missing:
        # Older branches predate the contract; a branch with it must keep both files.
        if missing == required and not git(repo, "ls-tree", "-r", "--name-only", "HEAD", "--", *required, check=False):
            return []
        return [f"AI 预设契约缺少暂存文件：{', '.join(sorted(missing))}。请恢复测试和样例。"]

    executable = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    candidates = (root / "backend" / ".venv" / executable for root in (repo, main_worktree(repo)) if root)
    python = next((str(path) for path in candidates if path.is_file()), sys.executable)
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR"}}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", COMMISSION_DB_HOST="127.0.0.1")
    try:
        with TemporaryDirectory(prefix="ark-ai-presets-") as directory:
            snapshot = Path(directory)
            git(repo, "checkout-index", "--ignore-skip-worktree-bits", f"--prefix={snapshot.as_posix()}/",
                "-z", "--stdin", stdin=paths.encode("utf-8"))
            result = subprocess.run(
                [python, "-m", "unittest", "discover", "-s", "tests/contracts", "-p", test_file, "-v"],
                cwd=snapshot / "backend", env=env, capture_output=True, timeout=60,
            )
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        return [f"无法运行 AI 预设契约：{error}。请修复测试环境后重新提交。"]
    output = (result.stdout + result.stderr).decode("utf-8", "replace").strip()
    if result.returncode or not re.search(r"(?m)^Ran [1-9]\d* tests? in ", output):
        return ["暂存版本的 AI 预设契约失败。请修复报错所指的预设、请求或响应解析。"
                f"若缺少依赖，请在 backend/.venv 安装 backend/requirements.txt。执行解释器：{python}\n{output}"]
    print("[ark-hooks] AI 预设契约通过（暂存版本）")
    return []


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    repo = Path.cwd()
    command = argv[0]
    if command in HOOK_NAMES:
        broken = pinned_self_check()
        if broken:
            return report(command, broken + ["请在主目录重新运行 python scripts/git_hooks.py install"], [])
    if command in {"pre-commit", "pre-merge-commit"}:
        result = pre_commit(repo) if command == "pre-commit" else pre_merge_commit(repo)
        return result or report(command, check_ai_preset_contract(repo), [])
    if command == "pre-push":
        return pre_push(repo, sys.stdin.read())
    if command == "install":
        return install(repo, "--force" in argv[1:])
    if command == "uninstall":
        return uninstall(repo)
    if command == "status":
        return status(repo)
    print(f"未知命令：{command}")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
