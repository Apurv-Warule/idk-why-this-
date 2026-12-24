# Purpose: build supplier-tier profiles from shipment history, including typical order facts and signed empirical delay_p10 and delay_p90 values.

"""Per-part supply facts taken from the shipment history.

Delay percentiles are empirical quantiles of signed delay_days for the selected
supplier and tier. Negative values mean early delivery; positive values mean
late delivery. These are historical planning estimates, not guarantees.
"""
import pandas as pd
from product_id_mapping import PART_ID_MAP, BORROWED_PARTS


def build_supply_profiles(delay_df, part_id_map=PART_ID_MAP):
    """Returns {part_id (demand-CSV id): profile dict}."""
    required = {
        "part_id", "supplier_tier", "supplier_name", "expected_lead_days",
        "delay_days", "shelf_life_days", "unit_weight_kg", "package_type",
        "order_qty_kg",
    }
    missing = required.difference(delay_df.columns)
    if missing:
        raise ValueError(f"Delay history is missing columns: {sorted(missing)}")

    by_delay_id = {}
    for delay_part_id, g in delay_df.groupby("part_id"):
        tiers = {}
        for tier, gt in g.groupby("supplier_tier"):
            supplier_name = gt["supplier_name"].mode().iloc[0]
            # Keep the percentile sample aligned with the supplier actually
            # selected by this tier's profile.
            supplier_rows = gt[gt["supplier_name"] == supplier_name]
            signed_delays = pd.to_numeric(
                supplier_rows["delay_days"], errors="raise"
            ).dropna()
            if signed_delays.empty:
                raise ValueError(
                    f"No delay history for {delay_part_id}/{tier}/{supplier_name}."
                )
            p10 = float(signed_delays.quantile(0.10))
            p90 = float(signed_delays.quantile(0.90))
            spread_80 = p90 - p10
            tiers[tier] = {
                "supplier_name": supplier_name,
                "expected_lead_days": float(
                    pd.to_numeric(
                        supplier_rows["expected_lead_days"], errors="raise"
                    ).mean()
                ),
                "delay_mean_days": float(signed_delays.mean()),
                "delay_std_days": float(signed_delays.std()),  # ddof=1
                "delay_p10": p10,
                "delay_p90": p90,
                "delay_spread_80_days": spread_80,
                "sigma_l_approx_days": spread_80 / 2.563,
                "orders": int(len(signed_delays)),
            }
        by_delay_id[delay_part_id] = {
            "delay_part_id": delay_part_id,
            "shelf_life_days": int(g["shelf_life_days"].iloc[0]),
            "pack_kg": float(g["unit_weight_kg"].iloc[0]),
            "package_type": g["package_type"].iloc[0],
            "moq_kg": float(g["order_qty_kg"].min()),
            "typical_order_kg": float(g["order_qty_kg"].median()),
            "tiers": tiers,
        }
    profiles = {}
    for part_id, delay_part_id in part_id_map.items():
        profile = dict(by_delay_id[delay_part_id])
        profile["borrowed"] = part_id in BORROWED_PARTS
        profiles[part_id] = profile
    return profiles
