"""Order status simulator.

Stands in for restaurant and delivery-partner events during development.
Progresses orders PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
based on the order's initial ETA and ORDER_TIME_SCALE. Cancelled orders never
advance. Courier positions are simulated (never real GPS) and flagged as such.

advance_order() is called by the background worker and also lazily when an
order is read, so progression works even when the background loop is disabled.
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.config import settings
from app.database.session import session_scope
from app.models.order import Order
from app.services.eta_service import haversine_km

logger = logging.getLogger("twiggy.simulator")

# fraction of the initial ETA at which each stage starts
STAGES: list[tuple[str, float, str]] = [
    ("ACCEPTED", 0.05, "Restaurant accepted your order."),
    ("PREPARING", 0.15, "The kitchen is preparing your food."),
    ("OUT_FOR_DELIVERY", 0.40, "Your delivery partner picked up the order."),
    ("DELIVERED", 1.00, "Order delivered."),
]
ACTIVE_STATUSES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY")
STAGE_ORDER = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def _interpolate_route(route: list[dict], t: float) -> tuple[float, float] | None:
    if not route:
        return None
    t = max(0.0, min(1.0, t))
    if t <= 0:
        return float(route[0]["lat"]), float(route[0]["lng"])
    if t >= 1:
        return float(route[-1]["lat"]), float(route[-1]["lng"])
    cumulative = [0.0]
    for a, b in zip(route, route[1:]):
        cumulative.append(cumulative[-1] + haversine_km(a["lat"], a["lng"], b["lat"], b["lng"]))
    total = cumulative[-1]
    if total <= 0:
        return float(route[0]["lat"]), float(route[0]["lng"])
    target = t * total
    for idx in range(1, len(cumulative)):
        if cumulative[idx] >= target:
            seg = cumulative[idx] - cumulative[idx - 1] or 1e-9
            f = (target - cumulative[idx - 1]) / seg
            a, b = route[idx - 1], route[idx]
            return (
                round(a["lat"] + (b["lat"] - a["lat"]) * f, 6),
                round(a["lng"] + (b["lng"] - a["lng"]) * f, 6),
            )
    return float(route[-1]["lat"]), float(route[-1]["lng"])


def advance_order(order: Order, now: datetime | None = None, scale: float | None = None) -> bool:
    """Progress one order. Returns True when the row changed."""
    if order.status not in ACTIVE_STATUSES:
        return False
    now = now or datetime.now(timezone.utc)
    scale = settings.order_time_scale if scale is None else scale
    if scale <= 0:
        scale = 1.0
    placed_at = order.placed_at
    if placed_at.tzinfo is None:
        placed_at = placed_at.replace(tzinfo=timezone.utc)
    eta_seconds = max(60.0, float(order.initial_eta_minutes) * 60.0)
    elapsed_order_seconds = max(0.0, (now - placed_at).total_seconds()) * scale
    frac = min(1.0, elapsed_order_seconds / eta_seconds)

    changed = False
    current_index = STAGE_ORDER.index(order.status)
    timeline = list(order.timeline or [])
    for status, stage_frac, note in STAGES:
        if STAGE_ORDER.index(status) <= current_index:
            continue
        if frac + 1e-9 >= stage_frac:
            at = placed_at + timedelta(seconds=(stage_frac * eta_seconds) / scale)
            order.status = status
            timeline.append({"status": status, "at": at.isoformat(), "note": note})
            changed = True

    # Courier position (simulated)
    delivery_start = STAGES[-2][1]  # OUT_FOR_DELIVERY start fraction
    route = order.route or []
    origin = (
        {"lat": order.restaurant_lat, "lng": order.restaurant_lng}
        if order.restaurant_lat is not None
        else None
    )
    if order.status == "DELIVERED" and order.destination_lat is not None:
        order.courier_lat = order.destination_lat
        order.courier_lng = order.destination_lng
        order.courier_updated_at = now
        order.courier_simulated = True
        changed = True
    elif order.status == "OUT_FOR_DELIVERY" and order.destination_lat is not None:
        t = (frac - delivery_start) / max(1e-9, 1.0 - delivery_start)
        pos = _interpolate_route(route, t)
        if pos is None:
            lat0, lng0 = (order.restaurant_lat or 0.0), (order.restaurant_lng or 0.0)
            lat1, lng1 = order.destination_lat, order.destination_lng
            pos = (lat0 + (lat1 - lat0) * t, lng0 + (lng1 - lng0) * t)
        order.courier_lat, order.courier_lng = pos
        order.courier_updated_at = now
        order.courier_simulated = True
        changed = True
    elif order.status in ("ACCEPTED", "PREPARING") and origin is not None:
        if order.courier_lat != origin["lat"] or order.courier_lng != origin["lng"] or order.courier_updated_at is None:
            order.courier_lat = origin["lat"]
            order.courier_lng = origin["lng"]
            order.courier_updated_at = now
            order.courier_simulated = True
            changed = True

    if changed:
        order.timeline = timeline
        order.eta_minutes = 0 if order.status == "DELIVERED" else int(math.ceil(order.initial_eta_minutes * (1.0 - frac)))
        order.updated_at = now
    return changed


async def run_order_simulator() -> None:
    """Background loop started by the FastAPI lifespan."""
    interval = settings.order_simulator_interval_seconds
    logger.info("Order simulator started (scale=%s, interval=%ss)", settings.order_time_scale, interval)
    while True:
        try:
            await asyncio.sleep(interval)
            with session_scope() as db:
                orders = (
                    db.execute(select(Order).where(Order.status.in_(ACTIVE_STATUSES))).scalars().all()
                )
                now = datetime.now(timezone.utc)
                touched = False
                for order in orders:
                    if advance_order(order, now):
                        touched = True
                if touched:
                    db.commit()
        except asyncio.CancelledError:
            logger.info("Order simulator stopped")
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Order simulator tick failed")
