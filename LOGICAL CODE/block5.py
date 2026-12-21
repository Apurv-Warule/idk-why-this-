from datetime import timedelta
from helpers import products_in, on_hand_kg


def space_check(warehouse, products, today, horizon=14):
    """Project each product's stock separately for ONE shared warehouse.

    Receipts use predicted arrival_date, including early arrivals.
    Demand is deducted only from the product that consumes it.
    Returns [(date, over_capacity_kg)].
    """
    items = products_in(warehouse, products)
    stock_by_part = {
        product["part_id"]: on_hand_kg(product)
        for product in items
    }
    capacity_kg = warehouse["warehouse_cap_kg"]
    warnings = []

    for offset in range(horizon + 1):
        day = today + timedelta(days=offset)

        for product in items:
            part_id = product["part_id"]
            stock_by_part[part_id] += sum(
                arrival["qty_kg"]
                for arrival in product["arrivals"]
                if arrival["arrival_date"] == day
            )

        total_stock_kg = sum(stock_by_part.values())
        if total_stock_kg > capacity_kg:
            warnings.append((day, total_stock_kg - capacity_kg))

        # Each product's demand consumes only that product's own inventory.
        for product in items:
            part_id = product["part_id"]
            stock_by_part[part_id] = max(
                stock_by_part[part_id] - product["daily_demand_kg"],
                0,
            )

    return warnings
