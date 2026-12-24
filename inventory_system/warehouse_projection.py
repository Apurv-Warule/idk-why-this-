"""
BLOCK 5 — WAREHOUSE SPACE AND STOCK-AVAILABILITY PROJECTIONS

Purpose:
    Predict whether upcoming deliveries could exceed shared warehouse
    capacity and whether a product could run short before a delivery arrives.

Scenario choice:
    delay_p10 is used for space projection because the earlier-arrival
    scenario can create the greatest overlap of stock in the warehouse.
    delay_p90 is used for availability projection because the later-arrival
    scenario is the conservative case for possible shortages.

Actual receipt dates override forecast dates in both projections.
"""
from datetime import date, datetime, timedelta

from .inventory_helpers import products_in, on_hand_kg


def _as_date(value):
    # Convert datetime/date/string inputs to a comparable date object.
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _arrival_date_for(arrival, scenario):
    # A real, recorded arrival always takes priority over an estimate.
    actual = arrival.get("actual_arrival_date")
    if actual is not None:
        return _as_date(actual)

    # Select the relevant forecast date for the requested scenario.
    field_by_scenario = {
        "delay_p10": "delay_p10_arrival_date",
        "delay_p90": "delay_p90_arrival_date",
        "expected": "arrival_date",
    }
    field = field_by_scenario[scenario]
    return _as_date(arrival.get(field, arrival.get("arrival_date")))


def space_check(warehouse, products, today, horizon=14, today_consumption_done=True):
    """Return (day, overflow_kg) warnings using the delay_p10 scenario."""
    # Only products assigned to this warehouse share its capacity.
    items = products_in(warehouse, products)
    stock_by_part = {
        product["part_id"]: on_hand_kg(product)
        for product in items
    }
    capacity_kg = float(warehouse["warehouse_cap_kg"])
    warnings = []

    for offset in range(horizon + 1):
        day = today + timedelta(days=offset)

        # Add all deliveries forecast to arrive on this calendar day.
        for product in items:
            part_id = product["part_id"]
            stock_by_part[part_id] += sum(
                float(arrival["qty_kg"])
                for arrival in product["arrivals"]
                if _arrival_date_for(arrival, "delay_p10") == day
            )

        # Total projected stock is shared warehouse occupancy.
        total_stock_kg = sum(stock_by_part.values())
        if total_stock_kg > capacity_kg:
            warnings.append((day, total_stock_kg - capacity_kg))

        # Today's consumption was already processed by the daily loop.
        if offset == 0 and today_consumption_done:
            continue

        # Reduce each product's projected balance by its daily demand.
        for product in items:
            part_id = product["part_id"]
            daily_demand_kg = float(product["daily_demand_kg"])
            stock_by_part[part_id] = max(
                stock_by_part[part_id] - daily_demand_kg, 0.0
            )

    return warnings


def availability_check(warehouse, products, today, horizon=14, today_consumption_done=True):
    """Return (day, part_id, shortage_kg) warnings using delay_p90."""
    items = products_in(warehouse, products)
    stock_by_part = {
        product["part_id"]: on_hand_kg(product)
        for product in items
    }
    warnings = []

    for offset in range(horizon + 1):
        day = today + timedelta(days=offset)

        # Today's factory issue already happened in the daily loop.
        if not (offset == 0 and today_consumption_done):
            for product in items:
                part_id = product["part_id"]
                required_kg = float(product["daily_demand_kg"])
                shortage_kg = max(required_kg - stock_by_part[part_id], 0.0)
                if shortage_kg > 0:
                    warnings.append((day, part_id, shortage_kg))
                stock_by_part[part_id] = max(
                    stock_by_part[part_id] - required_kg, 0.0
                )

        # Credit delay_p90 receipts after that day's demand. This is conservative
        # because the prototype knows a date but not the delivery time of day.
        for product in items:
            part_id = product["part_id"]
            stock_by_part[part_id] += sum(
                float(arrival["qty_kg"])
                for arrival in product["arrivals"]
                if _arrival_date_for(arrival, "delay_p90") == day
            )

    return warnings
