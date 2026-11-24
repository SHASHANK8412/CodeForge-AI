"""
AIForge Agent Mode: a goal worked through by the local model in visible steps.

Plan -> (optional approval of the plan) -> Work -> Review -> Result. Every step is one call to the local model
(backend.services.llm) and shows that answer and its measured duration; a model failure fails the task. Agents write
text - they run no tools and execute nothing, and the review step says so. Agents and tasks belong to the user who
created them; the built-in agents are shared.
"""

import json
import time
import uuid
import threading
import logging
from typing import Any, Callable, Dict, List, Optional
from enum import Enum
from pydantic import BaseModel, Field
from pathlib import Path

from backend.memory.ai_memory_service import global_ai_memory_service

_logger = logging.getLogger("aiforge.agents.agent_mode_service")


class TaskStatus(str, Enum):
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    STOPPED = "STOPPED"


class StepPhase(str, Enum):
    UNDERSTAND = "UNDERSTAND"
    PLAN = "PLAN"
    EXECUTE = "EXECUTE"
    VERIFY = "VERIFY"
    FINAL_RESULT = "FINAL_RESULT"


class StepStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    SKIPPED = "SKIPPED"


class AgentStep(BaseModel):
    step_id: str
    name: str
    phase: StepPhase = StepPhase.EXECUTE
    status: StepStatus = StepStatus.PENDING
    tool_used: Optional[str] = None
    tool_input: Optional[str] = None
    output: Optional[str] = None
    duration_ms: int = 0
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    error: Optional[str] = None


class ApprovalRequest(BaseModel):
    approval_id: str = Field(default_factory=lambda: f"appr_{uuid.uuid4().hex[:8]}")
    action_type: str
    description: str
    risk_level: str = "MEDIUM"  # LOW, MEDIUM, HIGH
    target_resource: Optional[str] = None
    proposed_payload: Optional[Dict[str, Any]] = None


class AgentDefinition(BaseModel):
    id: str
    name: str
    template_type: str  # coding, study, research, resume, data_analyst, creative, custom
    user_id: Optional[str] = None  # None: a built-in agent, available to everyone
    description: str
    goal_placeholder: str
    system_instructions: str
    tools: List[str] = Field(default_factory=list)
    requires_human_approval: bool = False
    memory_access: bool = True
    project_access: bool = True
    max_steps: int = 6
    timeout_seconds: int = 300
    icon: str = "🤖"
    badge_color: str = "violet"
    created_at: str = Field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))


class AgentTaskRun(BaseModel):
    user_id: str
    error: Optional[str] = None
    task_id: str = Field(default_factory=lambda: f"task_{uuid.uuid4().hex[:10]}")
    agent_id: str
    agent_name: str
    template_type: str
    goal: str
    project_id: Optional[str] = None
    status: TaskStatus = TaskStatus.RUNNING
    progress_percent: int = 0
    steps: List[AgentStep] = Field(default_factory=list)
    pending_approval: Optional[ApprovalRequest] = None
    plan_approved: bool = False
    memory_context: str = ""
    final_output: Optional[str] = None
    recalled_memory_count: int = 0
    execution_time_seconds: float = 0.0
    created_at: str = Field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))
    updated_at: str = Field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))


