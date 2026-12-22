"""
Combines demand forecasts and supplier-delay estimates.

Signed empirical delay percentiles define two alternative arrival scenarios:
- P10: early-arrival scenario for warehouse capacity.
- P90: late-arrival scenario for stock availability.

Fractional days and negative delay values are preserved in the forecast values.
"""
import math
import pandas as pd
from id_alignment import UNKNOWN_WAREHOUSE


def build_forecasts(today, products, limits, demand_predictions_df,
                    supply_profiles, get_delay_predictions, supplier_tier="Primary"):
    """
    demand_predictions_df : output of get_demand_predictions(), one row per part_id
    get_delay_predictions : the point-delay predictor
    supplier_tier         : selected supplier tier ("Primary" or "Backup")
    """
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
        delay_p10_days = float(tier["delay_p10_days"])
        delay_p90_days = float(tier["delay_p90_days"])
        if delay_p10_days > delay_p90_days:
            raise ValueError(
                f"Invalid delay percentiles for {part_id}: "
                "P10 must be <= P90."
            )

        # Clamp the total lead-time scenario at zero (a shipment cannot arrive
        # before its order date). Keep the signed percentile delays unchanged.
        early_arrival_lead_days = max(
            expected_lead_days + delay_p10_days, 0.0
        )
        late_arrival_lead_days = max(
            expected_lead_days + delay_p90_days, 0.0
        )

        forecasts[part_id] = {
            "daily_demand_kg": demand_by_part.loc[
                part_id, "predicted_weekly_demand_kg"
            ] / 7,
            "demand_std_kg": weekly_std[part_id] / math.sqrt(7),
            "lead_time_days": (
                d["expected_lead_days"] + d["safety_lead_shift_days"]
            ),
            # Retain the existing central/point estimate for display and
            # compatibility. P10/P90 are the two risk scenarios below.
            "arrival_lead_days": (
                d["expected_lead_days"] + d["predicted_delay_days"]
            ),
            "expected_lead_days": expected_lead_days,
            "predicted_delay_days": float(d["predicted_delay_days"]),
            "delay_p10_days": delay_p10_days,
            "delay_p90_days": delay_p90_days,
            "delay_spread_80_days": float(tier["delay_spread_80_days"]),
            "sigma_l_approx_days": float(tier["sigma_l_approx_days"]),
            "early_arrival_lead_days": early_arrival_lead_days,
            "late_arrival_lead_days": late_arrival_lead_days,
            "lead_time_std_days": tier["delay_std_days"],
            "spike_expected": bool(
                demand_by_part.loc[part_id, "predicted_spike_flag"]
            ),
            "supplier_tier": supplier_tier,
        }
    return forecasts
