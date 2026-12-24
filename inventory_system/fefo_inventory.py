# Purpose: manage expiry and batch issue. It writes off expired batches, issues stock in First-Expiry-First-Out order and identifies batches approaching expiry.

from datetime import timedelta


def write_off_expired(batches, today):
    dead = []
    for batch in batches:
        if batch["expiry"] < today and batch["qty_kg"] > 0:
            dead.append((batch["batch_id"], batch["qty_kg"]))
            batch["qty_kg"] = 0
    return dead


def fefo_issue(batches, qty_kg, today):
    """Earliest expiry first. Returns (picks, still_missing_kg)."""
    write_off_expired(batches, today)
    picks, left_kg = [], qty_kg
    for batch in sorted(batches, key=lambda item: item["expiry"]):
        if left_kg <= 0:
            break
        take_kg = min(batch["qty_kg"], left_kg)
        if take_kg > 0:
            batch["qty_kg"] -= take_kg
            left_kg -= take_kg
            picks.append((batch["batch_id"], take_kg))
    return picks, left_kg


def at_risk(batches, today, within_days=5):
    return [
        batch["batch_id"]
        for batch in batches
        if batch["qty_kg"] > 0
        and today <= batch["expiry"] <= today + timedelta(days=within_days)
    ]
