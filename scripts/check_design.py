"""Lint the DESIGN.md frontmatter and track WCAG contrast warnings by pair."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

BASELINE = "scripts/design_contrast_baseline.json"
RATIO = re.compile(r"contrast ratio (\d+(?:\.\d+)?):1")


def read_baseline(raw: str) -> dict[str, float]:
    baseline = json.loads(raw)
    if not isinstance(baseline, dict) or any(
        not path.startswith("components.") or type(ratio) not in (int, float)
        or not 1 <= ratio <= 21
        for path, ratio in baseline.items()
    ):
        raise ValueError("基线应以 components.配对名为键，以对比度数值为值")
    return baseline


def check_design(repo: Path, base: str) -> bool:
    """Return False on design structure, tool, or baseline policy failures."""
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        print("[红] DESIGN.md 检查需要 Node.js 18+ 和 npm，请安装后重跑约定检查。")
        return False

    try:
        result = subprocess.run(
            [npm, "--silent", "--prefix", str(repo / "frontend"), "run", "lint:design", "--", "--format=json"],
            cwd=repo, capture_output=True, encoding="utf-8", errors="replace", timeout=90,
        )
        findings = json.loads(result.stdout)["findings"]
        baseline = read_baseline((repo / BASELINE).read_text(encoding="utf-8"))
        previous = subprocess.run(
            ["git", "show", f"{base}:{BASELINE}"],
            cwd=repo, capture_output=True, encoding="utf-8", check=False,
        )
        previous_baseline = read_baseline(previous.stdout) if previous.returncode == 0 else None
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"[红] DESIGN.md 检查未完成（{exc}）。")
        print(f"     请核对 {BASELINE}，并运行 npm --prefix frontend run lint:design 查看详细错误。")
        return False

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
            is_baseline = path in baseline and ratio and float(ratio[1]) >= baseline[path]
            label = "已登记基线" if is_baseline else "新增或低于基线"
            print(f"[黄] DESIGN.md {path}（{label}）\n     {message}")
            if not is_baseline:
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
    for path in sorted(baseline.keys() - contrast_paths):
        errors += 1
        print(f"[红] {BASELINE} {path} 已无对比度警告，请删除该基线条目。")
    if result.returncode and not errors:
        errors += 1
        print("[红] designmd lint 异常退出，请运行 npm --prefix frontend run lint:design 排查。")

    print(f"design_check: {errors} 个错误，{len(contrast_paths)} 个对比度提示")
    return errors == 0
