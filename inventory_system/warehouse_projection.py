# Purpose: project shared warehouse capacity and product availability. The date derived from delay_p10 is used for the occupancy scenario; the date derived from delay_p90 is used for the late-delivery availability scenario. Actual receipt dates override both.

from datetime import date, datetime, timedelta

from inventory_helpers import products_in, on_hand_kg


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _arrival_date_for(arrival, scenario):
    """Actual receipt date overrides forecast scenarios when known."""
    actual = arrival.get("actual_arrival_date")
    if actual is not None:
        return _as_date(actual)

    field = {
        "delay_p10": "delay_p10_arrival_date",
        "delay_p90": "delay_p90_arrival_date",
        "expected": "arrival_date",
    }[scenario]
    return _as_date(arrival.get(field, arrival.get("arrival_date")))


def space_check(
    warehouse,
    products,
    today,
    horizon=14,
    today_consumption_done=True,
):
    """Project shared warehouse occupancy using the delay_p10 scenario.

    Dates derived from delay_p10 are used here because earlier receipts create the
    largest overlap between incoming and existing stock. Actual receipt dates
    override forecast dates. Future demand is deducted once per product/day.
    """
    items = products_in(warehouse, products)
    stock_by_part = {
        product["part_id"]: on_hand_kg(product)
        for product in items
    }
    capacity_kg = float(warehouse["warehouse_cap_kg"])
    warnings = []

    for offset in range(horizon + 1):
        day = today + timedelta(days=offset)

        for product in items:
            part_id = product["part_id"]
            stock_by_part[part_id] += sum(
                float(arrival["qty_kg"])
                for arrival in product["arrivals"]
                if _arrival_date_for(arrival, "delay_p10") == day
            )

        total_stock_kg = sum(stock_by_part.values())
        if total_stock_kg > capacity_kg:
            warnings.append((day, total_stock_kg - capacity_kg))

        if offset == 0 and today_consumption_done:
            continue

        for product in items:
            part_id = product["part_id"]
            daily_demand_kg = float(product["daily_demand_kg"])
            stock_by_part[part_id] = max(
                stock_by_part[part_id] - daily_demand_kg,
                0.0,
            )

    return warnings


def availability_check(
    warehouse,
    products,
    today,
    horizon=14,
    today_consumption_done=True,
):
    """Project product-level availability using the delay_p90 scenario.

    On future days, demand is issued before a delivery on the date derived from delay_p90 is credited.
    This conservative daily-granularity rule avoids relying on a shipment
    arriving earlier in the day. Actual receipt dates override delay_p90-derived dates.
    Returns (day, part_id, shortage_kg) tuples.
    """
    items = products_in(warehouse, products)
    stock_by_part = {
        product["part_id"]: on_hand_kg(product)
        for product in items
    }
    warnings = []

    for offset in range(horizon + 1):
        day = today + timedelta(days=offset)

        # Today's factory issue has already happened in run_day.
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

        # delay_p90 receipt is credited after that day's demand. This is conservative
        # when only a calendar date (not a time of day) is available.
        for product in items:
            part_id = product["part_id"]
            stock_by_part[part_id] += sum(
                float(arrival["qty_kg"])
                for arrival in product["arrivals"]
                if _arrival_date_for(arrival, "delay_p90") == day
            )

    return warnings
