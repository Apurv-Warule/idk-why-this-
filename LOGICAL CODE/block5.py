from datetime import date, datetime, timedelta

from helpers import products_in, on_hand_kg


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def space_check(
    warehouse,
    products,
    today,
    horizon=14,
    today_consumption_done=True,
):
    """Project product-level stock against one shared warehouse capacity.

    The daily loop calls this after today's receipts and factory issue have been
    processed, so today_consumption_done defaults to True. Future demand is
    deducted once per product per day. Pass False when calling before today's
    factory issue.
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
                if _as_date(arrival["arrival_date"]) == day
            )

        total_stock_kg = sum(stock_by_part.values())
        if total_stock_kg > capacity_kg:
            warnings.append((day, total_stock_kg - capacity_kg))

        # Today's factory issue has already reduced on-hand stock when called
        # from run_day. Do not subtract today's demand a second time.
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
