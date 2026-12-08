"""Find literal preset values only where code uses an AI preset interface."""

import ast
from importlib.util import resolve_name


_POSITIONAL_PRESETS = {
    **{f"app.ai.service.{name}": 1 for name in (
        "chat", "chat_stream", "delegate", "edit_image", "generate_image", "prepare_text_chat",
    )},
    "app.ai.call_service.chat": 1,
    "app.ai.call_service.chat_stream": 1,
    "app.ai.call_service.delegate": 1,
    "app.ai.image_service.edit_image": 1,
    "app.ai.image_service.generate_image": 1,
    "app.ai.stream_service.chat_stream": 1,
    "app.ai.text_snapshot.prepare_text_chat": 1,
    "app.expo.ai_pipeline._chat_json": 1,
    "app.training.draft_service._chat_json": 1,
    "app.insight.ai_helpers._try_invoke_ai": 1,
    "app.project_radar.analysis.chat_with_timeout_retry": 1,
}
_KEYWORD_PRESETS = {
    "app.ai.models.AiPreset",
    "app.bootstrap.seed_ai._auto_create_preset",
    "app.domestic_followup.attachment_service.request_json",
}
_PRESET_COLUMN = "app.ai.models.AiPreset.preset_name"


class _References(ast.NodeVisitor):
    def __init__(self, module, package):
        self.module = module
        self.package = package
        self.imports = {}
        self.values = {}
        self.references = []

    def _qualified_name(self, node):
        if isinstance(node, ast.Name):
            return self.imports.get(node.id, f"{self.module}.{node.id}")
        if isinstance(node, ast.Attribute):
            return f"{self._qualified_name(node.value)}.{node.attr}"
        return ""

    def _strings(self, node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value:
            return (node.value,)
        if isinstance(node, ast.Name):
            return self.values.get(node.id, ())
        if isinstance(node, ast.IfExp):
            return (*self._strings(node.body), *self._strings(node.orelse))
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                return self._strings(node.values[-1])
            return tuple(value for element in node.values for value in self._strings(element))
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return tuple(value for element in node.elts for value in self._strings(element))
        return ()

    def _record(self, node):
        self.references.extend((node.lineno, name) for name in self._strings(node))

    def visit_Import(self, node):
        for alias in node.names:
            top = alias.name.split(".")[0]
            self.imports[alias.asname or top] = alias.name if alias.asname else top

    def visit_ImportFrom(self, node):
        name = node.module or ""
        if node.level:
            name = resolve_name("." * node.level + name, self.package)
        for alias in node.names:
            self.imports[alias.asname or alias.name] = f"{name}.{alias.name}"

    def visit_FunctionDef(self, node):
        self.imports.pop(node.name, None)
        imports, values = self.imports, self.values
        self.imports, self.values = imports.copy(), values.copy()
        args = node.args
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg):
            if arg:
                self.imports.pop(arg.arg, None)
                self.values.pop(arg.arg, None)
        self.generic_visit(node)
        self.imports, self.values = imports, values

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        imports, values = self.imports, self.values
        self.imports, self.values = imports.copy(), values.copy()
        self.generic_visit(node)
        self.imports, self.values = imports, values

    def _is_preset_field(self, key):
        return (
            key == "ai_preset"
            or (key == "model_preset" and self.module.startswith("app.agent_runtime."))
            or (self.module == "app.core.config" and isinstance(key, str) and key.endswith(("_PRESET", "_PRESET_NAME")))
        )

    def _assign(self, targets, value):
        for target in targets:
            if isinstance(target, ast.Name):
                if self._is_preset_field(target.id):
                    self._record(value)
                    if isinstance(value, ast.Call) and self._qualified_name(value.func) == "sqlalchemy.Column":
                        for kw in value.keywords:
                            if kw.arg == "default":
                                self._record(kw.value)
                self.values[target.id] = self._strings(value)
                self.imports.pop(target.id, None)

    def visit_Assign(self, node):
        self._assign(node.targets, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        self._assign([node.target], node.value)
        self.generic_visit(node)

    def visit_Dict(self, node):
        for key, value in zip(node.keys, node.values):
            if isinstance(key, ast.Constant) and self._is_preset_field(key.value):
                self._record(value)
        self.generic_visit(node)

    def visit_Call(self, node):
        name = self._qualified_name(node.func)
        position = _POSITIONAL_PRESETS.get(name)
        if position is not None and len(node.args) > position:
            self._record(node.args[position])
        if position is not None or name in _KEYWORD_PRESETS:
            for kw in node.keywords:
                if kw.arg == "preset_name":
                    self._record(kw.value)
        if name == f"{_PRESET_COLUMN}.in_" and node.args:
            self._record(node.args[0])
        self.generic_visit(node)

    def visit_Compare(self, node):
        for left, right in zip((node.left, *node.comparators), node.comparators):
            if self._qualified_name(left) == _PRESET_COLUMN:
                self._record(right)
            if self._qualified_name(right) == _PRESET_COLUMN:
                self._record(left)
        self.generic_visit(node)


def preset_references(source, module, *, package=None):
    visitor = _References(module, package or module.rpartition(".")[0])
    visitor.visit(ast.parse(source, filename=module))
    return sorted(set(visitor.references))
