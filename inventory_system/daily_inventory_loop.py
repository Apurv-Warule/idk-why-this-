"""
DAILY INVENTORY LOOP — PROJECT ENTRY POINT

Purpose:
    Connect the inventory modules and run one simulated operating day.

High-level sequence for each product:
    1. Receive only deliveries with a recorded actual arrival date.
    2. Write off expired batches.
    3. Use eligible reusable leftovers.
    4. Ask the product's assigned warehouse for material and issue it FEFO.
    5. Calculate the reorder point and any new purchase quantity.
    6. Create inbound order records with expected, P10 and P90 arrival dates.
    7. Project warehouse space and product availability.

Run from the repository root with:
    python -m inventory_system.daily_inventory_loop
"""
from datetime import date, timedelta
import math
from pathlib import Path

import pandas as pd

from .inventory_helpers import on_hand_kg, incoming_kg, free_space_kg, headroom_kg
from .reorder_point import reorder_point
from .order_quantity import order_quantity
from .factory_issue import factory_request
from .expiry_management import fefo_issue, write_off_expired
from .warehouse_projection import space_check, availability_check
from .reusable_material import new_bins, use_reuse
from .receiving import receive_due_arrivals
from .demand_allocation import (
    load_demand_history, calculate_limits, check_warehouse_capacity,
)
from .inventory_state_builder import make_warehouses, make_products
from .forecast_builder import build_forecasts
from .supplier_profile import build_supply_profiles
from .supplier_delay_prediction import get_delay_predictions
from .demand_forecast import get_demand_predictions


# Keep all project data beside the application modules in one package folder.
PACKAGE_DIR = Path(__file__).resolve().parent
DELAY_HISTORY_CSV = PACKAGE_DIR / "supplier_shipment_history.csv"


def run_day(today, warehouses, products, bins, factory_need_kg, forecasts):
    """Run one day and return human-readable log lines."""
    warehouse_by_id = {
        warehouse["warehouse_id"]: warehouse for warehouse in warehouses
    }
    log = []

    for product in products:
        part_id = product["part_id"]
        forecast = forecasts[part_id]

        # STEP 1 — Receive physical deliveries before factory issue.
        received = receive_due_arrivals(product, today)
        for receipt in received:
            expiry_note = (
                " (expiry estimated; confirm supplier batch label)"
                if receipt["expiry_estimated"] else ""
            )
            log.append(
                f"{part_id}: received {receipt['qty_kg']:.0f} kg "
                f"as batch {receipt['batch_id']}{expiry_note}"
            )

        # STEP 2 — Remove expired quantities so they cannot be issued.
        dead = write_off_expired(product["batches"], today)
        if dead:
            log.append(f"{part_id}: wrote off expired {dead}")

        # STEP 3 — Reuse eligible leftovers before requesting fresh inventory.
        used_by_grade, need_kg = use_reuse(
            factory_need_kg.get(part_id, 0), bins[part_id]
        )
        if used_by_grade:
            log.append(f"{part_id}: reuse {used_by_grade}")

        # STEP 4 — Request stock from this product's one assigned warehouse.
        given_kg, shortfall_kg = factory_request(need_kg, product)
        if given_kg:
            picks, still_missing_kg = fefo_issue(
                product["batches"], given_kg, today
            )
            log.append(
                f"{part_id}: {product['warehouse_id']} gives "
                f"{given_kg:.0f} kg {picks}"
            )
            if still_missing_kg:
                log.append(
                    f"{part_id}: FEFO batch shortfall {still_missing_kg:.0f} kg"
                )

        if shortfall_kg:
            log.append(
                f"{part_id}: SHORTFALL {shortfall_kg:.0f} kg -> urgent order"
            )

        # STEP 5 — Calculate when to reorder, then calculate how much to order.
        reorder_point_kg, safety_stock_kg = reorder_point(
            forecast["daily_demand_kg"],
            forecast["demand_std_kg"],
            forecast["lead_time_days"],
            forecast["lead_time_std_days"],
        )

        # Inventory position includes physical stock plus stock already inbound.
        position_kg = on_hand_kg(product) + incoming_kg(product)
        warehouse = warehouse_by_id[product["warehouse_id"]]
        order_kg, note = order_quantity(
            position_kg,
            forecast["daily_demand_kg"],
            forecast["lead_time_days"],
            safety_stock_kg,
            reorder_point_kg,
            moq_kg=product["moq_kg"],
            pack_kg=product["pack_kg"],
            free_space_kg=free_space_kg(warehouse, products),
            shelf_life_days=product["shelf_life_days"],
            total_limit_kg=product["total_limit_kg"],
            headroom_kg=headroom_kg(warehouse, products),
        )

        # Show the spike reserve note only when the demand forecast flags a spike.
        spike_tag = (
            " [spike expected: reserve Y_kg=%.0f]" % product["Y_kg"]
            if forecast["spike_expected"] else ""
        )
        log.append(
            f"{part_id}: position {position_kg:.0f}, reorder point "
            f"{reorder_point_kg}, order {order_kg} kg ({note}){spike_tag}"
        )

        if order_kg:
            # Keep delay estimates as fractional days. Convert only when making
            # calendar dates: floor P10 and ceil P90 for conservative daily checks.
            expected_lead = max(float(forecast["arrival_lead_days"]), 0.0)
            arrival_lead_p10_days = float(forecast["arrival_lead_p10_days"])
            arrival_lead_p90_days = float(forecast["arrival_lead_p90_days"])

            expected_arrival_date = today + timedelta(days=round(expected_lead))
            delay_p10_arrival_date = today + timedelta(
                days=math.floor(arrival_lead_p10_days)
            )
            delay_p90_arrival_date = today + timedelta(
                days=math.ceil(arrival_lead_p90_days)
            )

            # Demo fallback: the supplier's real manufacturing/expiry date is
            # unavailable when the order is placed. Confirm expiry at receipt.
            estimated_expiry = today + timedelta(days=product["shelf_life_days"])
            batch_id = f"{part_id}-PO-{today:%Y%m%d}"
            product["arrivals"].append({
                "batch_id": batch_id,
                "qty_kg": order_kg,
                "arrival_date": expected_arrival_date,
                "expected_arrival_date": expected_arrival_date,
                "delay_p10_arrival_date": delay_p10_arrival_date,
                "delay_p90_arrival_date": delay_p90_arrival_date,
                "actual_arrival_date": None,
                "receipt_status": "in_transit",
                "expiry": estimated_expiry,
                "expiry_estimated": True,
            })

    # STEP 6 — Check warehouse overflow (P10) and shortage risk (P90).
    for warehouse in warehouses:
        for day, over_kg in space_check(warehouse, products, today):
            log.append(
                f"SPACE (delay_p10): {warehouse['warehouse_id']} overflows by "
                f"{over_kg:.0f} kg on {day}"
            )
        for day, part_id, short_kg in availability_check(warehouse, products, today):
            log.append(
                f"AVAILABILITY (delay_p90): {part_id} short by "
                f"{short_kg:.0f} kg on {day}"
            )
    return log


