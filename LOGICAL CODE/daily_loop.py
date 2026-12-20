from datetime import date, timedelta
import pandas as pd

from helpers import on_hand_kg, incoming_kg, free_space_kg, headroom_kg
from block1_reorder_point import reorder_point
from block2_order_quantity import order_quantity
from block3_factory_request import factory_request
from block4_fefo import fefo_issue, write_off_expired
from block5_space_check import space_check
from block6_reuse import new_bins, use_reuse
from spike_allocation import load_demand_history, calculate_limits, check_warehouse_capacity
from state_builder import make_warehouses, make_products
from forecast_bridge import build_forecasts
from supply_profile import build_supply_profiles
from model_output_v2 import get_delay_predictions


def run_day(today, warehouses, products, bins, factory_need_kg, forecasts):
    """
    factory_need_kg : {part_id: kg the factory wants today}
    forecasts       : {part_id: {...}}  from forecast_bridge (demand model + delay model)
    """
    warehouse_by_id = {w["warehouse_id"]: w for w in warehouses}
    log = []

    for p in products:
        part_id = p["part_id"]
        f = forecasts[part_id]

        dead = write_off_expired(p["batches"], today)                       # 0. expired
        if dead:
            log.append(f"{part_id}: wrote off expired {dead}")

        used_kg, need_kg = use_reuse(factory_need_kg.get(part_id, 0), bins[part_id])   # 6. leftovers
        if used_kg:
            log.append(f"{part_id}: reuse {used_kg}")

        given_kg, shortfall_kg = factory_request(need_kg, p)                # 3. factory asks
        if given_kg:
            picks, _ = fefo_issue(p["batches"], given_kg, today)            # 4. FEFO
            log.append(f"{part_id}: {p['warehouse_id']} gives {given_kg:.0f} kg {picks}")
        if shortfall_kg:
            log.append(f"{part_id}: SHORTFALL {shortfall_kg:.0f} kg -> urgent order")

        reorder_point_kg, safety_stock_kg = reorder_point(                  # 1. when
            f["daily_demand_kg"], f["demand_std_kg"], f["lead_time_days"], f["lead_time_std_days"])
        position_kg = on_hand_kg(p) + incoming_kg(p)
        order_kg, note = order_quantity(                                    # 2. how much
            position_kg, f["daily_demand_kg"], f["lead_time_days"], safety_stock_kg, reorder_point_kg,
            moq_kg=p["moq_kg"], pack_kg=p["pack_kg"],
            free_space_kg=free_space_kg(warehouse_by_id[p["warehouse_id"]], products),
            shelf_life_days=p["shelf_life_days"], total_limit_kg=p["total_limit_kg"],
            headroom_kg=headroom_kg(warehouse_by_id[p["warehouse_id"]], products))
        spike_tag = " [spike expected: reserve Y_kg=%.0f]" % p["Y_kg"] if f["spike_expected"] else ""
        log.append(f"{part_id}: position {position_kg:.0f}, reorder point {reorder_point_kg}, "
                   f"order {order_kg} kg ({note}){spike_tag}")
        if order_kg:
            p["arrivals"].append({"qty_kg": order_kg,
                                  "arrival_date": today + timedelta(days=round(f["arrival_lead_days"]))})

    for w in warehouses:                                                    # 5. space
        for day, over_kg in space_check(w, products, today):
            log.append(f"SPACE: {w['warehouse_id']} overflows by {over_kg:.0f} kg on {day}")
    return log


if __name__ == "__main__":
    today = date(2026, 12, 21)                                    # a Monday

    df = load_demand_history()
    limits = calculate_limits(df)
    print(check_warehouse_capacity(limits).round(1).to_string(index=False), "\n")

    supply_profiles = build_supply_profiles(pd.read_csv("data_v2.csv"))
    warehouses = make_warehouses(limits)
    products = make_products(limits, supply_profiles)

    # demo stock: one batch per product. REPLACE with your real stock data.
    for p in products:
        p["batches"].append({"batch_id": p["part_id"] + "-B1", "qty_kg": round(p["X_kg"] * 0.9),
                             "expiry": today + timedelta(days=60)})
    bins = {p["part_id"]: new_bins() for p in products}

    # STAND-IN for get_demand_predictions(): demand_model_v1.joblib was not provided.
    predictions_df = pd.DataFrame({
        "part_id": limits["part_id"],
        "predicted_weekly_demand_kg": limits["X_kg"] * [1.0, 1.4, 1.0, 1.0, 1.0, 1.0],
        "predicted_spike_flag": [0, 1, 0, 0, 0, 0],
    })
    # REAL delay model (delay_model_v2.joblib)
    forecasts = build_forecasts(today, products, limits, predictions_df,
                                supply_profiles, get_delay_predictions, supplier_tier="Primary")
    for part_id, f in forecasts.items():
        print(f"{part_id}: lead {f['lead_time_days']:.2f} d (arrival {f['arrival_lead_days']:.2f} d), "
              f"sigma {f['lead_time_std_days']:.2f} d")
    print()

    factory_need_kg = {p["part_id"]: p["daily_demand_kg"] for p in products}
    for line in run_day(today, warehouses, products, bins, factory_need_kg, forecasts):
        print(line)
