"""In-memory staff review for fictional order requests."""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4
from typing import Any


class ApprovalQueue:
    """Keep pending requests until a staff member approves or rejects them.

    This is a teaching/demo queue, not durable storage. Approval changes the
    review status only; it does not assert live stock or delivery availability.
    """

    def __init__(self) -> None:
        self._requests: dict[str, dict[str, Any]] = {}

    def submit(self, prepared_request: dict[str, Any]) -> dict[str, Any]:
        if prepared_request.get("demo") is not True or prepared_request.get("status") != "pending_review":
            raise ValueError("Only a prepared demo request can enter staff review.")
        request_id = f"FF-REQ-{uuid4().hex[:8].upper()}"
        record = {**deepcopy(prepared_request), "request_id": request_id, "status": "pending_review"}
        self._requests[request_id] = record
        return deepcopy(record)

    def list_pending(self) -> list[dict[str, Any]]:
        return [deepcopy(record) for record in self._requests.values() if record["status"] == "pending_review"]

    def decide(self, request_id: str, *, approved: bool, staff_note: str = "") -> dict[str, Any]:
        record = self._requests.get(request_id)
        if record is None:
            raise ValueError(f"Review request '{request_id}' was not found.")
        if record["status"] != "pending_review":
            raise ValueError(f"Review request already has status '{record['status']}'.")
        record["status"] = "approved" if approved else "rejected"
        record["staff_note"] = staff_note.strip()
        record["message"] = (
            "Staff approved this demo request; customer confirmation is still a separate step."
            if approved
            else "Staff rejected this demo request."
        )
        return deepcopy(record)

