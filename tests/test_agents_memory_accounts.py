"""
Agent Mode, AI Memory and password reset report only what happened, and each user sees only their own data.
"""

import time

import pytest
from fastapi.testclient import TestClient

from backend.agents.agent_mode_service import AgentModeService, TaskStatus
from backend.memory.ai_memory_service import AIMemoryService


@pytest.fixture(autouse=True)
def _own_stores(tmp_path, monkeypatch):
    """The app-wide memory, agent and account stores point at temporary files."""
    import backend.agents.agent_mode_service as agents
    import backend.auth.service as accounts
    import backend.memory.ai_memory_service as memory
    import backend.routes.agent_mode_routes as agent_routes
    import backend.routes.ai_memory_routes as memory_routes
    mem = AIMemoryService(str(tmp_path / "memory"))
    svc = AgentModeService(str(tmp_path / "agents"), generate=lambda s, p, task="general": f"answer to: {p[:40]}")
    for mod in (memory, memory_routes, agents, agent_routes):
        monkeypatch.setattr(mod, "global_ai_memory_service", mem)
    for mod in (agents, agent_routes):
        monkeypatch.setattr(mod, "global_agent_mode_service", svc)
    monkeypatch.setattr(accounts, "USERS_FILE", tmp_path / "users.json")
    monkeypatch.setattr(accounts, "USERS_DB", {})
    monkeypatch.delenv("AIFORGE_AUTH_MODE", raising=False)
    return svc


def wait(svc, task, user, *states):
    for _ in range(200):
        t = svc.get_task(task.task_id, user)
        if t.status in states and task.task_id not in svc._active:
            return t
        time.sleep(0.02)
    raise AssertionError(f"still {t.status}: {t.error}")


# --- agents ---------------------------------------------------------------------------------------------------------

def test_every_step_is_a_model_answer_and_nothing_is_claimed_to_have_run(tmp_path):
    prompts = []

    def model(system, prompt, task="general"):
        prompts.append((system, prompt))
        return f"model answer {len(prompts)}"
    svc = AgentModeService(str(tmp_path / "a"), generate=model)
    task = wait(svc, svc.launch_task("agent-coding", "Write a slugify function", "alice"), "alice", TaskStatus.WAITING_APPROVAL)
    assert [s.status.value for s in task.steps] == ["COMPLETED", "WAITING_APPROVAL", "PENDING"], "the plan is shown for approval"
    svc.approve_action(task.task_id, "alice", True)
    task = wait(svc, task, "alice", TaskStatus.COMPLETED)
    assert [s.output for s in task.steps] == ["model answer 1", "model answer 2", "model answer 3"]
    assert "model answer 1" in prompts[1][1], "the work follows the approved plan"
    assert task.final_output.startswith("model answer 2") and "nothing was executed" in task.final_output
    assert "never claim that you did" in prompts[0][0]
    assert "100%" not in task.final_output and task.progress_percent == 100


def test_a_model_failure_fails_the_task_visibly(tmp_path):
    def down(*_a, **_k):
        raise RuntimeError("Ollama is not running")
    svc = AgentModeService(str(tmp_path / "a"), generate=down)
    task = wait(svc, svc.launch_task("agent-study", "DBMS plan", "alice"), "alice", TaskStatus.FAILED)
    assert "Ollama is not running" in task.error and task.final_output is None and task.steps[0].error


def test_rejecting_the_plan_stops_the_task(tmp_path):
    svc = AgentModeService(str(tmp_path / "a"), generate=lambda *a, **k: "x")
    task = wait(svc, svc.launch_task("agent-coding", "g", "alice"), "alice", TaskStatus.WAITING_APPROVAL)
    assert svc.approve_action(task.task_id, "alice", False).status == TaskStatus.STOPPED
    assert svc.get_task(task.task_id, "alice").final_output is None


def test_pause_lets_the_current_step_finish_and_resume_continues(tmp_path):
    import threading
    gate, entered = threading.Event(), threading.Event()

    def model(*_a, **_k):
        entered.set()
        gate.wait(5)
        return "x"
    svc = AgentModeService(str(tmp_path / "a"), generate=model)
    task = svc.launch_task("agent-study", "g", "alice")
    assert entered.wait(5)
    svc.pause_task(task.task_id, "alice")
    svc.resume_task(task.task_id, "alice")          # while the step is still being written
    gate.set()
    assert wait(svc, task, "alice", TaskStatus.COMPLETED).final_output


def test_agents_and_tasks_belong_to_their_user_and_survive_a_restart(tmp_path):
    svc = AgentModeService(str(tmp_path / "a"), generate=lambda *a, **k: "x")
    agent = svc.create_custom_agent("alice", "Mine", "d", "g", "be brief")
    task = wait(svc, svc.launch_task(agent.id, "goal", "alice"), "alice", TaskStatus.COMPLETED)
    assert svc.get_agent(agent.id, "bob") is None and svc.launch_task(agent.id, "goal", "bob") is None
    assert svc.get_task(task.task_id, "bob") is None and svc.list_tasks("bob") == []
    assert svc.stop_task(task.task_id, "bob") is None and not svc.delete_custom_agent(agent.id, "bob")
    again = AgentModeService(str(tmp_path / "a"))
    assert [t.task_id for t in again.list_tasks("alice")] == [task.task_id], "no demo task is added"
    assert agent.id in {a.id for a in again.list_agents("alice")} and agent.id not in {a.id for a in again.list_agents("bob")}


