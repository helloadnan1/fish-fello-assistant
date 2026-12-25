"""FastAPI endpoints for Fish Fello Assistant"""

from __future__ import annotations

from contextlib import asynccontextmanager
import re
import time
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request, Depends, Header, UploadFile, File, Form
from pydantic import BaseModel, Field, field_validator
from langgraph.types import Command
from fastapi.middleware.cors import CORSMiddleware

from fish_fello.graph import open_persistent_fish_fello_graph
from fish_fello.guardrails import (
    RateLimitExceeded,
    check_rate_limit,
    redact_personal_data,
    validate_customer_input,
)
from fish_fello.models import build_chat_models
from fish_fello.schemas import ToolRequest
from fish_fello.db import get_cursor
from fish_fello.config import STAFF_API_KEY, has_staff_api_key
from fish_fello.tools import check_inventory
from fish_fello.tools import _generate_unique_fish_id  # add to imports
from fish_fello.storage import replace_fish_images, get_images_for_all_fish
from fish_fello.push import save_subscription


MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5MB per file
CHAT_MEMORY_RETENTION_SECONDS = 30 * 24 * 60 * 60
CHAT_MEMORY_CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60
_CHAT_THREAD_ID = re.compile(
    r"^web-(\d{13})-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$",
    re.IGNORECASE,
)


class ConversationContextTurn(BaseModel):
    intent: Literal["policy", "inventory", "chitchat"]
    language: Literal["Bangla", "Banglish", "English"]
    topic: Literal["delivery", "freshness", "ordering", "general_policy"] | None = None
    fish_ids: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("fish_ids")
    @classmethod
    def fish_ids_are_safe(cls, fish_ids: list[str]) -> list[str]:
        if any(not re.fullmatch(r"[a-z0-9_-]{1,64}", fish_id, re.IGNORECASE) for fish_id in fish_ids):
            raise ValueError("Conversation context contains an invalid fish ID.")
        return fish_ids

    model_config = {"extra": "forbid"}


class ChatRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=2000)
    tool_requests: list[ToolRequest] = Field(default_factory=list)
    conversation_context: list[ConversationContextTurn] = Field(default_factory=list, max_length=6)

    model_config = {"extra": "forbid"}


class ChatResponse(BaseModel):
    conversation_id: str
    status: Literal["completed", "needs_staff_review"]
    answer: str
    citations: list[dict[str, Any]] = Field(default_factory=list)
    abstained: bool = False
    pending_review: dict[str, Any] | None = None
    tool_results: list[dict[str, Any]] = Field(default_factory=list)
    images: list[dict[str, str]] = Field(default_factory=list)
    conversation_context: list[ConversationContextTurn] = Field(default_factory=list, max_length=6)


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


class StockItemUpdate(BaseModel):
    fish_id: str | None = Field(default=None, min_length=1)
    banglish_tag: str | None = Field(default=None, min_length=1)
    name_bn: str = Field(min_length=1)
    name_variants: list[str] = Field(default_factory=list)
    price_per_kg: float = Field(gt=0)
    stock_kg: float = Field(ge=0)
    listed: bool = True

    model_config = {"extra": "forbid"}


class StockUpdateRequest(BaseModel):
    items: list[StockItemUpdate] = Field(min_length=1)

    model_config = {"extra": "forbid"}


class StockUpdateResponse(BaseModel):
    updated: list[str]
    created: list[str]

class NotificationCount(BaseModel):
    pending_reviews: int

class InventoryItem(BaseModel):
    id: str
    name_bn: str
    price_per_kg: float
    stock_kg: float
    image_urls: list[str] = Field(default_factory=list)

class ImageUploadResponse(BaseModel):
    fish_id: str
    image_urls: list[str]


class StaffStockItem(BaseModel):
    fish_id: str
    name_bn: str
    price_per_kg: float
    stock_kg: float
    listed: bool
    name_variants: list[str] = Field(default_factory=list)


class PushSubscribeRequest(BaseModel):
    endpoint: str
    p256dh: str
    auth: str



