"""
Post-assembly import/name check (backend/validation/assembly_check.py).

The two fixtures reproduce the build failures of the first benchmark run
(benchmarks/runs/20261120T082850Z_easy5-local): todo-basic's backend used `Depends` without importing it, and
notes-sqlite's backend imported `get_db` from a database module that only defined `SessionLocal`.
"""
import ast

import pytest

from backend.agents.repair_strategies import KNOWN_IMPORTS, fix_missing_db_dependency, propose_repairs
from backend.validation import assembly_check, quality_gate
from backend.validation.assembly_check import run_assembly_check
from backend.validation.import_check import local_import_issues, undefined_known_names


def _write(root, files):
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return dict(files)


TODO_BASIC = {
    "backend/__init__.py": "",
    "backend/database.py": (
        "from sqlalchemy import create_engine\n"
        "from sqlalchemy.orm import sessionmaker\n\n"
        "engine = create_engine('sqlite:///./todo.db')\n"
        "SessionLocal = sessionmaker(bind=engine)\n\n\n"
        "def get_db():\n    db = SessionLocal()\n    try:\n        yield db\n    finally:\n        db.close()\n"
    ),
    "backend/main.py": (
        "from fastapi import FastAPI, HTTPException\n"
        "from backend.database import get_db\n\n"
        "app = FastAPI()\n\n\n"
        "@app.get('/todos/{todo_id}')\n"
        "def read_todo(todo_id: int, db=Depends(get_db)):\n"
        "    raise HTTPException(status_code=404)\n"
    ),
}

NOTES_SQLITE = {
    "backend/__init__.py": "",
    "backend/database.py": (
        "import os\n"
        "from sqlalchemy import create_engine\n"
        "from sqlalchemy.orm import sessionmaker, declarative_base\n\n"
        "DATABASE_URL = os.getenv('DATABASE_URL', 'sqlite:///./notes.db')\n"
        "if DATABASE_URL.startswith('sqlite'):\n"
        "    engine = create_engine(DATABASE_URL, connect_args={'check_same_thread': False})\n"
        "else:\n"
        "    engine = create_engine(DATABASE_URL)\n"
        "SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)\n"
        "Base = declarative_base()\n"
    ),
    "backend/main.py": (
        "from fastapi import FastAPI, Depends\n"
        "from sqlalchemy.orm import Session\n"
        "from backend.database import get_db, engine, Base\n\n"
        "Base.metadata.create_all(bind=engine)\n"
        "app = FastAPI()\n\n\n"
        "@app.get('/notes')\n"
        "def list_notes(db: Session = Depends(get_db)):\n"
        "    return []\n"
    ),
}


def _codes(issues):
    return {(i["file"], i["code"]) for i in issues}


def test_missing_name_found_in_module_with_conditional_definitions(tmp_path):
    # database.py binds `engine` inside an if/else: that used to make the module "unknowable", so the missing
    # get_db went unreported until the app failed to boot.
    _write(tmp_path, NOTES_SQLITE)
    issues = local_import_issues(tmp_path)
    assert _codes(issues) == {("backend/main.py", "AIF-missing-name")}
    assert "`get_db` is not defined" in issues[0]["message"]


def test_names_bound_in_any_branch_count_as_defined(tmp_path):
    _write(tmp_path, {
        "pkg/__init__.py": "",
        "pkg/conf.py": "try:\n    import ujson as json\nexcept ImportError:\n    json = None\nif True:\n    A = 1\nelse:\n    B = 2\n",
        "main.py": "from pkg.conf import json, A, B\n",
    })
    assert local_import_issues(tmp_path) == []


def test_undefined_name_fallback_is_narrow(tmp_path):
    _write(tmp_path, {
        "a.py": "from fastapi import FastAPI\napp = FastAPI()\n\n@app.get('/')\ndef f(x=Depends(lambda: 1)):\n    return status\n",
        # a parameter, a local and an attribute named like library names are not reported
        "b.py": "def g(status, Query=None):\n    Session = 1\n    return status, Session, Query, obj.Depends\n",
        "c.py": "from fastapi import *\nDepends\n",          # star import: cannot be judged
    })
    found = {(i["file"], i["message"]) for i in undefined_known_names(tmp_path, KNOWN_IMPORTS)}
    assert found == {("a.py", "Undefined name `Depends`"), ("a.py", "Undefined name `status`")}


@pytest.mark.parametrize("ruff", [True, False], ids=["ruff", "no-ruff-fallback"])
def test_todo_basic_missing_depends_is_fixed_after_assembly(tmp_path, monkeypatch, ruff):
    if not ruff:
        monkeypatch.setattr(quality_gate, "_python_issues", lambda project: None)
    files = _write(tmp_path, TODO_BASIC)
    result = run_assembly_check(tmp_path, files)
    assert result["status"] == "FIXED"
    assert result["ruff"] is ruff
    assert [f["strategy"] for f in result["fixes"]] == ["add_missing_imports"]
    main = (tmp_path / "backend/main.py").read_text()
    assert "from fastapi import Depends" in main and result["files"]["backend/main.py"] == main
    assert result["remaining"] == []


