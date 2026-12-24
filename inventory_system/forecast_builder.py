# Purpose: combine demand forecasts and supplier-delay profiles into the per-product forecast dictionary used by the daily inventory process. Signed delay_p10 and delay_p90 values remain distinct from their derived arrival lead times.

"""
Combines demand forecasts and supplier-delay estimates.

The model-related quantities retain their exact names: delay_p10 and delay_p90.
The arrival lead values are derived by adding each signed delay percentile to
the expected lead time. Fractional and negative delay values are preserved.
"""
import math
import pandas as pd
from product_id_mapping import UNKNOWN_WAREHOUSE


def build_forecasts(today, products, limits, demand_predictions_df,
                    supply_profiles, get_delay_predictions, supplier_tier="Primary"):
    """Combine demand predictions with the selected supplier/tier delay profile."""
    rows = []
    for p in products:
        prof = supply_profiles[p["part_id"]]
        tier = prof["tiers"][supplier_tier]
        qty_kg = prof["typical_order_kg"]
        rows.append({
            "part_id": prof["delay_part_id"],
            "warehouse_id": UNKNOWN_WAREHOUSE,
            "supplier_name": tier["supplier_name"],
            "supplier_tier": supplier_tier,
            "package_type": prof["package_type"],
            "package_count": qty_kg / prof["pack_kg"],
            "unit_weight_kg": prof["pack_kg"],
            "order_qty_kg": qty_kg,
            "warehouse_cap_kg": p["warehouse_cap_kg"],
            "shelf_life_days": prof["shelf_life_days"],
            "expected_lead_days": tier["expected_lead_days"],
            "order_date": str(today),
            "is_late_week_order": int(today.weekday() >= 3),
            "_part_id": p["part_id"],
        })
    delay_df = get_delay_predictions(pd.DataFrame(rows)).set_index("_part_id")

    weekly_std = limits.set_index("part_id")["weekly_demand_std_kg"]
    demand_by_part = demand_predictions_df.set_index("part_id")

    forecasts = {}
    for p in products:
        part_id = p["part_id"]
        d = delay_df.loc[part_id]
        tier = supply_profiles[part_id]["tiers"][supplier_tier]

        expected_lead_days = float(tier["expected_lead_days"])
        delay_p10 = float(tier["delay_p10"])
        delay_p90 = float(tier["delay_p90"])
        if delay_p10 > delay_p90:
            raise ValueError(
                f"Invalid delay percentiles for {part_id}: "
                "delay_p10 must be <= delay_p90."
            )

        # These are derived arrival-lead scenarios, not model output fields.
        # Keep delay_p10 and delay_p90 signed; clamp only total lead at zero.
        arrival_lead_p10_days = max(
            expected_lead_days + delay_p10, 0.0
        )
        arrival_lead_p90_days = max(
            expected_lead_days + delay_p90, 0.0
        )

        forecasts[part_id] = {
            "daily_demand_kg": demand_by_part.loc[
                part_id, "predicted_weekly_demand_kg"
            ] / 7,
            "demand_std_kg": weekly_std[part_id] / math.sqrt(7),
            "lead_time_days": (
                d["expected_lead_days"] + d["safety_lead_shift_days"]
            ),
            "arrival_lead_days": (
                d["expected_lead_days"] + d["predicted_delay_days"]
            ),
            "expected_lead_days": expected_lead_days,
            "predicted_delay_days": float(d["predicted_delay_days"]),
            "delay_p10": delay_p10,
            "delay_p90": delay_p90,
            "delay_spread_80_days": float(tier["delay_spread_80_days"]),
            "sigma_l_approx_days": float(tier["sigma_l_approx_days"]),
            "arrival_lead_p10_days": arrival_lead_p10_days,
            "arrival_lead_p90_days": arrival_lead_p90_days,
            "lead_time_std_days": tier["delay_std_days"],
            "spike_expected": bool(
                demand_by_part.loc[part_id, "predicted_spike_flag"]
            ),
            "supplier_tier": supplier_tier,
        }
    return forecasts