@asynccontextmanager
async def lifespan(app: FastAPI):
    """Open one persistent local graph for the life of the API process."""
    primary, fallback = build_chat_models()
    with open_persistent_fish_fello_graph(
        primary_model=primary,
        fallback_model=fallback,
    ) as workflow:
        app.state.workflow = workflow
        _delete_expired_chat_threads(workflow, time.time())
        app.state.last_chat_memory_cleanup = time.time()
        yield


app = FastAPI(
    title="Fish Fello — Order & Customer Assistant",
    description="Fish Fello is an AI-powered customer chat, order intake and staff operations platform built for a fresh-fish business in Chattogram, Bangladesh.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://fish-fello-assistant.vercel.app", "http://localhost:5173",],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _workflow(request: Request):
    workflow = getattr(request.app.state, "workflow", None)
    if workflow is None:
        raise HTTPException(status_code=503, detail="The workflow is not ready.")
    return workflow


def _delete_expired_chat_threads(workflow, now: float) -> None:
    checkpointer = workflow.checkpointer
    expired_ids: set[str] = set()
    for checkpoint in checkpointer.list(None):
        thread_id = checkpoint.config.get("configurable", {}).get("thread_id", "")
        match = _CHAT_THREAD_ID.fullmatch(thread_id)
        if match and int(match.group(1)) / 1000 < now - CHAT_MEMORY_RETENTION_SECONDS:
            expired_ids.add(thread_id)
    for thread_id in expired_ids:
        checkpointer.delete_thread(thread_id)


def _delete_customer_chat_checkpoint(workflow, conversation_id: str) -> None:
    if _CHAT_THREAD_ID.fullmatch(conversation_id):
        workflow.checkpointer.delete_thread(conversation_id)


def _maybe_delete_expired_chat_threads(request: Request, workflow) -> None:
    now = time.time()
    last_cleanup = getattr(request.app.state, "last_chat_memory_cleanup", 0)
    if now - last_cleanup >= CHAT_MEMORY_CLEANUP_INTERVAL_SECONDS:
        _delete_expired_chat_threads(workflow, now)
        request.app.state.last_chat_memory_cleanup = now


def require_staff(x_staff_key: str = Header(...)) -> None:
    if not has_staff_api_key() or x_staff_key != STAFF_API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing staff key.")


def _collect_pending_reviews(workflow) -> list[PendingReview]:
    """Read pending_review orders from PostgreSQL as the source of truth."""
    with get_cursor() as cur:
        cur.execute(
            """
            SELECT o.id, o.area, o.items, o.total_price, o.bkash_transaction_id, o.note,
                   c.name AS customer_name, c.phone AS customer_phone
            FROM orders o
            LEFT JOIN customers c ON c.id = o.customer_id
            WHERE o.status = 'pending_review'
            ORDER BY o.created_at DESC, o.id DESC
            """
        )
        rows = cur.fetchall()

    reviews: list[PendingReview] = []
    for row in rows:
        order_ref = f"FF-{row['id']}"
        reviews.append(
            PendingReview(
                conversation_id=order_ref,
                request={
                    "order_id": order_ref,
                    "status": "pending_review",
                    "area": row["area"] or "",
                    "items": row["items"] or [],
                    "total_price": float(row["total_price"] or 0),
                    "bkash_transaction_id": row["bkash_transaction_id"] or "",
                    "customer_note": row["note"] or "",
                    "customer_name": row["customer_name"] or "",
                    "customer_phone": row["customer_phone"] or "",
                },
            )
        )
    return reviews



@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "fictional demo"}


@app.get("/inventory", response_model=list[InventoryItem])
def inventory() -> list[InventoryItem]:
    """Public: today's listed fish, for the customer order-form dropdown."""
    result = check_inventory()
    return [InventoryItem(**item) for item in result["items"]]


@app.get("/staff/reviews", response_model=list[PendingReview])
def pending_reviews(request: Request, _: None = Depends(require_staff)) -> list[PendingReview]:
    """List paused review requests saved in the local graph checkpoints."""
    return _collect_pending_reviews(_workflow(request))


@app.get("/staff/notifications", response_model=NotificationCount)
def staff_notifications(request: Request, _: None = Depends(require_staff)) -> NotificationCount:
    """Lightweight poll target for the staff page's badge count."""
    count = len(_collect_pending_reviews(_workflow(request)))
    return NotificationCount(pending_reviews=count)


