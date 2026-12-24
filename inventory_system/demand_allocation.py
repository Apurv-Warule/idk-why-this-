# Purpose: load completed weekly demand history, calculate each product's baseline X and spike allowance Y, and check the resulting allocation against each warehouse's capacity.

"""Build six-product X/Y planning limits from the master demand history.

X_kg: mean weekly baseline demand for the product.
Y_kg: 95th percentile of positive extra demand on weeks explicitly labelled as spikes.
These are weekly planning allocations, not live inventory quantities or a formal safety-stock formula.
"""
from pathlib import Path

import pandas as pd


INVENTORY_DIR = Path(__file__).resolve().parent
DEFAULT_DEMAND_CSV = INVENTORY_DIR / "weekly_demand_history.csv"

REQUIRED_COLUMNS = {
    "week_start",
    "stream_id",
    "warehouse_id",
    "warehouse_cap_kg",
    "part_id",
    "part_name",
    "weekly_baseline_kg",
    "weekly_demand_kg",
    "is_weekly_spike",
}


def load_demand_history(path=None, as_of=None):
    """Load completed weeks from only the six-product master demand CSV.

    The current week and future weeks are excluded so partially observed or
    simulated future rows cannot leak into historical X/Y calculations.
    Pass as_of for deterministic backtests.
    """
    csv_path = Path(path) if path is not None else DEFAULT_DEMAND_CSV
    if not csv_path.is_absolute():
        csv_path = (Path.cwd() / csv_path).resolve()
    if not csv_path.exists():
        raise FileNotFoundError(
            f"Demand history CSV not found: {csv_path}. "
            "Expected inventory_system/weekly_demand_history.csv."
        )

    df = pd.read_csv(csv_path)
    missing = REQUIRED_COLUMNS.difference(df.columns)
    if missing:
        raise ValueError(f"Demand CSV is missing required columns: {sorted(missing)}")
    if df.empty:
        raise ValueError("Demand history CSV contains no rows.")

    df = df.copy()
    df["week_start"] = pd.to_datetime(df["week_start"], errors="raise")
    numeric_columns = [
        "warehouse_cap_kg",
        "weekly_baseline_kg",
        "weekly_demand_kg",
        "is_weekly_spike",
    ]
    for column in numeric_columns:
        df[column] = pd.to_numeric(df[column], errors="raise")

    if df[list(REQUIRED_COLUMNS)].isna().any().any():
        raise ValueError("Demand history contains missing values in required columns.")
    if (df["weekly_baseline_kg"] < 0).any() or (df["weekly_demand_kg"] < 0).any():
        raise ValueError("Demand and baseline quantities must be non-negative.")
    if not df["is_weekly_spike"].isin([0, 1]).all():
        raise ValueError("is_weekly_spike must contain only 0 or 1.")

    duplicate_rows = df.duplicated(["week_start", "part_id"])
    if duplicate_rows.any():
        raise ValueError("Demand history has duplicate week_start + part_id records.")

    product_warehouses = df.groupby("part_id")["warehouse_id"].nunique()
    if (product_warehouses != 1).any():
        raise ValueError("Each product must belong to exactly one warehouse.")

    warehouse_capacities = df.groupby("warehouse_id")["warehouse_cap_kg"].nunique()
    if (warehouse_capacities != 1).any():
        raise ValueError("A warehouse has inconsistent capacity values.")

    as_of_date = pd.Timestamp(as_of).normalize() if as_of is not None else pd.Timestamp.today().normalize()
    current_week_start = as_of_date - pd.Timedelta(days=as_of_date.weekday())
    df = df[df["week_start"] < current_week_start].copy()
    if df.empty:
        raise ValueError("No completed demand weeks exist before the as-of date.")

    # This project is intentionally scoped to six products and three warehouses.
    if df["part_id"].nunique() != 6 or df["warehouse_id"].nunique() != 3:
        raise ValueError(
            "Expected exactly six products across exactly three warehouses; "
            f"found {df['part_id'].nunique()} products and "
            f"{df['warehouse_id'].nunique()} warehouses."
        )
    return df.sort_values(["week_start", "part_id"]).reset_index(drop=True)


def calculate_limits(df):
    """Return one X/Y planning row per product, preserving the master IDs."""
    missing = REQUIRED_COLUMNS.difference(df.columns)
    if missing:
        raise ValueError(f"Demand DataFrame is missing columns: {sorted(missing)}")

    rows = []
    for part_id, group in df.groupby("part_id", sort=False):
        if group["warehouse_id"].nunique() != 1:
            raise ValueError(f"{part_id} is assigned to multiple warehouses.")
        if group["warehouse_cap_kg"].nunique() != 1:
            raise ValueError(f"{part_id} has inconsistent warehouse capacities.")
        if group["part_name"].nunique() != 1 or group["stream_id"].nunique() != 1:
            raise ValueError(f"{part_id} has inconsistent product metadata.")

        baseline = group["weekly_baseline_kg"].astype(float)
        demand = group["weekly_demand_kg"].astype(float)
        spike_extra = (demand - baseline).clip(lower=0)
        flagged_spike_extra = spike_extra[group["is_weekly_spike"].astype(int) == 1]

        x_kg = float(baseline.mean())
        y_kg = (
            float(flagged_spike_extra.quantile(0.95))
            if not flagged_spike_extra.empty
            else 0.0
        )
        weekly_std = float(demand.std(ddof=1)) if len(demand) > 1 else 0.0

        rows.append(
            {
                "stream_id": group["stream_id"].iloc[0],
                "warehouse_id": group["warehouse_id"].iloc[0],
                "warehouse_cap_kg": float(group["warehouse_cap_kg"].iloc[0]),
                "part_id": part_id,
                "part_name": group["part_name"].iloc[0],
                "X_kg": x_kg,
                "Y_kg": y_kg,
                "total_limit_kg": x_kg + y_kg,
                "weekly_demand_std_kg": weekly_std,
                "weeks_observed": int(len(group)),
                "spike_weeks_observed": int((group["is_weekly_spike"] == 1).sum()),
            }
        )

    limits = pd.DataFrame(rows).sort_values("part_id").reset_index(drop=True)
    if len(limits) != 6:
        raise ValueError(f"Expected six product limits, calculated {len(limits)}.")
    return limits


def check_warehouse_capacity(limits):
    """Summarise X+Y allocations against each shared warehouse capacity."""
    required = {
        "warehouse_id",
        "warehouse_cap_kg",
        "X_kg",
        "Y_kg",
        "total_limit_kg",
    }
    missing = required.difference(limits.columns)
    if missing:
        raise ValueError(f"Limits DataFrame is missing columns: {sorted(missing)}")

    rows = []
    for warehouse_id, group in limits.groupby("warehouse_id", sort=True):
        capacities = group["warehouse_cap_kg"].unique()
        if len(capacities) != 1:
            raise ValueError(f"{warehouse_id} has inconsistent capacity values.")

        capacity = float(capacities[0])
        x_total = float(group["X_kg"].sum())
        y_total = float(group["Y_kg"].sum())
        allocated = x_total + y_total
        headroom = capacity - allocated
        rows.append(
            {
                "warehouse_id": warehouse_id,
                "warehouse_cap_kg": capacity,
                "X_kg": x_total,
                "Y_kg": y_total,
                "total_limit_kg": allocated,
                "headroom_kg": headroom,
                "utilization_pct": (allocated / capacity * 100) if capacity else 0.0,
                "capacity_ok": allocated <= capacity,
            }
        )
    return pd.DataFrame(rows)