def build_upcoming_demand_inputs(today, limits):
    """Create one model-input row for each of the six products for next week."""
    week_start = today - timedelta(days=today.weekday()) + timedelta(days=7)
    upcoming = limits[[
        "stream_id", "warehouse_id", "warehouse_cap_kg",
        "part_id", "part_name", "X_kg",
    ]].copy()
    upcoming = upcoming.rename(columns={"X_kg": "weekly_baseline_kg"})
    upcoming["week_start"] = week_start.isoformat()
    return upcoming


def main():
    # Use the current date, but allow the data loader to exclude incomplete weeks.
    today = date.today()

    # STEP A — Load completed demand history and calculate product X/Y limits.
    demand_history = load_demand_history(as_of=today)
    limits = calculate_limits(demand_history)
    print("=== X/Y allocation by warehouse (kg) ===")
    print(check_warehouse_capacity(limits).round(1).to_string(index=False), "\n")

    # STEP B — Demand prediction. Without its model file this uses baseline X.
    upcoming_inputs = build_upcoming_demand_inputs(today, limits)
    demand_predictions = get_demand_predictions(upcoming_inputs)
    methods = sorted(demand_predictions["forecast_method"].unique())
    print("Demand forecast method:", ", ".join(methods))
    if methods == ["baseline_fallback_missing_demand_model"]:
        print(
            "WARNING: demand_spike_model.joblib is missing. "
            "Demand forecasts use baseline X and do not predict spikes.\n"
        )

    # STEP C — Load supplier shipment history and build supplier profiles.
    if not DELAY_HISTORY_CSV.exists():
        raise FileNotFoundError(
            f"Supplier delay history not found: {DELAY_HISTORY_CSV}"
        )
    supply_profiles = build_supply_profiles(pd.read_csv(DELAY_HISTORY_CSV))

    # STEP D — Build the warehouse and product state for this simulation.
    warehouses = make_warehouses(limits)
    products = make_products(limits, supply_profiles)

    # Demo stock only. Replace this block with real batch-level inventory data
    # before using the prototype for operational decisions.
    for product in products:
        product["batches"].append({
            "batch_id": product["part_id"] + "-DEMO-B1",
            "qty_kg": round(product["X_kg"] * 0.9),
            "expiry": today + timedelta(days=60),
            "expiry_estimated": True,
        })
    bins = {
        product["part_id"]: new_bins()
        for product in products
    }

    # STEP E — Combine demand predictions and supplier-delay predictions.
    forecasts = build_forecasts(
        today, products, limits, demand_predictions, supply_profiles,
        get_delay_predictions, supplier_tier="Primary",
    )
    for part_id, forecast in forecasts.items():
        print(
            f"{part_id}: point ETA {forecast['arrival_lead_days']:.2f} d | "
            f"delay_p10={forecast['delay_p10']:+.2f} d "
            f"-> arrival lead {forecast['arrival_lead_p10_days']:.2f} d | "
            f"delay_p90={forecast['delay_p90']:+.2f} d "
            f"-> arrival lead {forecast['arrival_lead_p90_days']:.2f} d"
        )
    print()

    # STEP F — Create the factory's daily demand and run the daily process.
    factory_need_kg = {
        product["part_id"]: product["daily_demand_kg"]
        for product in products
    }
    for line in run_day(today, warehouses, products, bins, factory_need_kg, forecasts):
        print(line)


if __name__ == "__main__":
    # Run the prototype only when this module is executed as the entry point.
    main()
