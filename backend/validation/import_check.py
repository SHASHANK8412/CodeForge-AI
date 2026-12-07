"""
Cross-file import check for generated Python projects.

Linters check one file at a time, so they miss the most common multi-file defect in generated
projects: imports of project modules that were never written (`from models.session import
Session` with no models/session.py), names that the imported module does not define, and a
module shadowed by a package of the same name (models.py next to models/). These are reported
as blocking errors so the debug loop gets a precise message instead of a collection failure.

The check is static (ast only); it never imports or runs the generated code.
"""

import ast
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

_EXCLUDE = {".venv", "venv", "node_modules", "dist", "build", "__pycache__", ".aiforge_checkpoints", ".git"}


def _py_files(project: Path) -> List[Path]:
    return [p for p in project.rglob("*.py") if not _EXCLUDE & set(p.relative_to(project).parts)]


def _issue(project: Path, path: Path, line: Optional[int], code: str, message: str) -> Dict[str, Any]:
    return {"tool": "imports", "severity": "error", "code": code,
            "file": path.relative_to(project).as_posix(), "line": line, "message": message}


def _resolve(roots: Iterable[Path], dotted: str) -> Optional[Path]:
    """The module file or package directory for a dotted name, searching each import root."""
    parts = dotted.split(".")
    for root in roots:
        base = root.joinpath(*parts)
        if base.is_dir() and any(base.glob("*.py")):
            return base
        if base.with_suffix(".py").is_file():
            return base.with_suffix(".py")
    return None


def _bind_targets(stmts: List[ast.stmt], names: Set[str]) -> bool:
    """Adds the names a block of module-level statements binds; False on a star import (cannot be known).
    Conditional blocks (if/try/with/for/while) count with every branch: a name bound in any branch may exist, so
    it is never reported as missing (no false alarms; a name that is missing on some path is left to the tests)."""
    for node in stmts:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                names.update(n.id for n in ast.walk(t) if isinstance(n, ast.Name))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name == "*":
                    return False
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, (ast.If, ast.While, ast.For, ast.AsyncFor, ast.With, ast.AsyncWith, ast.Try,
                               getattr(ast, "TryStar", ast.Try))):
            if isinstance(node, (ast.For, ast.AsyncFor)):
                names.update(n.id for n in ast.walk(node.target) if isinstance(n, ast.Name))
            if isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if item.optional_vars is not None:
                        names.update(n.id for n in ast.walk(item.optional_vars) if isinstance(n, ast.Name))
            blocks = [getattr(node, f, None) or [] for f in ("body", "orelse", "finalbody")]
            blocks += [h.body for h in getattr(node, "handlers", None) or []]
            for block in blocks:
                if not _bind_targets(block, names):
                    return False
    return True


def _defined_names(module_file: Path) -> Optional[Set[str]]:
    """Top-level names a module defines, or None when it cannot be known (star import, __getattr__)."""
    try:
        tree = ast.parse(module_file.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return None  # reported by ruff
    names: Set[str] = set()
    if not _bind_targets(tree.body, names):
        return None
    return None if "__getattr__" in names else names


def _roots_for(project: Path, path: Path) -> List[Path]:
    """Import roots a file may be run from: the project root, and its top-level app folder
    (generated projects are started either from the root or with `cd backend && uvicorn main:app`)."""
    parts = path.relative_to(project).parts
    return [project] + ([project / parts[0]] if len(parts) > 1 else [])


def local_import_issues(project_dir: Any) -> List[Dict[str, Any]]:
    project = Path(project_dir).resolve()
    files = _py_files(project)
    issues: List[Dict[str, Any]] = []

    # Module shadowed by a package of the same name.
    for f in files:
        pkg = f.with_suffix("")
        if f.name != "__init__.py" and pkg.is_dir() and any(pkg.glob("*.py")):
            issues.append(_issue(project, f, None, "AIF-shadowed-module",
                                 f"`{f.name}` is shadowed by the package `{pkg.name}/`: `import {pkg.name}` "
                                 f"loads {pkg.name}/__init__.py, so nothing in {f.name} is importable"))

    for f in files:
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        roots = _roots_for(project, f)
        # Only names backed by Python code count as local: a "redis/" config folder must not
        # turn `import redis` into a project import.
        local_tops = {p.stem if p.suffix == ".py" else p.name
                      for r in roots for p in r.iterdir()
                      if p.suffix == ".py" or (p.is_dir() and p.name not in _EXCLUDE and any(p.glob("*.py")))}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in local_tops and _resolve(roots, alias.name) is None:
                        issues.append(_issue(project, f, node.lineno, "AIF-unresolved-import",
                                             f"Unresolved local import `{alias.name}`: no such module in the project"))
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    base = f.parent
                    for _ in range(node.level - 1):
                        base = base.parent
                    search, dotted = [base], node.module or ""
                else:
                    if not node.module or node.module.split(".")[0] not in local_tops:
                        continue  # stdlib or third-party: checked when the tests run
                    search, dotted = roots, node.module
                target = _resolve(search, dotted) if dotted else base
                shown = "." * node.level + (node.module or "")
                if target is None:
                    issues.append(_issue(project, f, node.lineno, "AIF-unresolved-import",
                                         f"Unresolved local import `{shown}`: no such module in the project"))
                    continue
                module_file = target / "__init__.py" if target.is_dir() else target
                defined = _defined_names(module_file) if module_file.is_file() else set()
                if defined is None:
                    continue
                for alias in node.names:
                    if alias.name == "*" or alias.name in defined:
                        continue
                    if target.is_dir() and _resolve([target], alias.name):
                        continue  # a submodule of the package
                    issues.append(_issue(project, f, node.lineno, "AIF-missing-name",
                                         f"`{alias.name}` is not defined in local module `{shown}` "
                                         f"({module_file.relative_to(project).as_posix()})"))
    return issues


def _bound_anywhere(tree: ast.AST) -> Set[str]:
    """Every name a file binds in any scope (assignment, def, class, parameter, import, except/with/match target,
    global): used to keep the undefined-name fallback free of false alarms."""
    bound: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bound.update(node.names)
        elif type(node).__name__ in ("MatchAs", "MatchStar") and getattr(node, "name", None):
            bound.add(node.name)
        elif type(node).__name__ == "MatchMapping" and getattr(node, "rest", None):
            bound.add(node.rest)
    return bound


def undefined_known_names(project_dir: Any, known: Iterable[str]) -> List[Dict[str, Any]]:
    """
    Fallback for ruff F821 when ruff is not installed: uses of well-known library names (`Depends`, `HTTPException`,
    `Session`, ...) that the file never binds anywhere. Deliberately narrow: only names in `known` (the ones the
    repair loop knows how to import) and only when the file binds the name in no scope at all, so a local variable
    or parameter of the same name is never reported. The message matches ruff's, so the same repairs apply.
    """
    import builtins
    project = Path(project_dir).resolve()
    known = set(known) - set(dir(builtins))
    issues: List[Dict[str, Any]] = []
    for f in _py_files(project):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        if any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in ast.walk(tree)):
            continue
        bound = _bound_anywhere(tree)
        seen: Set[str] = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in known
                    and node.id not in bound and node.id not in seen):
                seen.add(node.id)
                issues.append({"tool": "names", "severity": "error", "code": "F821",
                               "file": f.relative_to(project).as_posix(), "line": node.lineno,
                               "message": f"Undefined name `{node.id}`"})
    return sorted(issues, key=lambda i: (i["file"], i["line"] or 0))
