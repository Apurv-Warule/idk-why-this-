# Purpose: regression-test the inventory modules, product mappings, demand and supplier-delay interfaces, receipt safeguards, FEFO behaviour, and warehouse projections.

"""Regression tests for the six-product inventory interfaces.

The tests verify core business rules, file paths, package imports, receiving
safeguards and supplier forecast integration.
"""
from datetime import date, timedelta
from pathlib import Path
import unittest

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "inventory_system"

from inventory_system.factory_issue import factory_request
from inventory_system.expiry_management import fefo_issue, write_off_expired
from inventory_system.warehouse_projection import space_check, availability_check
from inventory_system.demand_forecast import get_demand_predictions
import inventory_system.demand_forecast as demand_adapter
from inventory_system.receiving import receive_due_arrivals, record_actual_arrival
from inventory_system.demand_allocation import load_demand_history, calculate_limits, check_warehouse_capacity
from inventory_system.supplier_profile import build_supply_profiles
from inventory_system.inventory_state_builder import make_products
from inventory_system.forecast_builder import build_forecasts
from inventory_system.supplier_delay_prediction import get_delay_predictions


class InventoryInterfaceTests(unittest.TestCase):
    def test_master_demand_file_is_six_products_and_three_warehouses(self):
        history = load_demand_history(as_of=date(2026, 12, 21))
        self.assertEqual(history["part_id"].nunique(), 6)
        self.assertEqual(history["warehouse_id"].nunique(), 3)
        self.assertLess(history["week_start"].max(), pd.Timestamp("2026-12-21"))

        limits = calculate_limits(history)
        self.assertEqual(len(limits), 6)
        self.assertTrue((limits["total_limit_kg"] >= limits["X_kg"]).all())

        capacity = check_warehouse_capacity(limits)
        self.assertEqual(len(capacity), 3)
        self.assertTrue((capacity["headroom_kg"] > 0).all())

    def test_factory_request_uses_canonical_batch_quantity_key(self):
        product = {
            "batches": [
                {"batch_id": "B1", "qty_kg": 75, "expiry": date(2027, 1, 1)}
            ]
        }
        self.assertEqual(factory_request(100, product), (75, 25))

    def test_fefo_uses_canonical_batch_fields(self):
        batches = [
            {"batch_id": "LATE", "qty_kg": 50, "expiry": date(2027, 3, 1)},
            {"batch_id": "EARLY", "qty_kg": 40, "expiry": date(2027, 2, 1)},
        ]
        picks, missing = fefo_issue(batches, 60, date(2027, 1, 1))
        self.assertEqual(picks, [("EARLY", 40), ("LATE", 20)])
        self.assertEqual(missing, 0)
        self.assertEqual(batches[0]["qty_kg"], 30)

    def test_receiving_moves_due_arrival_into_batch_once(self):
        today = date(2027, 1, 1)
        product = {
            "part_id": "P1",
            "batches": [],
            "arrivals": [
                {
                    "batch_id": "PO-1",
                    "qty_kg": 200,
                    "arrival_date": today,
                    "expiry": date(2027, 6, 1),
                    "expiry_estimated": False,
                },
                {
                    "batch_id": "PO-2",
                    "qty_kg": 100,
                    "arrival_date": today + timedelta(days=2),
                    "expiry": date(2027, 6, 3),
                },
            ],
        }
        received = receive_due_arrivals(product, today)
        self.assertEqual(len(received), 1)
        self.assertEqual(product["batches"][0]["qty_kg"], 200)
        self.assertEqual(len(product["arrivals"]), 1)
        self.assertEqual(receive_due_arrivals(product, today), [])

    def test_receiving_validation_is_atomic_when_expiry_is_missing(self):
        today = date(2027, 1, 1)
        product = {
            "part_id": "P1",
            "batches": [],
            "arrivals": [
                {
                    "batch_id": "GOOD",
                    "qty_kg": 100,
                    "arrival_date": today,
                    "expiry": today + timedelta(days=90),
                },
                {
                    "batch_id": "BAD",
                    "qty_kg": 50,
                    "arrival_date": today,
                },
            ],
        }
        with self.assertRaises(ValueError):
            receive_due_arrivals(product, today)
        self.assertEqual(product["batches"], [])
        self.assertEqual(len(product["arrivals"]), 2)

    def test_space_projection_counts_future_arrival_and_not_double_today_demand(self):
        today = date(2027, 1, 1)
        tomorrow = today + timedelta(days=1)
        warehouse = {"warehouse_id": "WH", "warehouse_cap_kg": 100}
        products = [
            {
                "part_id": "A",
                "warehouse_id": "WH",
                "batches": [{"batch_id": "A1", "qty_kg": 50, "expiry": today + timedelta(days=90)}],
                "arrivals": [],
                "daily_demand_kg": 10,
            },
            {
                "part_id": "B",
                "warehouse_id": "WH",
                "batches": [{"batch_id": "B1", "qty_kg": 40, "expiry": today + timedelta(days=90)}],
                "arrivals": [
                    {"qty_kg": 20, "arrival_date": tomorrow, "expiry": tomorrow + timedelta(days=90)}
                ],
                "daily_demand_kg": 0,
            },
        ]
        warnings = space_check(warehouse, products, today, horizon=1)
        self.assertEqual(warnings, [(tomorrow, 10)])

    def test_saved_delay_model_forecasts_all_six_products(self):
        today = date(2026, 12, 21)
        history = load_demand_history(as_of=today)
        limits = calculate_limits(history)
        delay_history = pd.read_csv(PACKAGE / "supplier_supplier_shipment_history.csv")
        supply_profiles = build_supply_profiles(delay_history)
        products = make_products(limits, supply_profiles)

        demand_predictions = limits[["part_id", "X_kg"]].rename(
            columns={"X_kg": "predicted_weekly_demand_kg"}
        )
        demand_predictions["predicted_spike_flag"] = 0

        forecasts = build_forecasts(
            today,
            products,
            limits,
            demand_predictions,
            supply_profiles,
            get_delay_predictions,
            supplier_tier="Primary",
        )
        self.assertEqual(set(forecasts), set(limits["part_id"]))
        for forecast in forecasts.values():
            self.assertTrue(pd.notna(forecast["lead_time_days"]))
            self.assertTrue(pd.notna(forecast["arrival_lead_days"]))
            self.assertTrue(pd.notna(forecast["lead_time_std_days"]))
            self.assertLessEqual(
                forecast["arrival_lead_p10_days"],
                forecast["arrival_lead_p90_days"],
            )
            self.assertAlmostEqual(
                forecast["arrival_lead_p10_days"],
                max(
                    forecast["expected_lead_days"] + forecast["delay_p10"],
                    0.0,
                ),
            )
            self.assertAlmostEqual(
                forecast["arrival_lead_p90_days"],
                max(
                    forecast["expected_lead_days"] + forecast["delay_p90"],
                    0.0,
                ),
            )

    def test_demand_adapter_uses_explicit_baseline_fallback_without_artifact(self):
        original_path = demand_adapter.MODEL_PATH
        original_checked = demand_adapter._MODEL_CHECKED
        original_model = demand_adapter._MODEL
        try:
            demand_adapter.MODEL_PATH = PACKAGE / "missing-test-demand-model.joblib"
            demand_adapter._MODEL_CHECKED = False
            demand_adapter._MODEL = None
            upcoming = pd.DataFrame(
                [
                    {
                        "week_start": "2027-01-04",
                        "stream_id": "STREAM_1_RESIN",
                        "warehouse_id": "WH_BULK_RESIN",
                        "warehouse_cap_kg": 15000,
                        "part_id": "EPX_BASE_101",
                        "part_name": "Bisphenol-A Epoxy Base Resin",
                        "weekly_baseline_kg": 5000.0,
                    }
                ]
            )
            result = get_demand_predictions(upcoming)
            self.assertEqual(result.loc[0, "predicted_weekly_demand_kg"], 5000.0)
            self.assertEqual(result.loc[0, "predicted_spike_flag"], 0)
            self.assertEqual(
                result.loc[0, "forecast_method"],
                "baseline_fallback_missing_demand_model",
            )
        finally:
            demand_adapter.MODEL_PATH = original_path
            demand_adapter._MODEL_CHECKED = original_checked
            demand_adapter._MODEL = original_model

    def test_receiving_waits_for_actual_arrival_on_new_inbound_records(self):
        today = date(2027, 1, 3)
        product = {
            "part_id": "P1",
            "batches": [],
            "arrivals": [
                {
                    "batch_id": "PO-EARLY",
                    "qty_kg": 100,
                    "expected_arrival_date": date(2027, 1, 4),
                    "arrival_date": date(2027, 1, 4),
                    "delay_p10_arrival_date": date(2027, 1, 2),
                    "delay_p90_arrival_date": date(2027, 1, 6),
                    "actual_arrival_date": None,
                    "receipt_status": "in_transit",
                    "expiry": date(2027, 6, 1),
                }
            ],
        }
        # Neither the P10 date nor the central ETA proves physical receipt.
        self.assertEqual(receive_due_arrivals(product, today), [])
        self.assertEqual(product["batches"], [])
        self.assertEqual(len(product["arrivals"]), 1)

        record_actual_arrival(product, "PO-EARLY", today)
        self.assertEqual(
            product["arrivals"][0]["receipt_status"], "physically_arrived"
        )
        received = receive_due_arrivals(product, today)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["actual_arrival_date"], today)
        self.assertEqual(product["batches"][0]["qty_kg"], 100)
        self.assertEqual(product["arrivals"], [])

    def test_space_check_uses_delay_p10_date(self):
        today = date(2027, 1, 1)
        warehouse = {"warehouse_id": "WH", "warehouse_cap_kg": 100}
        products = [
            {
                "part_id": "A",
                "warehouse_id": "WH",
                "batches": [{"batch_id": "A1", "qty_kg": 50, "expiry": today + timedelta(days=90)}],
                "arrivals": [],
                "daily_demand_kg": 0,
            },
            {
                "part_id": "B",
                "warehouse_id": "WH",
                "batches": [],
                "arrivals": [
                    {
                        "qty_kg": 60,
                        "arrival_date": today + timedelta(days=2),
                        "delay_p10_arrival_date": today,
                        "delay_p90_arrival_date": today + timedelta(days=4),
                    }
                ],
                "daily_demand_kg": 0,
            },
        ]
        self.assertEqual(
            space_check(warehouse, products, today, horizon=0),
            [(today, 10.0)],
        )

    def test_availability_check_uses_delay_p90_date(self):
        today = date(2027, 1, 1)
        warehouse = {"warehouse_id": "WH", "warehouse_cap_kg": 500}
        products = [
            {
                "part_id": "A",
                "warehouse_id": "WH",
                "batches": [{"batch_id": "A1", "qty_kg": 15, "expiry": today + timedelta(days=90)}],
                "arrivals": [
                    {
                        "qty_kg": 20,
                        "arrival_date": today + timedelta(days=1),
                        "delay_p10_arrival_date": today + timedelta(days=1),
                        "delay_p90_arrival_date": today + timedelta(days=3),
                    }
                ],
                "daily_demand_kg": 10,
            }
        ]
        warnings = availability_check(warehouse, products, today, horizon=3)
        self.assertEqual(
            warnings,
            [
                (today + timedelta(days=2), "A", 5),
                (today + timedelta(days=3), "A", 10),
            ],
        )

    def test_supply_profiles_include_signed_empirical_delay_percentiles(self):
        delay_history = pd.read_csv(PACKAGE / "supplier_shipment_history.csv")
        profiles = build_supply_profiles(delay_history)
        aditya = profiles["DIL_RCT_301"]["tiers"]["Primary"]
        self.assertLess(aditya["delay_p10"], 0)
        self.assertGreater(aditya["delay_p90"], aditya["delay_p10"])
        self.assertAlmostEqual(
            aditya["delay_spread_80_days"],
            aditya["delay_p90"] - aditya["delay_p10"],
        )
        self.assertAlmostEqual(
            aditya["sigma_l_approx_days"],
            aditya["delay_spread_80_days"] / 2.563,
        )


if __name__ == "__main__":
    unittest.main()
