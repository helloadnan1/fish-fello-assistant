"""FastAPI endpoints for the local Fish Fello student demo."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from langgraph.types import Command

from fish_fello.graph import open_persistent_fish_fello_graph
from fish_fello.guardrails import redact_personal_data, validate_customer_input
from fish_fello.models import build_chat_models
from fish_fello.schemas import ToolRequest


class ChatRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=2000)
    tool_requests: list[ToolRequest] = Field(default_factory=list)

    model_config = {"extra": "forbid"}


class ChatResponse(BaseModel):
    conversation_id: str
    status: Literal["completed", "needs_staff_review"]
    answer: str
    citations: list[dict[str, Any]] = Field(default_factory=list)
    abstained: bool = False
    pending_review: dict[str, Any] | None = None
    tool_results: list[dict[str, Any]] = Field(default_factory=list)


class StaffDecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    staff_note: str = Field(default="", max_length=500)

    model_config = {"extra": "forbid"}


class StaffDecisionResponse(BaseModel):
    conversation_id: str
    status: Literal["completed"]
    answer: str
    decision: Literal["approve", "reject"]


class PendingReview(BaseModel):
    conversation_id: str
    request: dict[str, Any]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Open one persistent local graph for the life of the API process."""
    primary, fallback = build_chat_models()
    with open_persistent_fish_fello_graph(
        primary_model=primary,
        fallback_model=fallback,
    ) as workflow:
        app.state.workflow = workflow
        yield


app = FastAPI(
    title="Fish Fello Smart Order Assistant (Demo)",
    description="Local student project API using synthetic Fish Fello data only.",
    version="0.1.0",
    lifespan=lifespan,
)


def _workflow(request: Request):
    workflow = getattr(request.app.state, "workflow", None)
    if workflow is None:
        raise HTTPException(status_code=503, detail="The demo workflow is not ready.")
    return workflow


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "fictional demo"}


@app.get("/staff/reviews", response_model=list[PendingReview])
def pending_reviews(request: Request) -> list[PendingReview]:
    """List paused review requests saved in the local graph checkpoints."""
    workflow = _workflow(request)
    checkpointer = getattr(workflow, "checkpointer", None)
    if checkpointer is None:
        raise HTTPException(status_code=503, detail="Review checkpoint storage is unavailable.")

    # Finish reading the SQLite checkpoint iterator before calling get_state.
    # The iterator can hold the checkpointer's database lock; reading state
    # from inside that loop can block the staff page indefinitely.
    conversation_ids: list[str] = []
    seen_threads: set[str] = set()
    for saved in checkpointer.list(None):
        configurable = saved.config.get("configurable", {})
        conversation_id = configurable.get("thread_id")
        if not conversation_id or conversation_id in seen_threads:
            continue
        seen_threads.add(conversation_id)
        conversation_ids.append(conversation_id)

    reviews: list[PendingReview] = []
    for conversation_id in conversation_ids:
        state = workflow.get_state({"configurable": {"thread_id": conversation_id}})
        pending = state.values.get("pending_request")
        if pending and "staff_approval" in state.next:
            reviews.append(PendingReview(conversation_id=conversation_id, request=pending))
    return reviews


@app.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, request: Request) -> ChatResponse:
    """Run one chat turn or return the staff-review interrupt payload."""
    try:
        message = redact_personal_data(validate_customer_input(payload.message))
        result = _workflow(request).invoke(
            {
                "user_text": message,
                "requested_tool_calls": [tool.model_dump() for tool in payload.tool_requests],
            },
            {"configurable": {"thread_id": payload.conversation_id}},
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    interruptions = result.get("__interrupt__", ())
    if interruptions:
        item = interruptions[0]
        pending = item.value if hasattr(item, "value") else item
        return ChatResponse(
            conversation_id=payload.conversation_id,
            status="needs_staff_review",
            answer="This request is waiting for staff review. It is not a confirmed order.",
            pending_review=pending,
        )

    response = result.get("response", {})
    return ChatResponse(
        conversation_id=payload.conversation_id,
        status="completed",
        answer=str(response.get("answer", "A staff member needs to help with this request.")),
        citations=response.get("citations", []),
        abstained=bool(response.get("abstained", False)),
        tool_results=response.get("tool_results", []),
    )


@app.post("/staff/review/{conversation_id}", response_model=StaffDecisionResponse)
def staff_review(
    conversation_id: str,
    payload: StaffDecisionRequest,
    request: Request,
) -> StaffDecisionResponse:
    """Resume an interrupted conversation with a staff approve/reject choice."""
    if not conversation_id.strip() or len(conversation_id) > 128:
        raise HTTPException(status_code=422, detail="conversation_id must be 1–128 characters.")
    workflow = _workflow(request)
    config = {"configurable": {"thread_id": conversation_id}}
    snapshot = workflow.get_state(config)
    if not snapshot.values.get("pending_request") or "staff_approval" not in snapshot.next:
        raise HTTPException(status_code=409, detail="This conversation has no pending staff review.")

    try:
        result = workflow.invoke(
            Command(
                resume={"decision": payload.decision, "staff_note": payload.staff_note}
            ),
            config,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    response = result.get("response", {})
    return StaffDecisionResponse(
        conversation_id=conversation_id,
        status="completed",
        answer=str(response.get("answer", "Staff review is complete.")),
        decision=payload.decision,
    )

