"""
List Realtor.com for-sale properties with an open house on a specific date.

Edit LOCATION and TARGET_DATE below, then run:
    python open_houses_on_date.py

Writes a CSV (open_houses_<date>.csv) with one row per matching listing.
Open house times are converted to the property's local timezone.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

from homeharvest import scrape_property

# --- Edit these two values ---
LOCATION = "Charlotte, NC"           # metro area, city, ZIP, or address
TARGET_DATE = date(2026, 5, 16)    # the date you want open houses for
# -----------------------------


def _to_local(dt: datetime | None, tz_name: str | None) -> datetime | None:
    """Return the datetime in the property's local time.

    Realtor's open-house API returns naive datetimes that are already in the
    property's local timezone, so naive inputs are returned unchanged. Aware
    inputs (should the API ever start sending them) are converted via tz_name.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt
    if not tz_name:
        return dt
    try:
        return dt.astimezone(ZoneInfo(tz_name))
    except ZoneInfoNotFoundError:
        return dt


def open_houses_on(properties, target_date: date) -> list[dict]:
    """One row per property whose open house falls on target_date (local time)."""
    rows = []
    for p in properties:
        if not p.open_houses:
            continue
        for oh in p.open_houses:
            if not oh.start_date:
                continue

            start = _to_local(oh.start_date, oh.time_zone)
            end = _to_local(oh.end_date, oh.time_zone)

            if start.date() != target_date:
                continue

            rows.append({
                "address": p.address.formatted_address if p.address else None,
                "city": p.address.city if p.address else None,
                "state": p.address.state if p.address else None,
                "zip": p.address.zip if p.address else None,
                "list_price": p.list_price,
                "beds": p.description.beds if p.description else None,
                "baths_full": p.description.baths_full if p.description else None,
                "baths_half": p.description.baths_half if p.description else None,
                "sqft": p.description.sqft if p.description else None,
                "year_built": p.description.year_built if p.description else None,
                "open_house_start": start.strftime("%Y-%m-%d %H:%M:%S") if start else None,
                "open_house_end": end.strftime("%Y-%m-%d %H:%M:%S") if end else None,
                "time_zone": oh.time_zone,
                "mls_id": p.mls_id,
                "property_url": str(p.property_url) if p.property_url else None,
            })
            break  # one open house per listing per day
    return rows


def main():
    print(f"Fetching for-sale listings in {LOCATION}...")
    properties = scrape_property(
        location=LOCATION,
        listing_type="for_sale",
        return_type="pydantic",
    )
    print(f"  {len(properties)} listings fetched")

    rows = open_houses_on(properties, TARGET_DATE)
    df = pd.DataFrame(rows)

    out = f"open_houses_{TARGET_DATE.isoformat()}.csv"
    df.to_csv(out, index=False)
    print(f"  {len(df)} listings with an open house on {TARGET_DATE}")
    print(f"  saved to {out}")


if __name__ == "__main__":
    main()
