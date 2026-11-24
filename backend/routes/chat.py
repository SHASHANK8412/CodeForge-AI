from __future__ import annotations

import json
from time import perf_counter

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from backend.auth.dependencies import get_current_user, local_dev_auth_enabled
from backend.auth.ownership import may_access, user_id_of
from backend.memory.conversation_manager import ConversationManager
from backend.memory.crud import generate_conversation_title
from backend.schemas.chat import ChatMessageRequest, ConversationCreateRequest, ConversationRenameRequest


router = APIRouter(prefix="/chat", tags=["chat"])
conversation_manager = ConversationManager()


def _conversation_payload(conversation):
    return {
        "conversation_id": conversation.conversation_id,
        "title": conversation.title,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
        "last_opened_at": conversation.last_opened_at,
        "message_count": conversation.message_count,
    }


def _message_payload(message):
    return {
        "message_id": message.message_id,
        "conversation_id": message.conversation_id,
        "role": message.role,
        "content": message.content,
        "timestamp": message.timestamp,
        "metadata": message.metadata,
    }


def _own_conversation(conversation_id: str, user: dict, title: str | None = None):
    """The user's conversation with this id, created for them if it does not exist yet. Someone else's
    conversation answers 404, so its existence is not revealed."""
    conversation = conversation_manager.get_conversation(conversation_id)
    if conversation is None:
        return conversation_manager.create_conversation(conversation_id=conversation_id, title=title,
                                                        owner_id=user_id_of(user))
    if not may_access(user, {"user_id": conversation.owner_id}):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


@router.post("/new")
def create_conversation(request: ConversationCreateRequest | None = None, user: dict = Depends(get_current_user)):
    payload = request or ConversationCreateRequest()
    title = payload.title or (generate_conversation_title(payload.first_message) if payload.first_message else None)
    conversation = conversation_manager.create_conversation(title=title, owner_id=user_id_of(user))
    return {
        "success": True,
        "conversation": _conversation_payload(conversation),
    }


from backend.services.generation_service import global_generation_pipeline
from backend.config import DEBUG_ROUTING
from backend.memory.ai_memory_service import global_ai_memory_service


@router.post("/message")
async def chat_message(request: ChatMessageRequest, user: dict = Depends(get_current_user)):
    if request.conversation_id:
        conversation = _own_conversation(request.conversation_id, user, generate_conversation_title(request.message))
    else:
        conversation = conversation_manager.create_conversation(title=generate_conversation_title(request.message),
                                                                owner_id=user_id_of(user))
    conversation_id = conversation.conversation_id

    # 1. Smart Memory Recall (if memory_enabled)
    recalled_data = {"recalled_memories": [], "context_prompt": "", "total_recalled": 0, "memory_active": False}
    effective_prompt = request.message

    if request.memory_enabled:
        recalled_data = global_ai_memory_service.smart_recall(
            user_prompt=request.message,
            user_id=user_id_of(user),
            project_id=request.project_id
        )
        if recalled_data["context_prompt"]:
            effective_prompt = f"{recalled_data['context_prompt']}\n\nUser Request: {request.message}"

    # 2. Execute Canonical Generation Pipeline
    gen_result = await global_generation_pipeline.generate(
        user_prompt=effective_prompt,
        conversation_id=conversation_id
    )

    # 3. Detect Memory Suggestions
    memory_suggestions = []
    if request.memory_enabled:
        memory_suggestions = global_ai_memory_service.generate_memory_suggestions(
            user_prompt=request.message,
            assistant_response=gen_result.response
        )

    # Save ONLY clean accepted response into conversation memory
    msg_metadata = {
        "intent": gen_result.intent,
        "agent": gen_result.agent,
        "model": gen_result.model,
        "project_name": request.message,
        "quality_score": gen_result.quality_score,
        "execution_time_seconds": gen_result.execution_time_seconds,
        "files": gen_result.files_map,
        "retry_count": gen_result.attempts - 1,
        "validated": gen_result.validation_passed,
        "memory_active": recalled_data["memory_active"],
        "recalled_memories": recalled_data["recalled_memories"]
    }

    conversation_manager.record_turn(
        conversation_id=conversation_id,
        user_prompt=request.message,
        assistant_response=gen_result.response,
        metadata=msg_metadata
    )

    updated_conversation = conversation_manager.get_conversation(conversation_id)
    messages = conversation_manager.get_messages(conversation_id)

    resp_payload = {
        "success": True,
        "conversation": _conversation_payload(updated_conversation),
        "response": gen_result.response,
        "plan": gen_result.plan_text,
        "architecture": gen_result.arch_text,
        "files": gen_result.files_map,
        "quality_score": gen_result.quality_score,
        "intent": gen_result.intent,
        "agent": gen_result.agent,
        "model": gen_result.model,
        "execution_time_seconds": gen_result.execution_time_seconds,
        "validation_passed": gen_result.validation_passed,
        "contract_check": "PASS" if gen_result.validation_passed else "WARNING",
        "retry_count": gen_result.attempts - 1,
        "quality": gen_result.quality_metadata,
        "messages": [_message_payload(message) for message in messages],
        "memory": {
            "active": recalled_data["memory_active"],
            "recalled": recalled_data["recalled_memories"],
            "suggestions": memory_suggestions
        }
    }

    if DEBUG_ROUTING:
        resp_payload["routing"] = {
            "intent": gen_result.intent,
            "agent": gen_result.agent,
            "confidence": 1.0,
            "source": "rule",
            "reason": "",
            "contract": "PASS" if gen_result.validation_passed else "WARNING"
        }

    return resp_payload


