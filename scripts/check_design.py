"""Lint the DESIGN.md frontmatter and track WCAG contrast warnings by pair."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

BASELINE = "scripts/design_contrast_baseline.json"
RATIO = re.compile(r"contrast ratio (\d+(?:\.\d+)?):1")
TOOL_TIMEOUT = 5
INSTALL = "请使用 Node.js 18+ 并运行 npm --prefix frontend ci。"


def read_baseline(raw: str) -> dict[str, float]:
    baseline = json.loads(raw)
    if not isinstance(baseline, dict) or any(
        not path.startswith("components.") or type(ratio) not in (int, float)
        or not 1 <= ratio <= 21
        for path, ratio in baseline.items()
    ):
        raise ValueError("基线应以 components.配对名为键，以对比度数值为值")
    return baseline


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, encoding="utf-8", check=True,
    ).stdout


def read_source(repo: Path, path: str, staged: bool) -> str:
    return git(repo, "show", f":{path}") if staged else (repo / path).read_text(encoding="utf-8")


def skip(reason: str) -> bool:
    print(f"[黄] design_check: 跳过 DESIGN.md 检查（{reason}）。{INSTALL}")
    return True


def tool_detail(output: str) -> str:
    return " ".join(output.strip().splitlines())[:500]


def check_design(repo: Path, base: str, *, staged: bool = False) -> bool:
    """Fail on verified design errors. The optional local tool may be unavailable."""
    node = shutil.which("node")
    if not node:
        return skip("找不到 Node.js")
    cli = repo / "frontend/node_modules/@google/design.md/dist/index.js"
    if not cli.is_file():
        return skip("未安装本地 @google/design.md")

    try:
        runtime = subprocess.run(
            [node, "--version"], cwd=repo, capture_output=True, encoding="utf-8",
            errors="replace", timeout=TOOL_TIMEOUT,
        )
        version = re.match(r"v(\d+)\.", runtime.stdout.strip())
        if runtime.returncode or not version:
            return skip(f"无法读取 Node.js 版本 {tool_detail(runtime.stderr or runtime.stdout)}".strip())
        if int(version[1]) < 18:
            return skip(f"Node.js {runtime.stdout.strip()} 低于最低版本 18")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return skip(str(exc))

    try:
        source = read_source(repo, "DESIGN.md", staged)
        baseline = read_baseline(read_source(repo, BASELINE, staged))
        commit = git(repo, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
        previous_baseline = None
        if git(repo, "ls-tree", commit, "--", BASELINE):
            previous_baseline = read_baseline(git(repo, "show", f"{commit}:{BASELINE}"))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = tool_detail(exc.stderr or str(exc)) if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        print(f"[红] DESIGN.md 或基线读取失败（{detail}）。请核对检查基点 {base} 和 {BASELINE}。")
        return False

    try:
        # designmd 0.4.0 documents stdin but its CLI parser rejects the "-" operand.
        with TemporaryDirectory() as directory:
            document = Path(directory) / "DESIGN.md"
            document.write_text(source, encoding="utf-8")
            result = subprocess.run(
                [node, str(cli), "lint", "--format=json", str(document)],
                cwd=repo, capture_output=True, encoding="utf-8", errors="replace", timeout=TOOL_TIMEOUT,
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return skip(str(exc))

    try:
        findings = json.loads(result.stdout)["findings"]
    except (ValueError, KeyError, TypeError):
        return skip(f"本地 designmd 未返回可读诊断 {tool_detail(result.stderr or result.stdout)}".strip())
    if not isinstance(findings, list) or any(
        not isinstance(f, dict) or not isinstance(f.get("severity"), str)
        or not isinstance(f.get("message"), str) for f in findings
    ):
        return skip("本地 designmd 输出格式异常")
    if result.returncode and not any(f["severity"] == "error" for f in findings):
        return skip(f"本地 designmd 异常退出 {tool_detail(result.stderr or result.stdout)}".strip())

    errors = 0
    contrast_paths = set()
    for finding in findings:
        # This pilot documents color pairs. The CLI also suggests optional typography.
        if finding["severity"] == "info" or finding.get("rule") == "missing-typography":
            continue
        path = finding.get("path", "frontmatter")
        message = finding["message"]
        if finding["severity"] == "warning" and finding.get("rule") == "contrast-ratio":
            contrast_paths.add(path)
            ratio = RATIO.search(message)
            floor = baseline.get(path)
            measured = float(ratio[1]) if ratio else None
            if floor is not None and (measured is None or measured < floor):
                errors += 1
                print(f"[红] DESIGN.md {path}（低于登记基线 {floor}:1）\n     {message}")
                print("     请恢复或提高页面对比度并同步 DESIGN.md。")
            elif floor is not None and measured > floor:
                errors += 1
                print(f"[红] {BASELINE} {path} 已改善至 {measured}:1，请同步提高基线。")
            else:
                label = "已登记基线" if path in baseline else "新增对比度提示"
                print(f"[黄] DESIGN.md {path}（{label}）\n     {message}")
                if path not in baseline:
                    print("     请核对页面计算后的前景与背景色，调整配色并同步 DESIGN.md。")
        else:
            errors += 1
            print(f"[红] DESIGN.md {path}\n     {message}")
            print("     请修复顶部 YAML 或配对引用，并重跑 npm --prefix frontend run lint:design。")

    if previous_baseline is not None:
        for path, ratio in baseline.items():
            if path not in previous_baseline or ratio < previous_baseline[path]:
                errors += 1
                print(f"[红] {BASELINE} {path} 新增或下调了对比度基线，请还原该项变更并修复配色。")
        for path in sorted((previous_baseline.keys() - baseline.keys()) & contrast_paths):
            errors += 1
            print(f"[红] {BASELINE} {path} 仍有对比度警告，请修复配色后再删除基线条目。")
    for path in sorted(baseline.keys() - contrast_paths):
        errors += 1
        print(f"[红] {BASELINE} {path} 已无对比度警告，请删除该基线条目。")
    print(f"design_check: {errors} 个错误，{len(contrast_paths)} 个对比度提示")
    return errors == 0
