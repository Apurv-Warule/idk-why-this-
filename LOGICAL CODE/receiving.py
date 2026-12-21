"""Receive inbound purchase orders into usable FEFO batches."""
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
    """Move arrivals due today or earlier into the product's batch list.

    A receipt must carry an expiry date. All due arrivals are validated before
    any mutation, preventing a partial receive from being counted twice.
    Returns receipt dictionaries with batch ID, quantity and expiry provenance.
    """
    today = _as_date(today, "today")
    pending = []
    prepared_batches = []
    received = []
    existing_ids = {batch["batch_id"] for batch in product["batches"]}

    for index, arrival in enumerate(product["arrivals"], start=1):
        arrival_date = _as_date(arrival["arrival_date"], "arrival_date")
        if arrival_date > today:
            pending.append(arrival)
            continue

        qty_kg = float(arrival["qty_kg"])
        if qty_kg <= 0:
            raise ValueError(
                f"{product['part_id']} has a non-positive inbound quantity: {qty_kg}."
            )
        if arrival.get("expiry") is None:
            raise ValueError(
                f"{product['part_id']} arrival on {arrival_date} has no batch expiry. "
                "Add the supplier-confirmed expiry before receiving it."
            )

        batch_id = arrival.get("batch_id") or (
            f"{product['part_id']}-ARR-{arrival_date:%Y%m%d}-{index:03d}"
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
            }
        )

    # Commit the receipt only after every due arrival passes validation.
    product["batches"].extend(prepared_batches)
    product["arrivals"] = pending
    return received