# --- memory ---------------------------------------------------------------------------------------------------------

def test_memories_are_private_to_their_user(tmp_path):
    svc = AIMemoryService(str(tmp_path / "m"))
    assert svc.list_memories("alice") == [], "no invented starter memories"
    mine = svc.create_memory("Stack", "Use FastAPI everywhere", user_id="alice", pinned=True)
    assert svc.get_memory(mine.id, "bob") is None and svc.update_memory(mine.id, "bob", title="x") is None
    assert not svc.delete_memory(mine.id, "bob") and svc.clear_all_memory("bob") == 0
    assert svc.smart_recall("FastAPI stack", "bob")["total_recalled"] == 0
    assert svc.smart_recall("FastAPI stack", "alice")["total_recalled"] == 1
    assert [m.title for m in AIMemoryService(str(tmp_path / "m")).list_memories("alice")] == ["Stack"]


def _client(name):
    from backend.main import app
    c = TestClient(app)
    r = c.post("/api/auth/register", json={"name": name, "email": f"{name}@example.test", "password": "test-Pass-123"})
    assert r.status_code == 200, r.text
    c.cookies.clear()
    c.headers["Authorization"] = "Bearer " + r.json()["access_token"]
    return c


def test_the_api_keeps_users_apart(_own_stores):
    alice, bob = _client("alice"), _client("bob")
    mem = alice.post("/api/memory", json={"title": "Stack", "content": "FastAPI"}).json()["memory"]
    assert [m["title"] for m in alice.get("/api/memory/list").json()["memories"]] == ["Stack"]
    assert bob.get("/api/memory/list").json()["memories"] == []
    assert bob.get(f"/api/memory/{mem['id']}").status_code == 404
    assert bob.delete(f"/api/memory/{mem['id']}").status_code == 404
    task = alice.post("/api/agents/tasks/launch", json={"agent_id": "agent-study", "goal": "plan"}).json()["task"]
    assert bob.get(f"/api/agents/tasks/{task['task_id']}").status_code == 404
    assert bob.get("/api/agents/tasks").json()["tasks"] == []
    assert alice.post("/api/agents/tasks/launch", json={"agent_id": "nope", "goal": "x"}).status_code == 404


# --- password reset -------------------------------------------------------------------------------------------------

def test_password_reset_never_claims_a_success_it_did_not_have():
    from backend.auth.service import authenticate_user
    from backend.main import app
    _client("carol")
    c = TestClient(app)
    assert "python -m backend.auth.reset_password" in c.post("/api/auth/forgot-password", json={"email": "carol@example.test"}).json()["message"]
    r = c.post("/api/auth/reset-password", json={"token": "demo_token", "new_password": "hacked-123"})
    assert r.status_code == 501 and "reset_password" in r.json()["detail"]
    assert authenticate_user("carol@example.test", "test-Pass-123") and not authenticate_user("carol@example.test", "hacked-123")


def test_the_reset_command_changes_the_password():
    from backend.auth.reset_password import main
    from backend.auth.service import authenticate_user
    _client("dave")
    answers = iter(["new-Pass-456", "new-Pass-456"])
    assert main(["dave@example.test"], ask=lambda _p: next(answers)) == 0
    assert authenticate_user("dave@example.test", "new-Pass-456") and not authenticate_user("dave@example.test", "test-Pass-123")
    assert main(["nobody@example.test"], ask=lambda _p: "x" * 8) == 1
    answers = iter(["one-Pass-456", "two-Pass-456"])
    assert main(["dave@example.test"], ask=lambda _p: next(answers)) == 1, "the two entries must match"


def test_name_and_password_changes_are_real():
    from backend.auth.service import authenticate_user
    c = _client("erin")
    assert c.put("/api/auth/me", json={"name": "Erin B"}).status_code == 200
    assert c.get("/api/auth/me").json()["name"] == "Erin B"
    wrong = c.post("/api/auth/change-password", json={"current_password": "nope", "new_password": "next-Pass-1"})
    assert wrong.status_code == 400 and authenticate_user("erin@example.test", "test-Pass-123")
    assert c.post("/api/auth/change-password", json={"current_password": "test-Pass-123", "new_password": "next-Pass-1"}).status_code == 200
    assert authenticate_user("erin@example.test", "next-Pass-1") and not authenticate_user("erin@example.test", "test-Pass-123")


def test_an_unreadable_account_file_is_never_overwritten(tmp_path, monkeypatch):
    import backend.auth.service as accounts
    broken = tmp_path / "broken.json"
    broken.write_text('[{"id": "usr_1", "email"', encoding="utf-8")
    monkeypatch.setattr(accounts, "USERS_FILE", broken)
    with pytest.raises(ValueError):
        accounts.register_user("Mallory", "m@example.test", "test-Pass-123")
    assert broken.read_text(encoding="utf-8") == '[{"id": "usr_1", "email"', "every account used to be lost here"
