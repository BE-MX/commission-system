#!/usr/bin/env python3
"""Find hold-and-work patterns in backend source even when tests never exercise them.

The scan can miss indirect lock acquisition (for example admin.begin), methods
and nested functions, locks carried between loop iterations, and locks that
remain held after an unrelated close(). Review these cases using the independent
review section of .agents/skills/completion-checklist/SKILL.md.
"""
import argparse
import ast
from collections import Counter
from configparser import ConfigParser
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


DEBT = "backend/tests/shared_lock_debt.json"
RUNTIME_DEBT = "backend/tests/shared_lock_runtime_debt.json"
LOCK_SQL = re.compile(r"\b(?:FOR\s+(?:UPDATE|SHARE)|LOCK\s+IN\s+SHARE\s+MODE|GET_LOCK\s*\()", re.I)
WRITE_SQL = re.compile(r"^\s*(?:UPDATE|DELETE\s+FROM)\b", re.I)
LOCK_HELPERS = {"lock_authority", "_lock_for", "delivery_lock", "push_lock", "_report_lock", "executor_fence", "process_lock"}
LIBRARIES = {
    "httpx": "remote", "requests": "remote", "urllib.request": "remote",
    "PIL": "image", "cv2": "image", "pypdfium2": "image",
}
EFFECTS = {
    "app.ai.service.chat": "remote",
    "app.battle_report.poster_renderer.render_posters": "image",
    "app.perf_goal.report_notice.prepare_notice": "image",
    "app.perf_goal.delivery.deliver_report": "remote",
    "delivery.deliver_report": "remote",
}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "send", "request", "stream", "urlopen"}
RUNTIME_SITE = r"[\w.]+:[\w<>]+\+\d+"
RUNTIME_CALL = re.compile(
    rf"(?:duration\|[\w ]+\|(exclusive|shared|write)\|{RUNTIME_SITE}"
    rf"|image\|[\w ]+\|(exclusive|shared|write)\|{RUNTIME_SITE}\|{RUNTIME_SITE}\|[\w.]+(?:\.<module>)?)"
)
PROCESS_LOCK_TYPES = {"threading.Lock", "threading.RLock", "threading.Semaphore", "threading.BoundedSemaphore"}
SUBPROCESS_METHODS = {"Popen", "run", "call", "check_call", "check_output"}


