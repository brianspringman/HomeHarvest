"""
List Realtor.com for-sale properties with an open house on a specific date,
and render them on an interactive map color-coded by current time.

Edit LOCATION and TARGET_DATE below, then run:
    python open_houses_on_date.py

Writes (and overwrites on each run) three files into <repo_root>/open-house-list/:
    open_houses.csv      — one row per matching listing
    open_houses.html     — standalone Leaflet map with green/yellow/red house markers
    open_houses_wp.html  — same map as a WordPress-embeddable Custom HTML fragment

Open house times are in the property's local timezone.
"""

import json
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

from homeharvest import scrape_property

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "open-house-list"
OUTPUT_DIR.mkdir(exist_ok=True)

# --- Edit these values ---
LOCATION = "Charlotte, NC"            # metro area, city, ZIP, or address
TARGET_DATE = date(2026, 6, 6)       # the date you want open houses for
EXCLUDE_NEW_CONSTRUCTION = True       # skip listings flagged as new construction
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


def _is_new_construction(p) -> bool:
    if p.new_construction:
        return True
    if p.flags and p.flags.is_new_construction:
        return True
    return False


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
                "broker_name": p.advertisers.broker.name if p.advertisers and p.advertisers.broker else None,
                "office_name": p.advertisers.office.name if p.advertisers and p.advertisers.office else None,
                "office_email": p.advertisers.office.email if p.advertisers and p.advertisers.office else None,
                "agent_name": p.advertisers.agent.name if p.advertisers and p.advertisers.agent else None,
                "agent_email": p.advertisers.agent.email if p.advertisers and p.advertisers.agent else None,
                "new_construction": _is_new_construction(p),
                "latitude": p.latitude,
                "longitude": p.longitude,
                "mls_id": p.mls_id,
                "property_url": str(p.property_url) if p.property_url else None,
            })
            break  # one open house per listing per day
    return rows


_MAP_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Open Houses on __TARGET_DATE__</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
html, body, #map { height: 100%; margin: 0; }
.leaflet-popup-content {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 13px;
    line-height: 1.55;
    min-width: 220px;
}
.leaflet-popup-content a {
    display: inline-block;
    margin: 6px 4px 0 0;
    padding: 5px 10px;
    text-decoration: none;
    background: #2563eb;
    color: white;
    border-radius: 4px;
    font-weight: 500;
}
.leaflet-popup-content a.directions { background: #16a34a; }
</style>
</head>
<body>
<div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const PROPERTIES = __PROPERTIES_JSON__;

function escapeHtml(s) {
    if (s == null) return '';
    return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function parseLocalNaive(s) {
    const [datePart, timePart] = s.split(' ');
    const [y, m, d] = datePart.split('-').map(Number);
    const [h, mi, se] = timePart.split(':').map(Number);
    return new Date(y, m - 1, d, h, mi, se);
}

function computeColor(startStr, endStr) {
    const now = new Date();
    const start = parseLocalNaive(startStr);
    const end = parseLocalNaive(endStr);
    if (now >= start && now <= end) return '#22c55e';  // green: happening now
    if (now < start) return '#eab308';                 // yellow: upcoming
    return '#ef4444';                                  // red: over
}

function makeHouseIcon(color) {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" width="28" height="28">
        <polygon points="10,2 18,9 2,9" fill="${color}" stroke="#222" stroke-width="0.6"/>
        <rect x="3" y="9" width="14" height="9" fill="${color}" stroke="#222" stroke-width="0.6"/>
        <rect x="8" y="13" width="4" height="5" fill="#222"/>
    </svg>`;
    return L.divIcon({
        html: svg,
        className: '',
        iconSize: [28, 28],
        iconAnchor: [14, 26],
        popupAnchor: [0, -26]
    });
}

function fmtTime(s) {
    return s.split(' ')[1].substring(0, 5);
}

function buildPopupHTML(p) {
    const lines = [];
    lines.push(`<b>${escapeHtml(p.address)}</b>`);

    const stats = [];
    if (p.list_price != null) stats.push(`$${p.list_price.toLocaleString()}`);
    if (p.beds != null) stats.push(`${p.beds} bd`);
    if (p.baths_full != null) stats.push(`${p.baths_full} ba`);
    if (p.sqft != null) stats.push(`${p.sqft.toLocaleString()} sqft`);
    if (p.year_built != null) stats.push(`built ${p.year_built}`);
    if (stats.length) lines.push(stats.join(' · '));

    lines.push(`Open: ${fmtTime(p.open_house_start)}–${fmtTime(p.open_house_end)}`);

    const who = [];
    if (p.agent_name) who.push(`Agent: ${escapeHtml(p.agent_name)}`);
    if (p.office_name) who.push(`Office: ${escapeHtml(p.office_name)}`);
    if (who.length) lines.push(who.join(' | '));

    const links = [];
    if (p.property_url) {
        links.push(`<a href="${p.property_url}" target="_blank" rel="noopener">View Listing</a>`);
    }
    const dirUrl = `https://www.google.com/maps/dir/?api=1&destination=${p.latitude},${p.longitude}`;
    links.push(`<a class="directions" href="${dirUrl}">Get Directions</a>`);
    lines.push(links.join(''));

    return lines.join('<br>');
}

const map = L.map('map');
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; OpenStreetMap contributors'
}).addTo(map);

