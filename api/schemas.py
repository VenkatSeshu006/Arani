"""Shared schemas for Arani Gateway API requests and responses."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


class TaskEventPayload(BaseModel):
    """Event published during task execution."""

    type: str = Field(..., description="Event type: routed, model_selected, task_started, progress, tool_called, task_completed, task_finished, task_failed, task_cancelled")
    timestamp: datetime
    data: dict[str, Any] = Field(default_factory=dict, description="Event-specific data")


class TaskMessage(BaseModel):
    """Message in task conversation."""

    role: str = Field(..., description="'user' or 'assistant'")
    content: str
    at: Optional[str] = None


class HealthResponse(BaseModel):
    """Health check response."""

    status: str = "healthy"
    model_initialized: bool = False
    model: Optional[str] = None
    model_name: Optional[str] = None
    chat_model: Optional[str] = None
    task_model: Optional[str] = None
    embedding_model: Optional[str] = None
    switching_enabled: bool = False
    version: str = "0.2.0"


class ChatRequest(BaseModel):
    """Submit a chat message or task for execution."""

    prompt: str = Field(..., description="User request or task description")
    mode: str = Field(default="auto", description="Routing mode: auto, chat, or agent")
    project_id: Optional[str] = None
    conversation_id: Optional[str] = Field(
        default=None,
        description="Stable client-generated ID used only for conversation-scoped constraints.",
    )


class ChatResponse(BaseModel):
    """Response after task submission."""

    task_id: str
    status: str = "queued"


class CodexUpdateRequest(BaseModel):
    """Update a Arani Codex file (soul, user, or memory)."""

    kind: str = Field(..., description="'soul', 'user', or 'memory'")
    content: str


class TriggerRegisterRequest(BaseModel):
    """Register an automation trigger rule."""

    topic: str
    action: str = Field(..., description="'task' or 'memory'")
    template: str


class TriggerFireRequest(BaseModel):
    """Fire an inbound webhook/event trigger."""

    source: str = "webhook"
    topic: str
    payload: dict[str, Any] = Field(default_factory=dict)


class TaskResponse(BaseModel):
    """Task state and execution details."""

    id: str
    prompt: str
    status: str = Field(..., description="queued, planning, running, verifying, completed, answered, partial, partially_completed, paused, needs_input, awaiting_signoff, escalated, needs_review, unsupported, planning_failed, failed, cancelled, interrupted")
    result: Optional[Any] = None
    error: Optional[str] = None
    messages: list[TaskMessage] = Field(default_factory=list)
    events: list[TaskEventPayload] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class TaskListResponse(BaseModel):
    """Paginated task list."""

    tasks: list[TaskResponse]
    total: int
    limit: int
    offset: int