def test_notes_sqlite_missing_get_db_is_added_on_the_session_factory(tmp_path):
    files = _write(tmp_path, NOTES_SQLITE)
    result = run_assembly_check(tmp_path, files)
    assert result["status"] == "FIXED", result
    assert [f["strategy"] for f in result["fixes"]] == ["add_db_session_dependency"]
    db = (tmp_path / "backend/database.py").read_text()
    tree = ast.parse(db)
    assert any(isinstance(n, ast.FunctionDef) and n.name == "get_db" for n in tree.body)
    assert "db = SessionLocal()" in db and "db.close()" in db
    # the module still has everything it had
    assert db.startswith(NOTES_SQLITE["backend/database.py"].rstrip())


def test_import_repointed_when_another_module_defines_the_name(tmp_path):
    files = _write(tmp_path, {
        **NOTES_SQLITE,
        "backend/deps.py": "from backend.database import SessionLocal\n\n\ndef get_db():\n    db = SessionLocal()\n    try:\n        yield db\n    finally:\n        db.close()\n",
    })
    result = run_assembly_check(tmp_path, files)
    assert result["status"] == "FIXED"
    assert [f["strategy"] for f in result["fixes"]] == ["fix_missing_local_names"]
    assert "from backend.deps import get_db" in (tmp_path / "backend/main.py").read_text()
    assert "def get_db" not in (tmp_path / "backend/database.py").read_text()


def test_unfixable_issue_is_left_for_the_repair_loop_and_disk_is_unchanged(tmp_path):
    files = _write(tmp_path, {
        "backend/__init__.py": "",
        "backend/database.py": "ENGINE = None\n",          # no session factory: nothing to build get_db on
        "backend/main.py": "from backend.database import get_db\nfrom backend.models import Note\n",
    })
    result = run_assembly_check(tmp_path, files)
    assert result["status"] == "ISSUES" and result["fixes"] == []
    assert _codes(result["remaining"]) == {("backend/main.py", "AIF-missing-name"), ("backend/main.py", "AIF-unresolved-import")}
    for rel, content in files.items():
        assert (tmp_path / rel).read_text() == content
    summary = assembly_check.summarize(result)
    assert summary["issues_found"] == 2 and len(summary["remaining"]) == 2
    # the same issues are blocking quality-gate errors, which the debug loop receives
    gate = quality_gate.run_quality_gate(tmp_path)
    assert {("backend/main.py", "AIF-missing-name"), ("backend/main.py", "AIF-unresolved-import")} <= _codes(gate["errors"])


def test_a_fix_that_adds_an_issue_is_undone(tmp_path, monkeypatch):
    files = _write(tmp_path, TODO_BASIC)
    bad = {"backend/main.py": TODO_BASIC["backend/main.py"].replace("from fastapi import FastAPI, HTTPException",
                                                                     "from fastapi import FastAPI, HTTPException, Depends\nfrom backend.nope import x")}
    monkeypatch.setattr(assembly_check, "_strategies", lambda files, issues: [("bad", lambda: bad)])
    result = run_assembly_check(tmp_path, files)
    assert result["fixes"] == [] and result["status"] == "ISSUES"
    assert (tmp_path / "backend/main.py").read_text() == TODO_BASIC["backend/main.py"]


def test_clean_project_passes(tmp_path):
    files = _write(tmp_path, {**NOTES_SQLITE, "backend/database.py": NOTES_SQLITE["backend/database.py"]
                              + "\n\ndef get_db():\n    db = SessionLocal()\n    try:\n        yield db\n    finally:\n        db.close()\n"})
    result = run_assembly_check(tmp_path, files)
    assert result["status"] == "PASS" and result["issues_found"] == [] and result["files"] == files


def test_db_dependency_strategy_is_offered_in_the_debug_loop():
    files = {k: v for k, v in NOTES_SQLITE.items()}
    errors = [{"file": "backend/main.py", "code": "AIF-missing-name", "severity": "error",
               "message": "`get_db` is not defined in local module `backend.database` (backend/database.py)"}]
    assert set(fix_missing_db_dependency(files, errors)) == {"backend/database.py"}
    strategy, changes = propose_repairs(files, "", errors)
    assert strategy == "add_db_session_dependency" and set(changes) == {"backend/database.py"}
    # an async session factory gets the async dependency
    files["backend/database.py"] = "from sqlalchemy.ext.asyncio import async_sessionmaker\nAsyncSessionLocal = async_sessionmaker()\n"
    fixed = fix_missing_db_dependency(files, errors)["backend/database.py"]
    assert "async def get_db" in fixed and "async with AsyncSessionLocal() as session" in fixed