const markers = [];
PROPERTIES.forEach(p => {
    if (p.latitude == null || p.longitude == null) {
        console.warn('Skipping property with no coordinates:', p.address);
        return;
    }
    const color = computeColor(p.open_house_start, p.open_house_end);
    const marker = L.marker([p.latitude, p.longitude], { icon: makeHouseIcon(color) })
        .bindPopup(buildPopupHTML(p));
    marker.addTo(map);
    markers.push({ marker, data: p });
});

if (markers.length === 0) {
    map.setView([35.2271, -80.8431], 11);  // Charlotte fallback
} else if (markers.length === 1) {
    map.setView([markers[0].data.latitude, markers[0].data.longitude], 14);
} else {
    const group = L.featureGroup(markers.map(m => m.marker));
    map.fitBounds(group.getBounds().pad(0.2));
}

function refreshAllColors() {
    markers.forEach(({ marker, data }) => {
        const newColor = computeColor(data.open_house_start, data.open_house_end);
        marker.setIcon(makeHouseIcon(newColor));
    });
}
setInterval(refreshAllColors, 5 * 60 * 1000);  // re-render colors every 5 minutes
</script>
</body>
</html>
"""


_WP_FRAGMENT_TEMPLATE = """<!-- Open Houses map — paste this entire block into a WordPress Custom HTML block -->
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
#oh-map { height: 75vh; min-height: 400px; width: 100%; margin: 0; border-radius: 4px; }
.leaflet-popup-content {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 13px;
    line-height: 1.55;
    min-width: 220px;
}
.leaflet-popup-content a {
    display: inline-block;
    margin: 6px 4px 0 0;
    padding: 5px 10px;
    text-decoration: none;
    background: #2563eb;
    color: white;
    border-radius: 4px;
    font-weight: 500;
}
.leaflet-popup-content a.directions { background: #16a34a; }
</style>
<div id="oh-map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
(function() {
const PROPERTIES = __PROPERTIES_JSON__;

function escapeHtml(s) {
    if (s == null) return '';
    return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function parseLocalNaive(s) {
    const [datePart, timePart] = s.split(' ');
    const [y, m, d] = datePart.split('-').map(Number);
    const [h, mi, se] = timePart.split(':').map(Number);
    return new Date(y, m - 1, d, h, mi, se);
}

function computeColor(startStr, endStr) {
    const now = new Date();
    const start = parseLocalNaive(startStr);
    const end = parseLocalNaive(endStr);
    if (now >= start && now <= end) return '#22c55e';
    if (now < start) return '#eab308';
    return '#ef4444';
}

function makeHouseIcon(color) {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" width="28" height="28">
        <polygon points="10,2 18,9 2,9" fill="${color}" stroke="#222" stroke-width="0.6"/>
        <rect x="3" y="9" width="14" height="9" fill="${color}" stroke="#222" stroke-width="0.6"/>
        <rect x="8" y="13" width="4" height="5" fill="#222"/>
    </svg>`;
    return L.divIcon({
        html: svg,
        className: '',
        iconSize: [28, 28],
        iconAnchor: [14, 26],
        popupAnchor: [0, -26]
    });
}

function fmtTime(s) {
    return s.split(' ')[1].substring(0, 5);
}

function buildPopupHTML(p) {
    const lines = [];
    lines.push(`<b>${escapeHtml(p.address)}</b>`);

    const stats = [];
    if (p.list_price != null) stats.push(`$${p.list_price.toLocaleString()}`);
    if (p.beds != null) stats.push(`${p.beds} bd`);
    if (p.baths_full != null) stats.push(`${p.baths_full} ba`);
    if (p.sqft != null) stats.push(`${p.sqft.toLocaleString()} sqft`);
    if (p.year_built != null) stats.push(`built ${p.year_built}`);
    if (stats.length) lines.push(stats.join(' · '));

    lines.push(`Open: ${fmtTime(p.open_house_start)}–${fmtTime(p.open_house_end)}`);

    const who = [];
    if (p.agent_name) who.push(`Agent: ${escapeHtml(p.agent_name)}`);
    if (p.office_name) who.push(`Office: ${escapeHtml(p.office_name)}`);
    if (who.length) lines.push(who.join(' | '));

    const links = [];
    if (p.property_url) {
        links.push(`<a href="${p.property_url}" target="_blank" rel="noopener">View Listing</a>`);
    }
    const dirUrl = `https://www.google.com/maps/dir/?api=1&destination=${p.latitude},${p.longitude}`;
    links.push(`<a class="directions" href="${dirUrl}">Get Directions</a>`);
    lines.push(links.join(''));

    return lines.join('<br>');
}

const map = L.map('oh-map');
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; OpenStreetMap contributors'
}).addTo(map);

const markers = [];
PROPERTIES.forEach(p => {
    if (p.latitude == null || p.longitude == null) {
        console.warn('Skipping property with no coordinates:', p.address);
        return;
    }
    const color = computeColor(p.open_house_start, p.open_house_end);
    const marker = L.marker([p.latitude, p.longitude], { icon: makeHouseIcon(color) })
        .bindPopup(buildPopupHTML(p));
    marker.addTo(map);
    markers.push({ marker, data: p });
});

if (markers.length === 0) {
    map.setView([35.2271, -80.8431], 11);
} else if (markers.length === 1) {
    map.setView([markers[0].data.latitude, markers[0].data.longitude], 14);
} else {
    const group = L.featureGroup(markers.map(m => m.marker));
    map.fitBounds(group.getBounds().pad(0.2));
}

function refreshAllColors() {
    markers.forEach(({ marker, data }) => {
        const newColor = computeColor(data.open_house_start, data.open_house_end);
        marker.setIcon(makeHouseIcon(newColor));
    });
}
setInterval(refreshAllColors, 5 * 60 * 1000);
})();
</script>
"""


def generate_map_html(rows: list[dict], target_date: date) -> str:
    """Render the open-houses map as a self-contained HTML string."""
    properties_json = json.dumps(rows, default=str).replace("</", "<\\/")
    return (_MAP_TEMPLATE
            .replace("__PROPERTIES_JSON__", properties_json)
            .replace("__TARGET_DATE__", target_date.isoformat()))


def generate_wp_fragment_html(rows: list[dict]) -> str:
    """Render the WordPress-embeddable Custom HTML fragment."""
    properties_json = json.dumps(rows, default=str).replace("</", "<\\/")
    return _WP_FRAGMENT_TEMPLATE.replace("__PROPERTIES_JSON__", properties_json)


def main():
    print(f"Fetching for-sale listings in {LOCATION}...")
    properties = scrape_property(
        location=LOCATION,
        listing_type="for_sale",
        return_type="pydantic",
    )
    print(f"  {len(properties)} listings fetched")

    if EXCLUDE_NEW_CONSTRUCTION:
        before = len(properties)
        properties = [p for p in properties if not _is_new_construction(p)]
        print(f"  excluded {before - len(properties)} new construction listings")

    if EXCLUDE_AGENCIES:
        excludes_norm = [_normalize(t) for t in EXCLUDE_AGENCIES if t]
        before = len(properties)
        properties = [p for p in properties if not _matches_excluded_agency(p, excludes_norm)]
        print(f"  excluded {before - len(properties)} listings by agency match ({', '.join(EXCLUDE_AGENCIES)})")

    rows = open_houses_on(properties, TARGET_DATE)
    df = pd.DataFrame(rows)

    csv_path = OUTPUT_DIR / "open_houses.csv"
    html_path = OUTPUT_DIR / "open_houses.html"
    wp_path = OUTPUT_DIR / "open_houses_wp.html"

    df.to_csv(csv_path, index=False)
    html_path.write_text(generate_map_html(rows, TARGET_DATE), encoding="utf-8")
    wp_path.write_text(generate_wp_fragment_html(rows), encoding="utf-8")

    print(f"  {len(df)} listings with an open house on {TARGET_DATE}")
    print(f"  saved CSV to {csv_path}")
    print(f"  saved map to {html_path}")
    print(f"  saved WP fragment to {wp_path}")


if __name__ == "__main__":
    main()
