# Purpose: load the saved supplier-delay model, validate its scikit-learn version and input schema, and return its central signed delay prediction plus the reorder lead-time adjustment.

"""Supplier-delay prediction adapter for delay_model_v2.joblib.

The saved pipeline was serialized with scikit-learn 1.9.1. Loading it under a
different scikit-learn version can break tree deserialization or produce
unreliable results, so this adapter checks the version before unpickling.
"""
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "supplier_delay_model.joblib"
REQUIRED_SKLEARN_VERSION = "1.9.1"
_MODEL = None


def _load_model():
    global _MODEL
    if _MODEL is not None:
        return _MODEL

    if not MODEL_PATH.exists():
        raise FileNotFoundError(
            f"Delay model not found at {MODEL_PATH}. "
            "Add inventory_system/supplier_delay_model.joblib to the project."
        )

    try:
        import joblib
        import sklearn
    except ImportError as exc:
        raise RuntimeError(
            "Delay prediction requires joblib and scikit-learn. "
            "Install the project dependencies first."
        ) from exc

    if sklearn.__version__ != REQUIRED_SKLEARN_VERSION:
        raise RuntimeError(
            "delay_model_v2.joblib was serialized with scikit-learn "
            f"{REQUIRED_SKLEARN_VERSION}, but this environment has "
            f"{sklearn.__version__}. Install the compatible version with: "
            f"python -m pip install scikit-learn=={REQUIRED_SKLEARN_VERSION}"
        )

    try:
        _MODEL = joblib.load(MODEL_PATH)
    except Exception as exc:
        raise RuntimeError(
            f"Could not load delay model at {MODEL_PATH}: {exc}"
        ) from exc
    return _MODEL


def get_delay_predictions(
    orders_df: pd.DataFrame,
    deadband_days: float = 0.75,
) -> pd.DataFrame:
    """Return signed delay predictions and a non-negative reorder lead shift."""
    required = {
        "order_date",
        "expected_lead_days",
        "part_id",
        "warehouse_id",
        "supplier_name",
        "supplier_tier",
        "package_type",
        "package_count",
        "unit_weight_kg",
        "order_qty_kg",
        "warehouse_cap_kg",
        "shelf_life_days",
        "is_late_week_order",
    }
    missing = required.difference(orders_df.columns)
    if missing:
        raise ValueError(f"Delay prediction input is missing: {sorted(missing)}")
    if orders_df.empty:
        raise ValueError("Delay prediction input contains no orders.")

    out = orders_df.copy()
    order_dt = pd.to_datetime(out["order_date"], errors="raise")
    out["order_day_of_week"] = order_dt.dt.day_of_week
    out["order_month"] = order_dt.dt.month
    out["is_weekend_order"] = (out["order_day_of_week"] >= 5).astype(int)

    model = _load_model()
    preds = model.predict(out)
    out["predicted_delay_days"] = pd.Series(preds, index=out.index).astype(float).round(2)
    out["safety_lead_shift_days"] = (
        out["predicted_delay_days"]
        .where(out["predicted_delay_days"] >= deadband_days, 0.0)
        .round(2)
    )
    return out
