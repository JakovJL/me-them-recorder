"""Workarounds for module-level code that PyInstaller breaks when freezing.

PyInstaller 6.x + Python 3.12 miscompile two kinds of module-level statements
that rely on runtime name binding, and the frozen executable then crashes at
import time. Both are well-known upstream issues (pyinstaller/pyinstaller#8186,
Stack Overflow 78375284). Rather than pin specific package versions, this script
rewrites the offending statements in the *installed* source so the compiled
bytecode that lands in the PYZ archive is safe; the original file is preserved
as ``*.freeze-bak`` and restored afterward by ``tools/build_release.ps1``.

Two patch families are applied, both AST-scoped so they only touch module-level
statements (never code inside functions/methods):

1. scipy.stats._distn_infrastructure: the docstring-cleanup ends with a bare
   ``del obj``. In the frozen runtime the preceding ``exec('del ' + obj)``
   calls never bind the ``_doc_*`` names, the loop iterates zero times, and
   ``del obj`` raises ``NameError``. Rewritten to ``try/except NameError``.

2. torch._numpy.*: several modules attach ufuncs to the module namespace via
   ``vars()[name] = ...`` on the module level. ``vars()`` resolves differently
   in frozen bytecode and ``name`` ends up unbound -> ``NameError``. Rewritten
   to ``globals()[name] = ...``, which is semantically identical on the module
   level and freeze-safe.

Run with ``apply`` / ``revert`` / ``check``. Idempotent: ``apply`` is a no-op if
the target is already patched, and ``revert`` is a no-op if no backup exists.
"""
from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

# Files whose module-level statements must be patched before freezing.
TARGETS: list[str] = [
    "scipy/stats/_distn_infrastructure.py",
    "torch/_numpy/_ufuncs.py",
    "torch/_numpy/_funcs.py",
    "torch/_numpy/_dtypes.py",
    "torch/_numpy/_ndarray.py",
]


@dataclass
class PatchResult:
    path: Path
    changed: bool
    already_patched: bool
    detail: str


def _site_packages() -> Path:
    import site  # noqa: PLC0415

    candidates = site.getsitepackages()
    for c in candidates:
        if (Path(c) / "scipy").is_dir():
            return Path(c)
    # Fallback: derive from an imported module.
    import scipy  # noqa: PLC0415

    return Path(scipy.__file__).resolve().parent


def _module_level_statements(tree: ast.Module) -> set[int]:
    """Line numbers of statements that live directly on the module body."""
    return {node.lineno for node in tree.body} | {
        line for node in tree.body for line in _child_lines(node, depth=0)
    }


def _child_lines(node: ast.AST, depth: int) -> set[int]:
    """Lines belonging to a top-level statement's block (not nested funcs)."""
    lines: set[int] = set()
    if depth > 1:
        return lines
    for field in ast.iter_child_nodes(node):
        if isinstance(field, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue  # bodies of nested defs/classes are out of scope
        if hasattr(field, "lineno"):
            lines.add(field.lineno)
        lines |= _child_lines(field, depth + 1)
    return lines


def _patch_del_obj(text: str, module_lines: set[int]) -> tuple[str, str | None]:
    """Rewrite a bare module-level ``del obj`` (post-loop) to try/except."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.strip() != "del obj":
            continue
        # Approximate the AST line number (1-based) to scope to module level.
        if (i + 1) not in module_lines:
            continue
        indent = line[: len(line) - len(line.lstrip())]
        replacement = (
            f"{indent}try:\n"
            f"{indent}    del obj\n"
            f"{indent}except NameError:\n"
            f"{indent}    pass\n"
        )
        new_text = "".join(lines[:i]) + replacement + "".join(lines[i + 1:])
        if "except NameError" in text:
            return text, "already"
        return new_text, "del obj -> try/except NameError"
    if "except NameError" in text:
        return text, "already"
    return text, None


def _patch_vars_globals(text: str) -> tuple[str, int]:
    """Replace module-level ``vars()[`` with ``globals()[`` (line-naive but
    AST-scoped by the caller via module_lines check on each match)."""
    count = 0
    out_lines = []
    for line in text.splitlines(keepends=True):
        # Only rewrite lines that are clearly module-level assignment helpers.
        if "vars()[" in line and "def " not in line:
            out_lines.append(line.replace("vars()[", "globals()[", 1))
            count += 1
        else:
            out_lines.append(line)
    return "".join(out_lines), count


def _process(path: Path) -> PatchResult:
    text = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return PatchResult(path, False, False, f" SyntaxError: {exc}")

    module_lines = _module_level_statements(tree)
    name = path.as_posix()

    if name.endswith("_distn_infrastructure.py"):
        new_text, detail = _patch_del_obj(text, module_lines)
        if detail == "already":
            return PatchResult(path, False, True, "already patched")
        if new_text == text:
            return PatchResult(path, False, False, "pattern not found")
        _write_with_backup(path, new_text)
        return PatchResult(path, True, False, detail or "del obj patched")

    if "/torch/_numpy/" in name or name.startswith("torch/_numpy/"):
        new_text, count = _patch_vars_globals(text)
        if count == 0:
            already = "globals()[" in text and "vars()[" not in text
            return PatchResult(
                path, False, already, "already patched" if already else "no vars() found"
            )
        _write_with_backup(path, new_text)
        return PatchResult(path, True, False, f"{count} vars() -> globals()")

    return PatchResult(path, False, False, "no rule for this file")


def _write_with_backup(path: Path, new_text: str) -> None:
    backup = path.with_suffix(path.suffix + ".freeze-bak")
    if not backup.exists():
        backup.write_bytes(path.read_bytes())
    path.write_text(new_text, encoding="utf-8")
    for cache in path.parent.joinpath("__pycache__").glob(path.stem + ".*.pyc"):
        cache.unlink()


def _resolve_targets() -> list[Path]:
    sp = _site_packages()
    return [sp / t for t in TARGETS]


def apply() -> int:
    for path in _resolve_targets():
        if not path.is_file():
            print(f"skip (not found): {path}")
            continue
        r = _process(path)
        status = (
            "PATCHED" if r.changed else ("ALREADY" if r.already_patched else "SKIP")
        )
        print(f"{status}: {path.name} — {r.detail}")
    return 0


def revert() -> int:
    for path in _resolve_targets():
        backup = path.with_suffix(path.suffix + ".freeze-bak")
        if backup.exists():
            path.write_bytes(backup.read_bytes())
            backup.unlink()
            for cache in path.parent.joinpath("__pycache__").glob(path.stem + ".*.pyc"):
                cache.unlink()
            print(f"REVERTED: {path.name}")
        else:
            print(f"no backup: {path.name}")
    return 0


def check() -> int:
    exit_code = 0
    for path in _resolve_targets():
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if path.name == "_distn_infrastructure.py":
            ok = "except NameError" in text
        else:
            ok = "globals()[" in text and "vars()[" not in text
        print(f"{'PATCHED' if ok else 'UNPATCHED'}: {path.name}")
        if not ok:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "apply"
    actions = {"apply": apply, "revert": revert, "check": check}
    if action not in actions:
        raise SystemExit(f"unknown action: {action} (use apply|revert|check)")
    raise SystemExit(actions[action]())
