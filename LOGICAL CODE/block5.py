from datetime import timedelta
from helpers import products_in, on_hand_kg


def space_check(warehouse, products, today, horizon=14):
    """Walk forward day by day for ONE warehouse, counting ALL its products.

    Arrivals use each product's predicted arrival_date (including early dates).
    Returns [(date, over_capacity_kg)].
    """
    items = products_in(warehouse, products)
    stock_kg = sum(on_hand_kg(product) for product in items)
    daily_pull_kg = sum(product["daily_demand_kg"] for product in items)
    capacity_kg = warehouse["warehouse_cap_kg"]
    warnings = []

    for offset in range(horizon + 1):
        day = today + timedelta(days=offset)

        arrivals_today_kg = sum(
            arrival["qty_kg"]
            for product in items
            for arrival in product["arrivals"]
            if arrival["arrival_date"] == day
        )
        stock_kg += arrivals_today_kg

        if stock_kg > capacity_kg:
            warnings.append((day, stock_kg - capacity_kg))

        # Consume the combined daily demand after checking today's receipts.
        stock_kg = max(stock_kg - daily_pull_kg, 0)

    return warnings