# Built-in Agent Templates
BUILTIN_TEMPLATES: List[AgentDefinition] = [
    AgentDefinition(
        id="agent-coding",
        name="Coding Agent",
        template_type="coding",
        description="Plans and writes code for your goal, then reviews its own answer. It does not run the code: use New Project to build and test an app.",
        goal_placeholder="e.g. Build an async task queue worker with Redis and FastAPI",
        system_instructions="You are a senior software engineer. Work out the requirements, plan the structure and write complete, correct code with a short explanation.",
        tools=["Memory Recall"],
        requires_human_approval=True,
        memory_access=True,
        project_access=True,
        max_steps=3,
        icon="💻",
        badge_color="violet"
    ),
    AgentDefinition(
        id="agent-study",
        name="Study & Exam Agent",
        template_type="study",
        description="Breaks a subject into a study plan, notes and practice questions.",
        goal_placeholder="e.g. Build me a 5-day study plan for my DBMS exam with quizzes",
        system_instructions="You are an expert tutor. Break the subject down, explain the key ideas and write practice questions with answers.",
        tools=["Memory Recall"],
        requires_human_approval=False,
        memory_access=True,
        project_access=False,
        max_steps=3,
        icon="📚",
        badge_color="cyan"
    ),
    AgentDefinition(
        id="agent-research",
        name="Deep Research Agent",
        template_type="research",
        description="Compares options and trade-offs from what the model knows (it cannot search the web).",
        goal_placeholder="e.g. Compare Apache Kafka vs RabbitMQ vs Redpanda for event streaming",
        system_instructions="You are a principal engineer. Compare the options, state the trade-offs and say what you are unsure about and what should be checked.",
        tools=["Memory Recall"],
        requires_human_approval=False,
        memory_access=True,
        project_access=True,
        max_steps=3,
        icon="🔬",
        badge_color="indigo"
    ),
    AgentDefinition(
        id="agent-resume",
        name="Resume & Career Agent",
        template_type="resume",
        description="Improves the resume text you paste in, and lists gaps against a job description.",
        goal_placeholder="e.g. Optimize my resume for Senior Full-Stack Engineer at Stripe",
        system_instructions="You are a career coach. Improve the wording the user gives you and list gaps. Never invent achievements, employers or numbers; mark where the user should add a real figure.",
        tools=["Memory Recall"],
        requires_human_approval=False,
        memory_access=True,
        project_access=False,
        max_steps=3,
        icon="📄",
        badge_color="amber"
    ),
    AgentDefinition(
        id="agent-data-analyst",
        name="Data Analyst Agent",
        template_type="data_analyst",
        description="Suggests how to analyse a dataset you describe, with queries and charts to try (it does not read or run data).",
        goal_placeholder="e.g. Analyze user churn cohort retention data and identify bottlenecks",
        system_instructions="You are a data analyst. Propose hypotheses, queries, checks and charts. Never state a result you have not been given.",
        tools=["Memory Recall"],
        requires_human_approval=True,
        memory_access=True,
        project_access=True,
        max_steps=3,
        icon="📈",
        badge_color="emerald"
    ),
    AgentDefinition(
        id="agent-creative",
        name="Creative & Product Agent",
        template_type="creative",
        description="Brainstorms concepts, personas, copy and a short product brief.",
        goal_placeholder="e.g. Brainstorm a gamified developer onboarding workflow for our SaaS",
        system_instructions="You are a product writer. Offer distinct concepts, the audience each suits, and clear copy.",
        tools=["Memory Recall"],
        requires_human_approval=False,
        memory_access=True,
        project_access=True,
        max_steps=3,
        icon="🎨",
        badge_color="pink"
    )
]


_PHASES = (
    (StepPhase.PLAN, "Plan the work"),
    (StepPhase.EXECUTE, "Do the work"),
    (StepPhase.VERIFY, "Review the result (model self-review; nothing is executed)"),
)
_MAX_TASKS_PER_USER = 200


