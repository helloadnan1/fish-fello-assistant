"""Small tools that read only the project's fictional demo data."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator

from fish_fello.db import get_cursor

BD_PHONE_RE = re.compile(r"^01[3-9]\d{8}$")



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
    customer_name: str = Field(min_length=1)
    customer_phone: str = Field(min_length=1)
    bkash_transaction_id: str = Field(min_length=1)
    customer_note: str = ""

    @field_validator("customer_phone")
    @classmethod
    def phone_must_be_valid_bd_number(cls, value: str) -> str:
        cleaned = value.strip()
        if not BD_PHONE_RE.match(cleaned):
            raise ValueError("Phone must be an 11-digit Bangladeshi number starting with 01 (e.g. 017XXXXXXXX).")
        return cleaned





def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.strip().casefold()).strip("-")
    return slug or "fish"


def _generate_unique_fish_id(banglish_tag: str) -> str:
    base = _slugify(banglish_tag)
    with get_cursor() as cur:
        cur.execute("SELECT fish_id FROM stock_items WHERE fish_id = %s OR fish_id LIKE %s", (base, f"{base}-%"))
        taken = {row["fish_id"] for row in cur.fetchall()}
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"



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
                "SELECT fish_id AS id, name_en, name_bn, price_per_kg, stock_kg, name_variants "
                "FROM stock_items WHERE listed = true AND fish_id = %s",
                (args.fish_id,),
            )
        else:
            cur.execute(
                "SELECT fish_id AS id, name_en, name_bn, price_per_kg, stock_kg, name_variants "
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
            or any(variant.casefold() in needle for variant in (item.get("name_variants") or []))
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
    items: list[dict[str, Any]],
    area: str,
    customer_name: str,
    customer_phone: str,
    bkash_transaction_id: str,
    customer_note: str = "",
) -> dict[str, Any]:
    args = _validate(
        PrepareOrderInput,
        {
            "items": items,
            "area": area,
            "customer_name": customer_name,
            "customer_phone": customer_phone,
            "bkash_transaction_id": bkash_transaction_id,
            "customer_note": customer_note,
        },
    )

    with get_cursor() as cur:
        cur.execute("SELECT fish_id, price_per_kg FROM stock_items WHERE listed = true")
        stock = {row["fish_id"]: row["price_per_kg"] for row in cur.fetchall()}

    unknown = [item.fish_id for item in args.items if item.fish_id not in stock]
    if unknown:
        raise ValueError(f"Unknown or unlisted fish id(s): {', '.join(unknown)}")

    priced_items = []
    total_price = 0.0
    for item in args.items:
        price = float(stock[item.fish_id])
        line_total = price * item.quantity_kg
        total_price += line_total
        priced_items.append(
            {"fish_id": item.fish_id, "quantity_kg": item.quantity_kg, "price_per_kg": price}
        )

    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO customers (name, phone, area)
            VALUES (%s, %s, %s)
            ON CONFLICT (phone) DO UPDATE SET
                name = EXCLUDED.name,
                area = EXCLUDED.area,
                orders_count = customers.orders_count + 1
            RETURNING id
            """,
            (args.customer_name, args.customer_phone, args.area),
        )
        customer_id = cur.fetchone()["id"]

        cur.execute(
            """
            INSERT INTO orders (customer_id, items, area, note, status, total_price, bkash_transaction_id)
            VALUES (%s, %s, %s, %s, 'pending_review', %s, %s)
            RETURNING id
            """,
            (customer_id, json.dumps(priced_items), args.area, args.customer_note, total_price, args.bkash_transaction_id),
        )
        order_id = cur.fetchone()["id"]

    return {
        "status": "pending_review",
        "order_id": f"FF-{order_id}",
        "message": "Saved for staff review only; this is not a confirmed order.",
        "area": args.area,
        "items": priced_items,
        "total_price": total_price,
        "bkash_transaction_id": args.bkash_transaction_id,
        "customer_note": args.customer_note,
    }