def attr(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{attr(node.value)}.{node.attr}"
    if isinstance(node, ast.Call):
        return attr(node.func)
    return ""


def expressions(node):
    """Walk the expression at this statement, leaving child statements to the caller."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case, ast.Lambda)):
            yield child
            yield from expressions(child)


class SourceCheck:
    def __init__(self, path, tree):
        self.path = path
        self.functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.aliases = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.aliases[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    self.aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
        self.process_locks = set()
        self.process_lock_collections = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            value = node.value
            if self.is_process_lock_constructor(value):
                self.process_locks.update(attr(target) for target in node.targets)
            elif (isinstance(value, ast.ListComp) and self.is_process_lock_constructor(value.elt)
                  or isinstance(value, ast.DictComp) and self.is_process_lock_constructor(value.value)):
                self.process_lock_collections.update(attr(target) for target in node.targets)
        for node in ast.walk(tree):
            if isinstance(node, ast.withitem) and node.optional_vars is not None and isinstance(node.context_expr, ast.Call):
                value = self.resolve(node.context_expr.func)
                if value in {"httpx.Client", "httpx.AsyncClient", "requests.Session"}:
                    self.aliases[attr(node.optional_vars)] = value
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                value = self.resolve(node.value.func)
                if value in {"httpx.Client", "httpx.AsyncClient", "requests.Session"}:
                    self.aliases.update({attr(target): value for target in node.targets})
        self.effects = {name: set() for name in self.functions}
        for name, function in self.functions.items():
            self.effects[name].update(kind for call in ast.walk(function) if isinstance(call, ast.Call)
                                      if (kind := self.direct_effect(call)))
        # Resolve same-module calls to a fixed point, including recursive helpers.
        changed = True
        while changed:
            changed = False
            for name, function in self.functions.items():
                inherited = set().union(*(self.effects.get(attr(call.func), set())
                                          for call in ast.walk(function) if isinstance(call, ast.Call)))
                if inherited - self.effects[name]:
                    self.effects[name].update(inherited)
                    changed = True
        self.findings = []

    def resolve(self, node):
        name = attr(node)
        head, _, tail = name.partition(".")
        return self.aliases.get(head, head) + (f".{tail}" if tail else "")

    def is_process_lock_constructor(self, value):
        return isinstance(value, ast.Call) and self.resolve(value.func) in PROCESS_LOCK_TYPES

    def is_process_lock(self, value):
        if isinstance(value, ast.Subscript):
            return attr(value.value) in self.process_lock_collections
        return attr(value) in self.process_locks

    def direct_effect(self, call):
        name = self.resolve(call.func)
        leaf = name.rsplit(".", 1)[-1]
        if name in EFFECTS:
            return EFFECTS[name]
        if name.startswith("subprocess.") and leaf in SUBPROCESS_METHODS:
            return "process"
        if leaf in {"screenshot", "render_to", "create_subprocess_exec", "create_subprocess_shell"}:
            return "process" if "subprocess" in leaf else "image"
        for prefix, kind in LIBRARIES.items():
            if name.startswith(prefix + ".") and (kind != "remote" or leaf in HTTP_METHODS):
                return kind
        if leaf in {"send_markdown", "send_to_users", "send_image_notice_with_receipt"}:
            return "remote"
        return None

    def lock_call(self, call):
        name = self.resolve(call.func)
        leaf = name.rsplit(".", 1)[-1]
        if leaf == "with_for_update":
            return "row"
        if leaf == "lock_authority":
            return "row"
        if isinstance(call.func, ast.Attribute) and call.func.attr == "acquire" and self.is_process_lock(call.func.value):
            return "process"
        if leaf in {"execute", "exec_driver_sql", "scalar", "scalars"}:
            for item in expressions(call):
                if isinstance(item, ast.Call) and self.resolve(item.func) in {"sqlalchemy.update", "sqlalchemy.delete"}:
                    return "row"
                if isinstance(item, ast.Constant) and isinstance(item.value, str):
                    if LOCK_SQL.search(item.value) or WRITE_SQL.search(item.value):
                        return "named" if "GET_LOCK" in item.value.upper() else "row"
        return None

    def context_lock(self, value):
        if self.is_process_lock(value):
            return "process"
        if isinstance(value, ast.Call):
            name = self.resolve(value.func)
            if name.rsplit(".", 1)[-1] in LOCK_HELPERS or name in PROCESS_LOCK_TYPES:
                return "context"
        return None

    def register(self, function, kind, call):
        signature = sha256(ast.dump(call, include_attributes=False).encode()).hexdigest()[:16]
        self.findings.append((f"{self.path}:{function}:{kind}:{signature}", call.lineno))

    def scan_block(self, function, statements, held=frozenset()):
        for statement in statements:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            active = set(held)
            if isinstance(statement, (ast.With, ast.AsyncWith)):
                active.update(kind for item in statement.items if (kind := self.context_lock(item.context_expr)))
            items = [node for node in expressions(statement) if isinstance(node, ast.Call)]
            # A business statement is evaluated before the next one can do slow work.
            for call in items:
                effects = self.effects.get(attr(call.func), set())
                if kind := self.direct_effect(call):
                    effects = effects | {kind}
                # Recording local helper calls preserves the location of the held lock.
                if active:
                    for kind in effects:
                        self.register(function, kind, call)
            active.update(kind for call in items if (kind := self.lock_call(call)))
            for call in items:
                leaf = attr(call.func).rsplit(".", 1)[-1]
                if leaf in {"commit", "rollback", "close"}:
                    active.discard("row")
                if isinstance(call.func, ast.Attribute) and call.func.attr == "release" and self.is_process_lock(call.func.value):
                    active.discard("process")
                if leaf in {"execute", "exec_driver_sql", "scalar"} and any(
                    isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and re.search(r"\bRELEASE_LOCK\s*\(", node.value, re.I) for node in expressions(call)
                ):
                    active.discard("named")
            # Transactions can be acquired in a conditional; join its possible states.
            if isinstance(statement, (ast.With, ast.AsyncWith)):
                nested = self.scan_block(function, statement.body, active)
                held = (set(held) & {"process", "context"}) | nested if not any(
                    self.context_lock(item.context_expr) for item in statement.items
                ) else (set(held) & {"process", "context"}) | (nested - {"context", "process"})
                if any(self.resolve(item.context_expr).endswith(".begin") for item in statement.items):
                    held.discard("row")
                continue
            branches = [field for field in (getattr(statement, key, None) for key in ("body", "orelse", "finalbody")) if isinstance(field, list)]
            branches += [handler.body for handler in getattr(statement, "handlers", ())]
            branches += [case.body for case in getattr(statement, "cases", ())]
            held = active.union(*(self.scan_block(function, block, active) for block in branches))
        return set(held)

    def run(self):
        for name, function in self.functions.items():
            self.scan_block(name, function.body)
            if self.path == "backend/app/auth/service.py" and name == "seed_role_permissions":
                # The first boot still inserts one ORM object per permission under the barrier.
                if any(isinstance(node, ast.Call) and self.lock_call(node) == "row" for node in ast.walk(function)):
                    for loop in (node for node in ast.walk(function) if isinstance(node, ast.For)):
                        for node in ast.walk(loop):
                            if (isinstance(node, ast.Call) and attr(node.func) == "db.add"
                                and any(isinstance(part, ast.Call) and attr(part.func) == "ArkPermission"
                                        for part in ast.walk(loop))):
                                self.register(name, "duration", node)
        return self.findings


def scan(files, root):
    all_findings = {}
    for file in sorted(files):
        if not file.is_file():
            continue
        path = file.relative_to(root).as_posix()
        for key, line in SourceCheck(path, ast.parse(file.read_text(encoding="utf-8-sig"), path)).run():
            all_findings.setdefault(key, []).append(line)
    return all_findings


def validate_debt(baseline, previous):
    errors = []
    for key, entry in baseline.items():
        reason = entry.get("reason")
        if (not isinstance(reason, str) or not re.search(r"[\u3400-\u9fff]", reason)
            or "\ufffd" in reason or re.search(r"[?？]{2,}", reason)):
            errors.append(f"{DEBT}: {key}.reason must be readable UTF-8 Chinese. "
                          "Restore the original description and save the file as UTF-8.")
    if previous is not None:
        for key, entry in baseline.items():
            prior = previous.get(key)
            if (prior is None or set(entry["kinds"]) - set(prior["kinds"])
                or set(entry["runtime"]) - set(prior["runtime"])
                or entry.get("max_simulated_ms", float("inf")) > prior.get("max_simulated_ms", float("inf"))
                or Counter(entry["static"]) - Counter(prior["static"])):
                errors.append(f"Shared-lock debt may only shrink: remove added or broadened exception {key}.")
    return errors


def validate_runtime_debt(baseline, previous):
    if not isinstance(baseline, dict):
        return [f"{RUNTIME_DEBT}: expected an object keyed by exact pytest test IDs."]
    errors = []
    for nodeid, entry in baseline.items():
        if not isinstance(entry, dict) or not re.fullmatch(r"tests/[^\n]+\.py::[^\n]+", nodeid):
            errors.append(f"{RUNTIME_DEBT}: invalid test ID or entry {nodeid}.")
            continue
        reason = entry.get("reason")
        scope = entry.get("scope")
        calls = entry.get("calls")
        if (not isinstance(scope, str) or scope not in {"production", "test_fixture"} or not isinstance(reason, str)
            or not re.search(r"[\u3400-\u9fff]", reason) or "\ufffd" in reason
            or not isinstance(calls, dict) or not calls):
            errors.append(f"{RUNTIME_DEBT}: {nodeid} needs a scope, readable reason and exact calls.")
            continue
        prior = previous.get(nodeid, {}) if previous is not None else None
        for call, limit in calls.items():
            duration = call.startswith("duration|")
            fields = {"hits", "max_ms"} if duration else {"hits"}
            if (not RUNTIME_CALL.fullmatch(call) or not isinstance(limit, dict) or set(limit) != fields
                or any(type(value) is not int or value < 1 for value in limit.values())):
                errors.append(f"{RUNTIME_DEBT}: {nodeid} has an invalid call or limit: {call}.")
                continue
            if prior is not None:
                old = prior.get("calls", {}).get(call, {})
                if prior.get("scope") != scope or any(value > old.get(field, 0) for field, value in limit.items()):
                    errors.append(f"Shared-lock runtime debt may only shrink: remove added or broadened exception {nodeid} {call}.")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--previous-debt", type=Path)
    parser.add_argument("--previous-runtime-debt", type=Path)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    findings = scan((root / "backend/app").rglob("*.py"), root)
    if args.list:
        print(json.dumps(findings, indent=2))
        return 0
    try:
        debt = json.loads((root / DEBT).read_text(encoding="utf-8"))
        runtime_path = root / RUNTIME_DEBT
        runtime = json.loads(runtime_path.read_text(encoding="utf-8")) if runtime_path.is_file() else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        print(f"{DEBT} / {RUNTIME_DEBT}: save as valid UTF-8 JSON: {error}", file=sys.stderr)
        return 1
    old_debt = json.loads(args.previous_debt.read_text(encoding="utf-8")) if args.previous_debt else None
    old_runtime = (json.loads(args.previous_runtime_debt.read_text(encoding="utf-8"))
                   if args.previous_runtime_debt else None)
    config = ConfigParser(interpolation=None)
    config.read(root / "backend/pytest.ini", encoding="utf-8-sig")
    accepted = Counter()
    for entry in debt.values():
        accepted.update(entry["static"])
    errors = validate_debt(debt, old_debt) + validate_runtime_debt(runtime, old_runtime)
    if "-p tests.shared_lock_guard" not in config.get("pytest", "addopts", fallback=""):
        errors.append("Restore -p tests.shared_lock_guard in backend/pytest.ini so the observer runs in every backend suite.")
    for key, listed in accepted.items():
        if len(findings.get(key, ())) < listed:
            errors.append(f"Shared-lock debt is no longer present: remove {key} from the baseline.")
    for key, lines in findings.items():
        maximum = accepted[key]
        if len(lines) > maximum:
            path, function, kind, _ = key.split(":")
            errors.append(f"{path}:{lines[-1]} ({function}): {kind} work while holding a lock. "
                          "Move it before acquisition or after release, and recheck current data before writing.")
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