@app.get("/staff/stock/list", response_model=list[StaffStockItem])
def staff_stock_list(_: None = Depends(require_staff)) -> list[StaffStockItem]:
    """All fish (including unlisted/out-of-season), for the staff correction dropdown."""
    with get_cursor() as cur:
        cur.execute("SELECT fish_id, name_bn, price_per_kg, stock_kg, listed, name_variants FROM stock_items ORDER BY name_bn")
        return [StaffStockItem(**row) for row in cur.fetchall()]

    


@app.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, request: Request) -> ChatResponse:
    """Run one chat turn or return the staff-review interrupt payload."""
    try:
        workflow = _workflow(request)
        _maybe_delete_expired_chat_threads(request, workflow)
        match = _CHAT_THREAD_ID.fullmatch(payload.conversation_id)
        if match and int(match.group(1)) / 1000 < time.time() - CHAT_MEMORY_RETENTION_SECONDS:
            workflow.checkpointer.delete_thread(payload.conversation_id)
            raise HTTPException(status_code=410, detail="This chat has expired. Start a new chat to continue.")
        client_host = request.client.host if request.client else payload.conversation_id
        check_rate_limit(client_host)
        message = redact_personal_data(validate_customer_input(payload.message))
        try:
            result = workflow.invoke(
                {
                    "user_text": message,
                    "requested_tool_calls": [tool.model_dump() for tool in payload.tool_requests],
                    "conversation_context": [
                        turn.model_dump(exclude_none=True) for turn in payload.conversation_context
                    ],
                },
                {"configurable": {"thread_id": payload.conversation_id}},
            )
        finally:
            _delete_customer_chat_checkpoint(workflow, payload.conversation_id)
    except RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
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
            conversation_context=[
                ConversationContextTurn.model_validate(turn)
                for turn in result.get("conversation_context", payload.conversation_context)
            ],
        )

    response = result.get("response", {})
    return ChatResponse(
        conversation_id=payload.conversation_id,
        status="completed",
        answer=str(response.get("answer", "A staff member needs to help with this request.")),
        citations=response.get("citations", []),
        abstained=bool(response.get("abstained", False)),
        tool_results=response.get("tool_results", []),
        images=response.get("images", []),
        conversation_context=[
            ConversationContextTurn.model_validate(turn)
            for turn in result.get("conversation_context", payload.conversation_context)
        ],
    )


@app.post("/staff/review/{conversation_id}", response_model=StaffDecisionResponse)
def staff_review(
    conversation_id: str,
    payload: StaffDecisionRequest,
    request: Request,
    _: None = Depends(require_staff),
) -> StaffDecisionResponse:
    """Approve or reject a pending order review."""
    if not conversation_id.strip() or len(conversation_id) > 128:
        raise HTTPException(status_code=422, detail="conversation_id must be 1–128 characters.")

    if conversation_id.upper().startswith("FF-"):
        numeric = conversation_id.upper().removeprefix("FF-").strip()
        if not numeric.isdigit():
            raise HTTPException(status_code=422, detail="Invalid order reference.")
        with get_cursor() as cur:
            cur.execute(
                "SELECT id, items, status FROM orders WHERE id = %s",
                (int(numeric),),
            )
            row = cur.fetchone()
        if row is None or row["status"] != "pending_review":
            raise HTTPException(status_code=409, detail="This order is not pending staff review.")
        order_id = f"FF-{row['id']}"
        _apply_staff_decision(order_id, payload.decision, payload.staff_note, {"items": row["items"] or []})
        answer = (
            f"অর্ডার {order_id} অনুমোদন করা হয়েছে।"
            if payload.decision == "approve"
            else f"অর্ডার {order_id} বাতিল করা হয়েছে।"
        )
        return StaffDecisionResponse(
            conversation_id=order_id,
            status="completed",
            answer=answer,
            decision=payload.decision,
        )

    workflow = _workflow(request)
    config = {"configurable": {"thread_id": conversation_id}}
    snapshot = workflow.get_state(config)
    pending = snapshot.values.get("pending_request")
    if not pending or "staff_approval" not in snapshot.next:
        raise HTTPException(status_code=409, detail="This conversation has no pending staff review.")

    order_id = pending.get("order_id")
    if not order_id:
        raise HTTPException(status_code=500, detail="Pending request is missing an order_id.")

    _apply_staff_decision(order_id, payload.decision, payload.staff_note, pending)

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


