"""Small tools that read only the project's fictional demo data."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from fish_fello.config import INVENTORY_PATH, ORDERS_PATH


class InventoryInput(BaseModel):
    fish_id: str | None = Field(default=None, min_length=1)


class OrderStatusInput(BaseModel):
    order_id: str = Field(min_length=1)


class RequestedItem(BaseModel):
    fish_id: str = Field(min_length=1)
    quantity_kg: float = Field(gt=0)


class PrepareOrderInput(BaseModel):
    items: list[RequestedItem] = Field(min_length=1)
    area: str = Field(min_length=1)
    customer_note: str = ""


def _read_json(path: Any) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError as exc:
        raise RuntimeError(f"Demo data file is missing: {path.name}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Demo data file is not valid JSON: {path.name}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"Demo data file has the wrong format: {path.name}")
    return data


def _validate(model: type[BaseModel], values: dict[str, Any]) -> BaseModel:
    try:
        return model.model_validate(values)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise ValueError(f"Invalid tool input: {details}") from exc


def check_inventory(fish_id: str | None = None) -> dict[str, Any]:
    """Return listed fictional stock and price, optionally for one fish ID."""
    args = _validate(InventoryInput, {"fish_id": fish_id})
    data = _read_json(INVENTORY_PATH)
    items = data.get("items")
    if not isinstance(items, list):
        raise RuntimeError("Inventory demo data has no valid items list.")
    listed = [item for item in items if isinstance(item, dict) and item.get("listed") is True]
    if args.fish_id:
        listed = [item for item in listed if item.get("id", "").casefold() == args.fish_id.casefold()]
        if not listed:
            raise ValueError(f"No listed demo fish found for id '{args.fish_id}'.")
    return {"demo": True, "disclaimer": data.get("disclaimer", "DEMO CONTENT"), "items": listed}


def lookup_order_status(order_id: str) -> dict[str, Any]:
    """Look up a synthetic order by its demo ID."""
    args = _validate(OrderStatusInput, {"order_id": order_id})
    data = _read_json(ORDERS_PATH)
    orders = data.get("orders")
    if not isinstance(orders, list):
        raise RuntimeError("Order demo data has no valid orders list.")
    order = next(
        (row for row in orders if isinstance(row, dict) and row.get("order_id", "").casefold() == args.order_id.casefold()),
        None,
    )
    if order is None:
        raise ValueError(f"Demo order '{args.order_id}' was not found.")
    return {"demo": True, "disclaimer": data.get("disclaimer", "DEMO CONTENT"), "order": order}


def prepare_order_request(
    items: list[dict[str, Any]], area: str, customer_note: str = ""
) -> dict[str, Any]:
    """Prepare an in-memory request for staff review; never confirms or saves it."""
    args = _validate(
        PrepareOrderInput,
        {"items": items, "area": area, "customer_note": customer_note},
    )
    inventory = _read_json(INVENTORY_PATH)
    known_ids = {
        row.get("id")
        for row in inventory.get("items", [])
        if isinstance(row, dict) and row.get("listed") is True
    }
    unknown = [item.fish_id for item in args.items if item.fish_id not in known_ids]
    if unknown:
        raise ValueError(f"Unknown or unlisted demo fish id(s): {', '.join(unknown)}")
    return {
        "demo": True,
        "status": "pending_review",
        "message": "Prepared for staff review only; this is not a confirmed order.",
        "area": args.area,
        "items": [item.model_dump() for item in args.items],
        "customer_note": args.customer_note,
    }

