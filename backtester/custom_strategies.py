"""Safe AST validator and dynamic loader for user/AI-created custom strategies."""

from __future__ import annotations

import ast
import math
from pathlib import Path
import re
from typing import Any, Callable

from .strategy import BUY, CLOSE, NONE, OrderIntent, Strategy


CUSTOM_KEY_RE = re.compile(r"custom_[a-z][a-z0-9_]{2,48}\Z")

ALLOWED_IMPORTS = {
    "__future__",
    "math",
    "datetime",
    "dataclasses",
    "typing",
    "numpy",
    "pandas",
    "backtester.strategy",
}

BLOCKED_CALLS = {
    "eval",
    "exec",
    "compile",
    "__import__",
    "open",
    "input",
    "breakpoint",
    "globals",
    "locals",
    "vars",
    "dir",
}

BLOCKED_ATTRS = {
    "__subclasses__",
    "__globals__",
    "__builtins__",
    "__code__",
    "__import__",
    "__loader__",
    "__spec__",
}


def custom_strategies_dir(project_dir: str | Path | None = None) -> Path:
    root = Path(project_dir).resolve() if project_dir else Path(__file__).resolve().parents[1]
    return root / "custom_strategies"


def validate_strategy_ast(python_code: str) -> list[str]:
    """Validate syntax, safe imports, blocked builtins, and Strategy subclass presence."""
    if not isinstance(python_code, str) or not python_code.strip():
        raise ValueError("Strategy Python code is empty.")

    try:
        tree = ast.parse(python_code)
    except SyntaxError as exc:
        raise ValueError(f"Python syntax error at line {exc.lineno}: {exc.msg}") from exc

    strategy_classes: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod = alias.name
                if mod not in ALLOWED_IMPORTS:
                    raise ValueError(
                        f"Disallowed import '{mod}'. Allowed imports: {', '.join(sorted(ALLOWED_IMPORTS))}."
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level != 0 or mod not in ALLOWED_IMPORTS:
                raise ValueError(
                    f"Disallowed import from '{mod}'. Allowed imports: {', '.join(sorted(ALLOWED_IMPORTS))}."
                )
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BLOCKED_CALLS:
                raise ValueError(f"Disallowed builtin call '{node.func.id}()' in strategy code.")
        elif isinstance(node, ast.Attribute):
            if node.attr in BLOCKED_ATTRS:
                raise ValueError(f"Disallowed attribute access '.{node.attr}' in strategy code.")
        elif isinstance(node, ast.ClassDef):
            for base in node.bases:
                if isinstance(base, ast.Name) and base.id == "Strategy":
                    strategy_classes.append(node.name)
                elif isinstance(base, ast.Attribute) and base.attr == "Strategy":
                    strategy_classes.append(node.name)

    if not strategy_classes:
        raise ValueError("Strategy code must define a class inheriting from backtester.strategy.Strategy.")

    return strategy_classes


def load_custom_module_dict(python_code: str, filename: str = "<custom_strategy>") -> dict[str, Any]:
    """AST-check and execute custom strategy code into an isolated module dict."""
    validate_strategy_ast(python_code)
    namespace: dict[str, Any] = {
        "__name__": filename,
        "Strategy": Strategy,
        "OrderIntent": OrderIntent,
        "BUY": BUY,
        "SELL": "SELL",
        "NONE": NONE,
        "CLOSE": CLOSE,
        "math": math,
    }
    compiled = compile(ast.parse(python_code, filename=filename), filename, "exec")
    exec(compiled, namespace, namespace)  # noqa: S102 — gated by strict AST import/call allowlist above
    return namespace


def extract_custom_spec_payload(
    python_code: str,
    *,
    filename: str = "<custom_strategy>",
    fallback_key: str | None = None,
) -> dict[str, Any]:
    """Extract normalized spec metadata and builder factory from validated Python code."""
    ns = load_custom_module_dict(python_code, filename=filename)
    meta = ns.get("STRATEGY_SPEC")
    if not isinstance(meta, dict):
        raise ValueError("Strategy code must define a STRATEGY_SPEC dictionary.")

    key = str(meta.get("key") or fallback_key or "").strip()
    if not CUSTOM_KEY_RE.fullmatch(key):
        raise ValueError(
            f"Custom strategy key '{key}' must start with 'custom_' using lowercase letters, digits, or underscores."
        )

    factory: Callable[[dict[str, Any]], object] | None = ns.get("build_strategy")
    if factory is None or not callable(factory):
        cls_candidates = [
            obj for obj in ns.values()
            if isinstance(obj, type) and issubclass(obj, Strategy) and obj is not Strategy
        ]
        if not cls_candidates:
            raise ValueError("Strategy code must export build_strategy(values) or a Strategy subclass.")
        strategy_cls = cls_candidates[0]
        factory = lambda values, _cls=strategy_cls: _cls(**values)

    parameters = dict(meta.get("parameters") or {})
    filters = {str(k): bool(v) for k, v in dict(meta.get("filters") or {}).items()}
    interval = meta.get("required_data_interval", "1min")
    if interval is not None:
        interval = str(interval)

    return {
        "key": key,
        "label": str(meta.get("label") or key),
        "description": str(meta.get("description") or "AI-generated custom strategy."),
        "factory": factory,
        "parameter_defaults": parameters,
        "filter_defaults": filters,
        "required_data_interval": interval,
    }


def load_custom_specs_raw(project_dir: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """Discover and parse all custom_*.py strategies under custom_strategies/."""
    directory = custom_strategies_dir(project_dir)
    if not directory.is_dir():
        return {}
    specs: dict[str, dict[str, Any]] = {}
    for path in sorted(directory.glob("custom_*.py")):
        try:
            payload = extract_custom_spec_payload(
                path.read_text(encoding="utf-8"),
                filename=str(path),
                fallback_key=path.stem,
            )
            specs[payload["key"]] = payload
        except Exception:
            # Skip broken custom drafts rather than breaking built-in strategy catalog
            continue
    return specs
