"""
SUPPLIER DELAY PREDICTION ADAPTER

Purpose:
    Load the saved supplier-delay model and predict one central signed delay
    estimate for each purchase-order input row.

Compatibility:
    The model artifact was serialized with scikit-learn 1.9.1. The exact
    version is checked before loading the artifact.
"""
from pathlib import Path

import pandas as pd


BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "supplier_delay_model.joblib"
REQUIRED_SKLEARN_VERSION = "1.9.1"
_MODEL = None


def _load_model():
    # Reuse the model once loaded in this Python process.
    global _MODEL
    if _MODEL is not None:
        return _MODEL

    if not MODEL_PATH.exists():
        raise FileNotFoundError(
            f"Delay model not found at {MODEL_PATH}. "
            "Expected supplier_delay_model.joblib inside inventory_system/."
        )

    try:
        import joblib
        import sklearn
    except ImportError as exc:
        raise RuntimeError(
            "Delay prediction requires joblib and scikit-learn. "
            "Install the project dependencies first."
        ) from exc

    # Loading a serialized scikit-learn pipeline with another version is unsafe.
    if sklearn.__version__ != REQUIRED_SKLEARN_VERSION:
        raise RuntimeError(
            "supplier_delay_model.joblib was serialized with scikit-learn "
            f"{REQUIRED_SKLEARN_VERSION}, but this environment has "
            f"{sklearn.__version__}. Install the compatible version with: "
            f"python -m pip install scikit-learn=={REQUIRED_SKLEARN_VERSION}"
        )

    try:
        _MODEL = joblib.load(MODEL_PATH)
    except Exception as exc:
        raise RuntimeError(f"Could not load delay model at {MODEL_PATH}: {exc}") from exc
    return _MODEL


def get_delay_predictions(orders_df: pd.DataFrame, deadband_days: float = 0.75):
    """Return a point delay prediction and a non-negative reorder lead shift."""
    required = {
        "order_date", "expected_lead_days", "part_id", "warehouse_id",
        "supplier_name", "supplier_tier", "package_type", "package_count",
        "unit_weight_kg", "order_qty_kg", "warehouse_cap_kg",
        "shelf_life_days", "is_late_week_order",
    }
    missing = required.difference(orders_df.columns)
    if missing:
        raise ValueError(f"Delay prediction input is missing: {sorted(missing)}")
    if orders_df.empty:
        raise ValueError("Delay prediction input contains no orders.")

    out = orders_df.copy()

    # Derive calendar features from the purchase-order date for the model.
    order_dt = pd.to_datetime(out["order_date"], errors="raise")
    out["order_day_of_week"] = order_dt.dt.day_of_week
    out["order_month"] = order_dt.dt.month
    out["is_weekend_order"] = (out["order_day_of_week"] >= 5).astype(int)

    model = _load_model()
    predictions = model.predict(out)
    out["predicted_delay_days"] = (
        pd.Series(predictions, index=out.index).astype(float).round(2)
    )

    # Only a positive predicted delay above the deadband increases reorder lead.
    out["safety_lead_shift_days"] = (
        out["predicted_delay_days"]
        .where(out["predicted_delay_days"] >= deadband_days, 0.0)
        .round(2)
    )
    return out
