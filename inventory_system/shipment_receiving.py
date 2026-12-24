# Purpose: record a physical shipment arrival and move a validated inbound order into FEFO batches exactly once. Forecast dates alone do not prove that goods have arrived.

"""Receive physically arrived inbound purchase orders into usable FEFO batches."""
from datetime import date, datetime


def _as_date(value, field_name):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be a date or ISO YYYY-MM-DD string."
        ) from exc


def receive_due_arrivals(product, today):
    """Receive shipments using actual receipt dates, not predicted ETA dates.

    New-style inbound orders include actual_arrival_date=None while in transit.
    They remain inbound until the caller records the physical receipt date.
    Legacy records without that field continue to use arrival_date for the
    prototype's existing tests and demo fixtures.

    All due arrivals are validated before any mutation to avoid partial receipt.
    """
    today = _as_date(today, "today")
    pending = []
    prepared_batches = []
    received = []
    existing_ids = {batch["batch_id"] for batch in product["batches"]}

    for index, arrival in enumerate(product["arrivals"], start=1):
        if "actual_arrival_date" in arrival:
            actual_value = arrival["actual_arrival_date"]
            # Predicted P10/P90/expected dates are not proof of physical receipt.
            if actual_value is None:
                pending.append(arrival)
                continue
            receipt_date = _as_date(actual_value, "actual_arrival_date")
        else:
            # Backwards-compatible legacy/demo shape.
            receipt_date = _as_date(arrival["arrival_date"], "arrival_date")

        if receipt_date > today:
            pending.append(arrival)
            continue

        qty_kg = float(arrival["qty_kg"])
        if qty_kg <= 0:
            raise ValueError(
                f"{product['part_id']} has a non-positive inbound quantity: {qty_kg}."
            )
        if arrival.get("expiry") is None:
            raise ValueError(
                f"{product['part_id']} arrival on {receipt_date} has no batch expiry. "
                "Add the supplier-confirmed expiry before receiving it."
            )

        batch_id = arrival.get("batch_id") or (
            f"{product['part_id']}-ARR-{receipt_date:%Y%m%d}-{index:03d}"
        )
        if batch_id in existing_ids:
            raise ValueError(
                f"Duplicate batch_id {batch_id!r} while receiving {product['part_id']}."
            )

        expiry = _as_date(arrival["expiry"], "expiry")
        expiry_estimated = bool(arrival.get("expiry_estimated", False))
        prepared_batches.append(
            {
                "batch_id": batch_id,
                "qty_kg": qty_kg,
                "expiry": expiry,
                "expiry_estimated": expiry_estimated,
            }
        )
        existing_ids.add(batch_id)
        received.append(
            {
                "batch_id": batch_id,
                "qty_kg": qty_kg,
                "expiry_estimated": expiry_estimated,
                "actual_arrival_date": receipt_date,
            }
        )

    # Commit the receipt only after every due arrival passes validation.
    product["batches"].extend(prepared_batches)
    product["arrivals"] = pending
    return received

def record_actual_arrival(product, batch_id, actual_arrival_date):
    """Record the physical arrival event for one open purchase order.

    This updates the inbound record only; call receive_due_arrivals afterward
    to validate expiry and move the material into FEFO on-hand batches.
    """
    actual_date = _as_date(actual_arrival_date, "actual_arrival_date")
    matches = [
        arrival
        for arrival in product["arrivals"]
        if arrival.get("batch_id") == batch_id
    ]
    if len(matches) != 1:
        raise ValueError(
            f"Expected one open arrival with batch_id {batch_id!r}; "
            f"found {len(matches)}."
        )

    arrival = matches[0]
    if arrival.get("actual_arrival_date") is not None:
        raise ValueError(
            f"Actual arrival date is already recorded for {batch_id!r}."
        )

    arrival["actual_arrival_date"] = actual_date
    arrival["receipt_status"] = "physically_arrived"
    return arrival
