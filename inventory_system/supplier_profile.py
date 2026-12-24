"""
SUPPLIER PROFILE

Purpose:
    Summarise historical supplier shipment records into a profile for each
    product and supplier tier.

Percentiles:
    delay_p10 and delay_p90 are empirical percentiles of signed historical
    delay_days. Negative means earlier than expected; positive means later.
    They are estimates from the supplied history, not guarantees or separate
    outputs from the saved point-prediction model.
"""
import pandas as pd

from .product_id_mapping import PART_ID_MAP, BORROWED_PARTS


def build_supply_profiles(delay_df, part_id_map=PART_ID_MAP):
    """Return a profile dictionary keyed by the master demand-data product ID."""
    required = {
        "part_id", "supplier_tier", "supplier_name", "expected_lead_days",
        "delay_days", "shelf_life_days", "unit_weight_kg", "package_type",
        "order_qty_kg",
    }
    missing = required.difference(delay_df.columns)
    if missing:
        raise ValueError(f"Delay history is missing columns: {sorted(missing)}")

    # First group the shipment history using the older IDs found in that dataset.
    by_delay_id = {}
    for delay_part_id, group in delay_df.groupby("part_id"):
        tiers = {}
        for tier, tier_group in group.groupby("supplier_tier"):
            supplier_name = tier_group["supplier_name"].mode().iloc[0]

            # Calculate percentiles only from the supplier selected for this tier.
            supplier_rows = tier_group[tier_group["supplier_name"] == supplier_name]
            signed_delays = pd.to_numeric(
                supplier_rows["delay_days"], errors="raise"
            ).dropna()
            if signed_delays.empty:
                raise ValueError(
                    f"No delay history for {delay_part_id}/{tier}/{supplier_name}."
                )

            # These are signed empirical quantiles, so a negative P10 is valid.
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
                "delay_std_days": float(signed_delays.std()),
                "delay_p10": p10,
                "delay_p90": p90,
                "delay_spread_80_days": spread_80,
                "sigma_l_approx_days": spread_80 / 2.563,
                "orders": int(len(signed_delays)),
            }

        by_delay_id[delay_part_id] = {
            "delay_part_id": delay_part_id,
            "shelf_life_days": int(group["shelf_life_days"].iloc[0]),
            "pack_kg": float(group["unit_weight_kg"].iloc[0]),
            "package_type": group["package_type"].iloc[0],
            "moq_kg": float(group["order_qty_kg"].min()),
            "typical_order_kg": float(group["order_qty_kg"].median()),
            "tiers": tiers,
        }

    # Translate back to the master six-product ID scheme. Some profiles are borrowed.
    profiles = {}
    for part_id, delay_part_id in part_id_map.items():
        profile = dict(by_delay_id[delay_part_id])
        profile["borrowed"] = part_id in BORROWED_PARTS
        profiles[part_id] = profile
    return profiles