@app.post("/staff/stock", response_model=StockUpdateResponse)
def update_stock(
    payload: StockUpdateRequest,
    _: None = Depends(require_staff),
) -> StockUpdateResponse:
    """Correct existing fish (select by fish_id) or add brand-new ones (auto-generated id)."""
    updated: list[str] = []
    created: list[str] = []
    with get_cursor(commit=True) as cur:
        for item in payload.items:
            if item.fish_id:
                fish_id = item.fish_id
                cur.execute("SELECT 1 FROM stock_items WHERE fish_id = %s", (fish_id,))
                if cur.fetchone() is None:
                    raise HTTPException(status_code=404, detail=f"Unknown fish_id: {fish_id}")
                cur.execute(
                    """
                    UPDATE stock_items
                    SET name_bn = %s, price_per_kg = %s, stock_kg = %s, listed = %s, name_variants = %s
                    WHERE fish_id = %s
                    """,
                    (item.name_bn, item.price_per_kg, item.stock_kg, item.listed, item.name_variants, fish_id),
                )
                updated.append(fish_id)
            else:
                if not item.banglish_tag:
                    raise HTTPException(status_code=422, detail="New fish requires banglish_tag.")
                fish_id = _generate_unique_fish_id(item.banglish_tag)
                cur.execute(
                    "INSERT INTO stock_items (fish_id, name_en, name_bn, price_per_kg, stock_kg, listed, name_variants) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (fish_id, item.banglish_tag.strip(), item.name_bn, item.price_per_kg, item.stock_kg, item.listed, item.name_variants),
                )
                created.append(fish_id)
    return StockUpdateResponse(updated=updated, created=created)


@app.post("/staff/stock/{fish_id}/images", response_model=ImageUploadResponse)
async def upload_fish_images(
    fish_id: str,
    files: list[UploadFile] = File(...),
    _: None = Depends(require_staff),
) -> ImageUploadResponse:
    """Replace this fish's photos with a new set (max 5) — call after a fresh catch arrives."""
    if len(files) > 5:
        raise HTTPException(status_code=422, detail="Maximum 5 images per fish.")
    payload = []
    for f in files:
        content = await f.read()
        if len(content) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=422, detail=f"{f.filename} exceeds 5MB.")
        if f.content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise HTTPException(status_code=422, detail=f"{f.filename} must be JPEG, PNG, or WebP.")
        payload.append((content, f.content_type))

    try:
        urls = replace_fish_images(fish_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return ImageUploadResponse(fish_id=fish_id, image_urls=urls)



def _apply_staff_decision(
    order_id: str,
    decision: Literal["approve", "reject"],
    staff_note: str,
    pending: dict[str, Any],
) -> None:
    """Write the staff decision to `orders`, decrementing stock on approve — one transaction."""
    numeric_id = order_id.removeprefix("FF-")

    with get_cursor(commit=True) as cur:
        if decision == "approve":
            for item in pending.get("items", []):
                cur.execute(
                    """
                    UPDATE stock_items
                    SET stock_kg = stock_kg - %s
                    WHERE fish_id = %s AND stock_kg >= %s
                    """,
                    (item["quantity_kg"], item["fish_id"], item["quantity_kg"]),
                )
                if cur.rowcount == 0:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Not enough stock for fish_id {item['fish_id']} to approve this order.",
                    )
            cur.execute(
                """
                UPDATE orders
                SET status = 'approved', decided_at = now(), staff_note = %s
                WHERE id = %s
                """,
                (staff_note, numeric_id),
            )
        else:
            cur.execute(
                """
                UPDATE orders
                SET status = 'rejected', decided_at = now(), staff_note = %s
                WHERE id = %s
                """,
                (staff_note, numeric_id),
            )


@app.post("/staff/push/subscribe")
def push_subscribe(payload: PushSubscribeRequest, _: None = Depends(require_staff)) -> dict:
    save_subscription(payload.endpoint, payload.p256dh, payload.auth)
    return {"status": "subscribed"}