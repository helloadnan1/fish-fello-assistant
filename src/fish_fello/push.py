"""Web Push notifications for staff — new-order alerts."""

from __future__ import annotations

from pywebpush import webpush, WebPushException

from fish_fello.config import VAPID_PRIVATE_KEY, VAPID_CLAIM_EMAIL
from fish_fello.db import get_cursor


def save_subscription(endpoint: str, p256dh: str, auth: str) -> None:
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO push_subscriptions (endpoint, p256dh, auth)
            VALUES (%s, %s, %s)
            ON CONFLICT (endpoint) DO NOTHING
            """,
            (endpoint, p256dh, auth),
        )


def notify_staff_new_order(order_id: str, total_price: float) -> None:
    """Push a notification to every subscribed staff device. Failures are ignored per-device."""
    with get_cursor() as cur:
        cur.execute("SELECT id, endpoint, p256dh, auth FROM push_subscriptions")
        subs = cur.fetchall()

    payload = {
        "title": "নতুন অর্ডার এসেছে",
        "body": f"{order_id} — ৳{total_price:.2f}",
    }

    dead_ids = []
    for sub in subs:
        try:
            webpush(
                subscription_info={
                    "endpoint": sub["endpoint"],
                    "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]},
                },
                data=str(payload).replace("'", '"'),
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims={"sub": VAPID_CLAIM_EMAIL},
            )
        except WebPushException as exc:
            if exc.response is not None and exc.response.status_code in (404, 410):
                dead_ids.append(sub["id"])

    if dead_ids:
        with get_cursor(commit=True) as cur:
            cur.execute("DELETE FROM push_subscriptions WHERE id = ANY(%s)", (dead_ids,))