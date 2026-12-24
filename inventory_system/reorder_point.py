# Purpose: calculate when a product should be reordered and how much normal safety stock is needed. Inputs are daily demand, demand variability, expected lead time and lead-time variability. Output is the reorder point and safety-stock quantity.

import math


def reorder_point(daily_demand, demand_std, lead_time, lead_time_std, z=1.65):
    """When to order. Returns (reorder point, safety stock)."""
    wait = daily_demand * lead_time
    safety = z * math.sqrt(lead_time * demand_std**2 + daily_demand**2 * lead_time_std**2)
    return round(wait + safety), round(safety)