@router.post("")
async def chat(request: ChatMessageRequest, user: dict = Depends(get_current_user)):
    return await chat_message(request, user)


@router.get("/list")
def list_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None, max_length=120),
    user: dict = Depends(get_current_user),
):
    conversations = conversation_manager.list_conversations(limit=limit, offset=offset, search=search,
                                                            owner_id=user_id_of(user),
                                                            include_ownerless=local_dev_auth_enabled())

    return {
        "success": True,
        "conversations": [_conversation_payload(conversation) for conversation in conversations],
    }


@router.get("/history/{conversation_id}")
def get_conversation_history(conversation_id: str, limit: int = Query(default=100, ge=1, le=500),
                             user: dict = Depends(get_current_user)):
    conversation = _own_conversation(conversation_id, user)

    messages = conversation_manager.get_messages(conversation_id, limit=limit)
    return {
        "success": True,
        "conversation": _conversation_payload(conversation),
        "messages": [_message_payload(message) for message in messages],
    }


@router.put("/title/{conversation_id}")
def rename_conversation(conversation_id: str, request: ConversationRenameRequest, user: dict = Depends(get_current_user)):
    conversation = _own_conversation(conversation_id, user, request.title)
    if conversation.title != request.title:
        conversation = conversation_manager.rename_conversation(conversation_id, request.title)

    return {
        "success": True,
        "conversation": _conversation_payload(conversation),
    }


@router.delete("/{conversation_id}")
def delete_conversation(conversation_id: str, user: dict = Depends(get_current_user)):
    conversation = conversation_manager.get_conversation(conversation_id)
    if conversation is not None:
        if not may_access(user, {"user_id": conversation.owner_id}):
            raise HTTPException(status_code=404, detail="Conversation not found.")
        conversation_manager.delete_conversation(conversation_id)

    return {
        "success": True,
        "conversation_id": conversation_id,
    }


@router.post("/stream")
async def chat_stream(request: ChatMessageRequest, user: dict = Depends(get_current_user)):
    """
    Server-Sent Events version of /chat/message: one 'message' event with the same payload,
    then a timing event. (It used to run the full project-generation graph for every chat
    message.)
    """
    started_at = perf_counter()
    payload = await chat_message(request, user)

    def event_stream():
        yield f"data: {json.dumps({'type': 'message', **payload}, ensure_ascii=False, default=str)}\n\n"
        elapsed_ms = (perf_counter() - started_at) * 1000
        yield f"data: {json.dumps({'type': 'timing', 'route': 'chat_stream', 'elapsed_ms': round(elapsed_ms, 1)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
