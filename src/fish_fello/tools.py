"""Small tools that read only the project's fictional demo data."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from fish_fello.db import get_cursor


class InventoryInput(BaseModel):
    fish_id: str | None = Field(default=None, min_length=1)
    query_text: str = ""


class OrderStatusInput(BaseModel):
    order_id: str = Field(min_length=1)


class RequestedItem(BaseModel):
    fish_id: str = Field(min_length=1)
    quantity_kg: float = Field(gt=0)


class PrepareOrderInput(BaseModel):
    items: list[RequestedItem] = Field(min_length=1)
    area: str = Field(min_length=1)
    customer_note: str = ""





def _validate(model: type[BaseModel], values: dict[str, Any]) -> BaseModel:
    try:
        return model.model_validate(values)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise ValueError(f"Invalid tool input: {details}") from exc


def check_inventory(fish_id: str | None = None, query_text: str = "") -> dict[str, Any]:
    args = _validate(InventoryInput, {"fish_id": fish_id, "query_text": query_text})
    with get_cursor() as cur:
        if args.fish_id:
            cur.execute(
                "SELECT fish_id AS id, name_en, name_bn, price_per_kg, stock_kg "
                "FROM stock_items WHERE listed = true AND fish_id = %s",
                (args.fish_id,),
            )
        else:
            cur.execute(
                "SELECT fish_id AS id, name_en, name_bn, price_per_kg, stock_kg "
                "FROM stock_items WHERE listed = true"
            )
        items = [dict(row) for row in cur.fetchall()]
    if args.fish_id and not items:
        raise ValueError(f"No listed fish found for id '{args.fish_id}'.")

    if args.query_text.strip():
        needle = args.query_text.casefold()
        matched = [
            item for item in items
            if item["name_bn"] in args.query_text
            or item["id"].casefold() in needle
        ]
        if matched:
            items = matched

    return {"items": items}


def lookup_order_status(order_id: str) -> dict[str, Any]:
    args = _validate(OrderStatusInput, {"order_id": order_id})
    numeric = args.order_id.upper().removeprefix("FF-").strip()
    if not numeric.isdigit():
        raise ValueError(f"'{args.order_id}' is not a valid order reference.")
    with get_cursor() as cur:
        cur.execute(
            "SELECT id, status, area, items, staff_note FROM orders WHERE id = %s",
            (int(numeric),),
        )
        order = cur.fetchone()
    if order is None:
        raise ValueError(f"Order 'FF-{numeric}' was not found.")
    return {"order": dict(order)}


def prepare_order_request(
    items: list[dict[str, Any]], area: str, customer_note: str = ""
) -> dict[str, Any]:
    args = _validate(PrepareOrderInput, {"items": items, "area": area, "customer_note": customer_note})
    with get_cursor() as cur:
        cur.execute("SELECT fish_id FROM stock_items WHERE listed = true")
        known_ids = {row["fish_id"] for row in cur.fetchall()}
    unknown = [item.fish_id for item in args.items if item.fish_id not in known_ids]
    if unknown:
        raise ValueError(f"Unknown or unlisted fish id(s): {', '.join(unknown)}")

    import json
    with get_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO orders (items, area, note, status) VALUES (%s, %s, %s, 'pending_review') RETURNING id",
            (json.dumps([item.model_dump() for item in args.items]), args.area, args.customer_note),
        )
        order_id = cur.fetchone()["id"]

    return {
        "status": "pending_review",
        "order_id": f"FF-{order_id}",
        "message": "Saved for staff review only; this is not a confirmed order.",
        "area": args.area,
        "items": [item.model_dump() for item in args.items],
        "customer_note": args.customer_note,
    }
