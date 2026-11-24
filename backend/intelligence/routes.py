"""Production readiness gate: decided from recorded checks (backend/intelligence/cto_gate.py)."""

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from backend.auth.dependencies import get_current_user
from backend.intelligence.cto_gate import global_cto_gate

cto_router = APIRouter(prefix="/api/production-gate", tags=["Production Readiness CTO Gate"])


@cto_router.get("/{project_id}")
async def get_cto_gate_report(project_id: str, user: dict = Depends(get_current_user)):
    report = global_cto_gate.evaluate(project_id)
    return {"status": "success", "report": report.model_dump()}


class CtoOverrideRequest(BaseModel):
    reason: str = Field("released by a person despite the blocking issues", min_length=3, max_length=500)


@cto_router.post("/{project_id}/override")
async def override_cto_gate(project_id: str, body: Optional[CtoOverrideRequest] = None, user: dict = Depends(get_current_user)):
    """A recorded human decision to release despite the blocking issues: scores and findings stay as measured."""
    req = body or CtoOverrideRequest()
    user_id = str(user.get("id") or user.get("user_id") or "unknown")
    report = global_cto_gate.override(project_id, user_id, req.reason)
    return {"status": "success", "report": report.model_dump()}
