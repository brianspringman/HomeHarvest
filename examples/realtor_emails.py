"""
Pull all for-sale listings across a list of locations on Realtor.com and write
a deduplicated CSV of unique listing-agent emails — useful as a starting point
for a realtor distribution list.

Default LOCATIONS is the 11 counties of the Charlotte–Concord–Gastonia, NC–SC
Metropolitan Statistical Area (OMB definition).

Edit LOCATIONS / EXCLUDE_AGENCIES below, then run:
    python realtor_emails.py

Writes (and overwrites on each run) into <repo_root>/realtor-emails/:
    realtor_emails.csv   — one row per unique agent email

Note: this hits the live Realtor.com API once per location and walks every page
(up to the 10,000-result cap per location). Expect a few minutes for a full MSA.
"""

import re
from pathlib import Path

import pandas as pd

from homeharvest import scrape_property

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "realtor-emails"
OUTPUT_DIR.mkdir(exist_ok=True)

# --- Edit these values ---
LOCATIONS = [                         # Charlotte–Concord–Gastonia, NC–SC MSA (OMB)
    "Mecklenburg County, NC",
    "Cabarrus County, NC",
    "Gaston County, NC",
    "Iredell County, NC",
    "Union County, NC",
    "Rowan County, NC",
    "Lincoln County, NC",
    "Anson County, NC",
    "York County, SC",
    "Lancaster County, SC",
    "Chester County, SC",
]
EXCLUDE_AGENCIES = [                  # case/punctuation-insensitive substring match
    "Helen Adams",
    "Christie's",
    "Sotheby's",
    "OpenDoor",
]
# -----------------------------


def _normalize(s: str | None) -> str:
    """Lowercase, strip punctuation, collapse whitespace — for substring matching."""
    if not s:
        return ""
    s = re.sub(r"[^\w\s]", "", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _agency_names(p) -> list[str]:
    """Broker, office, and agent names from a property's advertisers block."""
    names = []
    if p.advertisers:
        adv = p.advertisers
        if adv.broker and adv.broker.name:
            names.append(adv.broker.name)
        if adv.office and adv.office.name:
            names.append(adv.office.name)
        if adv.agent and adv.agent.name:
            names.append(adv.agent.name)
    return names


def _matches_excluded_agency(p, normalized_terms: list[str]) -> bool:
    if not normalized_terms:
        return False
    for raw_name in _agency_names(p):
        name = _normalize(raw_name)
        for term in normalized_terms:
            if term and term in name:
                return True
    return False


def main():
    excludes_norm = [_normalize(t) for t in EXCLUDE_AGENCIES if t]

    # First agent_name seen wins per email. Email is the dedupe key, lowercased.
    by_email: dict[str, str | None] = {}
    total_fetched = 0
    total_kept = 0
    total_with_email = 0

    for location in LOCATIONS:
        print(f"Fetching for-sale listings in {location}...")
        properties = scrape_property(
            location=location,
            listing_type="for_sale",
            return_type="pydantic",
        )
        fetched = len(properties)
        total_fetched += fetched

        if excludes_norm:
            properties = [p for p in properties if not _matches_excluded_agency(p, excludes_norm)]
        kept = len(properties)
        total_kept += kept

        new_emails = 0
        with_email = 0
        for p in properties:
            if not (p.advertisers and p.advertisers.agent and p.advertisers.agent.email):
                continue
            email = p.advertisers.agent.email.strip().lower()
            if not email:
                continue
            with_email += 1
            if email in by_email:
                continue
            by_email[email] = p.advertisers.agent.name
            new_emails += 1
        total_with_email += with_email

        print(f"  {fetched} fetched, {fetched - kept} excluded, {with_email} with agent email, {new_emails} new unique emails")

    rows = [{"email": email, "agent_name": name} for email, name in sorted(by_email.items())]
    df = pd.DataFrame(rows)

    csv_path = OUTPUT_DIR / "realtor_emails.csv"
    df.to_csv(csv_path, index=False)

    print(f"\nTotal: {total_fetched} listings fetched across {len(LOCATIONS)} locations")
    print(f"       {total_kept} kept after agency exclusions")
    print(f"       {total_with_email} listings with an agent email")
    print(f"       {len(df)} unique agent emails")
    print(f"  saved CSV to {csv_path}")


if __name__ == "__main__":
    main()