class AgentModeService:
    def __init__(self, storage_dir: Optional[str] = None, generate: Optional[Callable[..., str]] = None):
        self.storage_dir = Path(storage_dir) if storage_dir else Path(__file__).resolve().parent.parent / "data" / "agents"
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.agents_file = self.storage_dir / "agents_registry.json"
        self.tasks_file = self.storage_dir / "agent_tasks.json"
        self._generate = generate
        self._lock = threading.RLock()
        self._agents: Dict[str, AgentDefinition] = {t.id: t for t in BUILTIN_TEMPLATES}
        self._tasks: Dict[str, AgentTaskRun] = {}
        self._active: set = set()          # tasks with a worker thread; changed only under the lock
        self._load()

    def _load(self):
        for path, model, store in ((self.agents_file, AgentDefinition, self._agents), (self.tasks_file, AgentTaskRun, self._tasks)):
            try:
                items = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
            except (OSError, ValueError) as e:
                _logger.error("Could not read %s: %s", path.name, e)
                continue
            for item in items:
                if not item.get("user_id"):
                    continue              # demo tasks and unowned records from earlier versions belong to nobody
                try:
                    rec = model(**item)
                except ValueError:
                    continue
                if model is AgentTaskRun and rec.status == TaskStatus.RUNNING:
                    rec.status, rec.error = TaskStatus.STOPPED, "Interrupted: AIForge was restarted"
                store[rec.id if model is AgentDefinition else rec.task_id] = rec

    def _write(self, path: Path, records: list):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps([r.model_dump(mode="json") for r in records], indent=2), encoding="utf-8")
        tmp.replace(path)

    def _save_agents(self):
        with self._lock:
            self._write(self.agents_file, [a for a in self._agents.values() if a.user_id])

    def _save_tasks(self):
        with self._lock:
            self._write(self.tasks_file, list(self._tasks.values()))

    # Agents -------------------------------------------------------------------------------------------------------
    def list_agents(self, user_id: str) -> List[AgentDefinition]:
        return [a for a in self._agents.values() if a.user_id in (None, user_id)]

    def get_agent(self, agent_id: str, user_id: str) -> Optional[AgentDefinition]:
        agent = self._agents.get(agent_id)
        return agent if agent is not None and agent.user_id in (None, user_id) else None

    def create_custom_agent(self, user_id: str, name: str, description: str, goal_placeholder: str,
                            system_instructions: str, requires_human_approval: bool = False,
                            memory_access: bool = True, project_access: bool = True) -> AgentDefinition:
        agent = AgentDefinition(
            id=f"agent-{uuid.uuid4().hex[:8]}", user_id=user_id, name=name.strip(), template_type="custom",
            description=description.strip(), goal_placeholder=goal_placeholder.strip(),
            system_instructions=system_instructions.strip(), tools=["Memory Recall"] if memory_access else [],
            requires_human_approval=requires_human_approval, memory_access=memory_access, project_access=project_access,
            max_steps=len(_PHASES), icon="⚡", badge_color="amber")
        with self._lock:
            self._agents[agent.id] = agent
            self._save_agents()
        return agent

    def delete_custom_agent(self, agent_id: str, user_id: str) -> bool:
        with self._lock:
            agent = self._agents.get(agent_id)
            if agent is None or not agent.user_id or agent.user_id != user_id:
                return False
            del self._agents[agent_id]
            self._save_agents()
        return True

    # Tasks --------------------------------------------------------------------------------------------------------
    def list_tasks(self, user_id: str, status: Optional[str] = None, project_id: Optional[str] = None) -> List[AgentTaskRun]:
        tasks = [t for t in self._tasks.values() if t.user_id == user_id]
        if status:
            tasks = [t for t in tasks if t.status.value.upper() == status.upper()]
        if project_id:
            tasks = [t for t in tasks if t.project_id == project_id]
        return sorted(tasks, key=lambda t: t.created_at, reverse=True)

    def get_task(self, task_id: str, user_id: str) -> Optional[AgentTaskRun]:
        task = self._tasks.get(task_id)
        return task if task is not None and user_id and task.user_id == user_id else None

    def launch_task(self, agent_id: str, goal: str, user_id: str, project_id: Optional[str] = None,
                    memory_enabled: bool = True) -> Optional[AgentTaskRun]:
        agent = self.get_agent(agent_id, user_id)
        if agent is None:
            return None
        recalled = []
        if memory_enabled and agent.memory_access:
            recalled = global_ai_memory_service.smart_recall(user_prompt=goal, user_id=user_id, project_id=project_id,
                                                             limit=4).get("recalled_memories", [])
        task = AgentTaskRun(
            user_id=user_id, agent_id=agent.id, agent_name=agent.name, template_type=agent.template_type, goal=goal.strip(),
            project_id=project_id, status=TaskStatus.RUNNING, recalled_memory_count=len(recalled),
            steps=[AgentStep(step_id=f"step-{i}", name=name, phase=phase) for i, (phase, name) in enumerate(_PHASES, 1)])
        if recalled:
            task.steps[0].tool_used = "Memory Recall"
            task.memory_context = "\n".join(f"- {m['title']}: {m['content']}" for m in recalled)
        with self._lock:
            self._tasks[task.task_id] = task
            mine = self.list_tasks(user_id)
            for old in mine[_MAX_TASKS_PER_USER:]:
                self._tasks.pop(old.task_id, None)
            self._save_tasks()
        self._start(task)
        return task

    def _start(self, task: AgentTaskRun):
        with self._lock:
            if task.task_id in self._active:
                return                          # its worker is still writing a step and will carry on
            self._active.add(task.task_id)
        threading.Thread(target=self._work, args=(task,), daemon=True, name=f"agent-{task.task_id}").start()

    def _work(self, task: AgentTaskRun):
        try:
            self._run(task, self.get_agent(task.agent_id, task.user_id))
        finally:
            with self._lock:
                self._active.discard(task.task_id)

    def _ask(self, system: str, prompt: str, phase: StepPhase) -> str:
        generate = self._generate
        if generate is None:
            from backend.services.llm import generate_text as generate
        return generate(system, prompt, task="coding" if phase == StepPhase.EXECUTE else "general")

    def _run(self, task: AgentTaskRun, agent: Optional[AgentDefinition]):
        started = time.time() - task.execution_time_seconds
        if agent is None:
            task.status, task.error = TaskStatus.FAILED, "The agent was deleted"
            self._save_tasks()
            return
        system = (f"{agent.system_instructions}\n\nYou work only by writing. You cannot run code, tests, searches or tools, so "
                  "never claim that you did, and never invent measurements or scores.")
        memory = f"\n\nWhat the user asked you to remember:\n{task.memory_context}" if task.memory_context else ""
        for idx, step in enumerate(task.steps):
            if step.status == StepStatus.COMPLETED:
                continue
            with self._lock:
                if task.status != TaskStatus.RUNNING:
                    self._active.discard(task.task_id)
                    return
                if agent.requires_human_approval and step.phase == StepPhase.EXECUTE and not task.plan_approved:
                    task.status, step.status = TaskStatus.WAITING_APPROVAL, StepStatus.WAITING_APPROVAL
                    task.pending_approval = ApprovalRequest(action_type="Continue with this plan",
                                                            description="Review the plan above before the agent does the work.",
                                                            risk_level="LOW", target_resource=task.project_id)
                    self._active.discard(task.task_id)
                    self._save_tasks()
                    return
                step.status, step.started_at = StepStatus.RUNNING, time.strftime("%H:%M:%S")
                self._save_tasks()
            done = {s.phase: s.output or "" for s in task.steps}
            prompt = f"Goal: {task.goal}{memory}\n\n" + {
                StepPhase.PLAN: "Write a short numbered plan for reaching this goal. State any assumption you make.",
                StepPhase.EXECUTE: f"Your plan:\n{done.get(StepPhase.PLAN, '')}\n\nNow produce the complete result for the goal.",
                StepPhase.VERIFY: f"The result:\n{done.get(StepPhase.EXECUTE, '')}\n\nReview it against the goal: what is right, what is "
                                  "missing or uncertain, and what the user should check or run themselves.",
            }[step.phase]
            t0 = time.time()
            try:
                answer = self._ask(system, prompt, step.phase)
            except Exception as e:  # noqa: BLE001 - whatever the model call raised, the task failed visibly
                step.status, step.error = StepStatus.FAILED, str(e)[:500]
                task.status, task.error = TaskStatus.FAILED, f"The local model did not answer: {str(e)[:300]}"
                self._finish(task, started)
                return
            step.output, step.duration_ms = answer.strip(), int((time.time() - t0) * 1000)
            step.status, step.completed_at = StepStatus.COMPLETED, time.strftime("%H:%M:%S")
            task.progress_percent = int((idx + 1) / len(task.steps) * 100)
            self._finish(task, started)
        with self._lock:
            if task.status == TaskStatus.RUNNING:
                out = {s.phase: s.output or "" for s in task.steps}
                task.final_output = (f"{out[StepPhase.EXECUTE]}\n\n---\n\n### Review (by the model; nothing was executed)\n\n"
                                     f"{out[StepPhase.VERIFY]}")
                task.status = TaskStatus.COMPLETED
                self._finish(task, started)

    def _finish(self, task: AgentTaskRun, started: float):
        task.execution_time_seconds = round(time.time() - started, 2)
        task.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self._save_tasks()

    # Controls -----------------------------------------------------------------------------------------------------
    def pause_task(self, task_id: str, user_id: str) -> Optional[AgentTaskRun]:
        """The step being written finishes; the next one does not start."""
        with self._lock:
            task = self.get_task(task_id, user_id)
            if task and task.status == TaskStatus.RUNNING:
                task.status = TaskStatus.PAUSED
                self._save_tasks()
        return task

    def resume_task(self, task_id: str, user_id: str) -> Optional[AgentTaskRun]:
        with self._lock:
            task = self.get_task(task_id, user_id)
            if not task or task.status != TaskStatus.PAUSED:
                return task
            task.status = TaskStatus.RUNNING
            self._save_tasks()
        self._start(task)
        return task

    def stop_task(self, task_id: str, user_id: str) -> Optional[AgentTaskRun]:
        with self._lock:
            task = self.get_task(task_id, user_id)
            if task and task.status in (TaskStatus.RUNNING, TaskStatus.PAUSED, TaskStatus.WAITING_APPROVAL):
                task.status, task.pending_approval = TaskStatus.STOPPED, None
                self._save_tasks()
        return task

    def approve_action(self, task_id: str, user_id: str, approved: bool = True) -> Optional[AgentTaskRun]:
        with self._lock:
            task = self.get_task(task_id, user_id)
            if not task or task.status != TaskStatus.WAITING_APPROVAL:
                return task
            task.pending_approval = None
            task.plan_approved = approved
            task.status = TaskStatus.RUNNING if approved else TaskStatus.STOPPED
            for step in task.steps:
                if step.status == StepStatus.WAITING_APPROVAL:
                    step.status = StepStatus.PENDING if approved else StepStatus.SKIPPED
            self._save_tasks()
        if approved:
            self._start(task)
        return task


global_agent_mode_service = AgentModeService()
