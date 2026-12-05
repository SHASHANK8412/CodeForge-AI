"""
Post-assembly check: unresolved imports and names across the generated files, right after assembly.

The code agents write the frontend, backend and database in parallel, so the most common defect of an assembled
project is an interface the agents disagree on: `backend/main.py` uses `Depends` without importing it, or imports
`get_db` from `backend/database.py`, which the database agent never defined. Both stop the app from booting, and the
first benchmark run (benchmarks/runs/20261120T082850Z_easy5-local) failed on exactly these two.

This check runs before review and testing, is deterministic (static analysis only; the generated code is never
imported or run), and:

1. finds the defects: ruff's undefined names (F821) and syntax errors, or a narrow ast fallback when ruff is not
   installed, plus the cross-file import check (modules and names that do not exist, shadowed modules);
2. applies only the deterministic repairs of the debug loop (add a known import, re-point an import to the module
   that defines the name, add the session dependency on the existing session factory, ...). Each one is kept only if
   it lowers the number of blocking issues and introduces none; otherwise it is undone on disk;
3. reports what is left. The remaining issues are the quality gate's blocking errors when the tests run, so they go
   to the debug -> patch -> retest loop with their exact file, line and message.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_logger = logging.getLogger("aiforge.validation.assembly_check")

# Issue codes this check is about (others found by the same tools, e.g. JS lint, are the quality gate's business).
_CODES = ("F821", "AIF-unresolved-import", "AIF-missing-name", "AIF-shadowed-module")
MAX_FIXES = 8


def _is_relevant(issue: Dict[str, Any]) -> bool:
    code = str(issue.get("code") or "")
    return code in _CODES or code.startswith("E9") or code == "syntax"


def find_issues(project_dir: Any) -> Tuple[List[Dict[str, Any]], bool]:
    """(blocking import/name issues, whether ruff was available)."""
    from backend.agents.repair_strategies import KNOWN_IMPORTS
    from backend.validation.import_check import local_import_issues, undefined_known_names
    from backend.validation.quality_gate import _python_issues

    project = Path(project_dir).resolve()
    py = _python_issues(project)
    ruff_ok = py is not None
    names = py if ruff_ok else undefined_known_names(project, KNOWN_IMPORTS)
    issues = [i for i in names + local_import_issues(project) if _is_relevant(i)]
    return issues, ruff_ok


def _signature(issue: Dict[str, Any]) -> Tuple[str, str, str]:
    return (issue.get("file") or "", str(issue.get("code") or ""), issue.get("message") or "")


def _strategies(files: Dict[str, str], issues: List[Dict[str, Any]]) -> List[Tuple[str, Callable[[], Dict[str, Optional[str]]]]]:
    from backend.agents import repair_strategies as rs
    return [
        ("add_missing_imports", lambda: rs.fix_undefined_names(files, issues)),
        ("merge_shadowed_module", lambda: rs.fix_shadowed_module(files, issues)),
        ("fix_misplaced_imports", lambda: rs.fix_misplaced_imports(files, issues)),
        ("fix_missing_local_names", lambda: rs.fix_missing_local_names(files, issues)),
        ("add_db_session_dependency", lambda: rs.fix_missing_db_dependency(files, issues)),
    ]


def _write(project: Path, changes: Dict[str, Optional[str]]) -> Dict[str, Optional[str]]:
    """Writes the changes (None deletes) and returns what was there before, for undo."""
    before: Dict[str, Optional[str]] = {}
    for rel, content in changes.items():
        path = (project / rel).resolve()
        if not path.is_relative_to(project):
            raise ValueError(f"path outside the project: {rel}")
        before[rel] = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None
        if content is None:
            if path.is_file():
                path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    return before


def run_assembly_check(project_dir: Any, files: Dict[str, str], max_fixes: int = MAX_FIXES) -> Dict[str, Any]:
    """
    Checks the assembled project on disk and repairs what the deterministic strategies can. Returns
    {"files": the files map with the repairs applied, "issues_found": [...], "fixes": [...], "remaining": [...],
     "ruff": bool, "status": "PASS" | "FIXED" | "ISSUES"}.
    """
    project = Path(project_dir).resolve()
    files = dict(files)
    if not project.is_dir():
        return {"files": files, "issues_found": [], "fixes": [], "remaining": [], "ruff": False, "status": "SKIPPED"}

    issues, ruff_ok = find_issues(project)
    found = list(issues)
    fixes: List[Dict[str, Any]] = []
    tried: set = set()
    from backend.execution.repair_policy import patch_hash

    while issues and len(fixes) < max_fixes:
        progress = False
        for name, strategy in _strategies(files, issues):
            try:
                changes = {k: v for k, v in strategy().items() if v != files.get(k)}
            except Exception as e:  # noqa: BLE001 - a strategy that fails is skipped, never fails the run
                _logger.warning("assembly check: strategy %s failed: %s", name, e)
                continue
            if not changes or patch_hash(changes) in tried:
                continue
            tried.add(patch_hash(changes))
            before = _write(project, changes)
            after, _ = find_issues(project)
            old_sigs, new_sigs = {_signature(i) for i in issues}, {_signature(i) for i in after}
            if len(after) < len(issues) and not (new_sigs - old_sigs):
                resolved = sorted(old_sigs - new_sigs)
                for rel, content in changes.items():
                    if content is None:
                        files.pop(rel, None)
                    else:
                        files[rel] = content
                fixes.append({"strategy": name, "files": sorted(changes),
                              "resolved": [f"{f}: [{c}] {m}" for f, c, m in resolved]})
                issues = after
                progress = True
                break                        # re-run the strategies on the new state of the project
            _write(project, before)          # no net progress (or a new issue): undone
        if not progress:
            break

    status = "PASS" if not found else ("FIXED" if not issues else "ISSUES")
    return {"files": files, "issues_found": found, "fixes": fixes, "remaining": issues, "ruff": ruff_ok,
            "status": status}


def summarize(result: Dict[str, Any]) -> Dict[str, Any]:
    """The part kept in the workflow state and in benchmark records (no file contents)."""
    from backend.validation.quality_gate import format_issues
    return {"status": result["status"], "ruff": result["ruff"], "issues_found": len(result["issues_found"]),
            "fixes": result["fixes"], "remaining": format_issues(result["remaining"], limit=30)}
