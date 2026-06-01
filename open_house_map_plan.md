# Open House Map View — Enhancement Plan

**Status:** Approved, ready for implementation
**Scope:** Personal use only on the `brianspringman/HomeHarvest` fork. No upstream contribution.
**Target environment:** Eastern time zone only (Charlotte metro).

---

## 1. Overview

Add an HTML map output to the existing `examples/open_houses_on_date.py` script. After fetching and filtering open houses, the script writes **both** the existing CSV and a new sibling HTML file into a new `open-house-list/` directory at the repo root. Opening the HTML on a phone browser shows all open houses as house-shaped markers on a Leaflet/OpenStreetMap map, color-coded green/yellow/red based on whether the open house is happening now, upcoming, or over. Tapping a marker shows address, open-house times, a "View Listing" link to Realtor.com, and a "Get Directions" button that deep-links to Google Maps.

No API keys. No hosting required for basic use (OneDrive sync delivers the file to phone).

---

## 2. Tech stack

**Recommended:** Static HTML + Leaflet 1.9 (from CDN) + OpenStreetMap tiles + inline SVG icons + vanilla JavaScript.

| Requirement | Leaflet/OSM | Google Maps JS | Google My Maps | KML |
|---|---|---|---|---|
| No API key | Yes | No | No | No |
| Custom Monopoly-house icon | Yes (inline SVG) | Yes | No (preset library only) | Partial |
| Dynamic time-based color | Yes (JS at page-load + setInterval) | Yes | No (baked in at upload) | No |
| Works on phone browser | Yes | Yes | Redirects to app | Needs Google Earth |
| Zero account setup | Yes | No (billing-enabled key required) | Yes | Yes |

Rejected: Google Maps JS API (API key + billing setup friction), Google My Maps (no dynamic colors, no custom icon), KML (baked-in colors).

Leaflet loaded from CDN:
- `https://unpkg.com/leaflet@1.9.4/dist/leaflet.css`
- `https://unpkg.com/leaflet@1.9.4/dist/leaflet.js`
- OSM tiles: `https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png` (free, no key)

---

## 3. Output location — anchored to `open-house-list/`

Both files land in `<repo_root>/open-house-list/`, regardless of the working directory the script is invoked from. The directory is auto-created on first run.

```python
from pathlib import Path

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "open-house-list"
OUTPUT_DIR.mkdir(exist_ok=True)

csv_path = OUTPUT_DIR / f"open_houses_{TARGET_DATE.isoformat()}.csv"
html_path = OUTPUT_DIR / f"open_houses_{TARGET_DATE.isoformat()}.html"
```

**Recommendation:** add `open-house-list/` to `.gitignore` so generated files don't end up in version control. Tidiness only — for personal use on your fork it's not critical.

---

## 4. Color logic — simplified for Eastern Time only

Because (a) you only use this in Eastern time, (b) Charlotte properties are in ET, (c) Realtor's API returns open-house times as **naive** local-time strings (already in the property's local TZ), and (d) your phone is also in ET — the timezone math collapses entirely. No `Intl.DateTimeFormat` projection, no IANA name resolution, no alias table for the `"EST"` label.

JS just compares phone's local `new Date()` to naive strings parsed as local-time components:

```js
function parseLocalNaive(s) {
    // "2026-05-16 10:00:00" → Date in browser-local time
    // Explicit component parsing because `new Date(string)` is inconsistent
    // across browsers (Safari is strict about ISO format).
    const [datePart, timePart] = s.split(' ');
    const [y, m, d] = datePart.split('-').map(Number);
    const [h, mi, se] = timePart.split(':').map(Number);
    return new Date(y, m - 1, d, h, mi, se);
}

function computeColor(startStr, endStr) {
    const now = new Date();
    const start = parseLocalNaive(startStr);
    const end = parseLocalNaive(endStr);
    if (now >= start && now <= end) return '#22c55e';  // green
    if (now < start) return '#eab308';                 // yellow
    return '#ef4444';                                  // red
}
```

**Documented limitation:** if `LOCATION` is ever changed to a metro outside Eastern time (Denver, San Diego, Chicago), the colors will be wrong because phone-local "now" will be in the wrong TZ relative to property-local times. Fix path when needed: project `now` into the property's TZ using `Intl.DateTimeFormat`. Out of scope for stated use.

---

## 5. Monopoly-house icon

Inline SVG returned by an `L.divIcon`, colored at marker-creation time by passing a CSS color into the template. No hosted images. Three DOM elements per icon: triangular roof polygon + body rect + door rect.

```js
function makeHouseIcon(color) {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" width="28" height="28">
        <polygon points="10,2 18,9 2,9" fill="${color}" stroke="#222" stroke-width="0.5"/>
        <rect x="3" y="9" width="14" height="9" fill="${color}" stroke="#222" stroke-width="0.5"/>
        <rect x="8" y="13" width="4" height="5" fill="#222"/>
    </svg>`;
    return L.divIcon({
        html: svg,
        className: '',           // suppress default Leaflet div styling
        iconSize: [28, 28],
        iconAnchor: [14, 26],    // bottom-center of house body
        popupAnchor: [0, -26]
    });
}
```

Dimensions can be tweaked once you see it on phone.

---

## 6. Popup content — null fields hidden

The popup builds line-by-line; null/missing fields are skipped entirely (no "N/A" placeholders, no empty rows).

```js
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

    const fmtTime = s => s.split(' ')[1].substring(0, 5);  // "10:00:00" → "10:00"
    lines.push(`Open: ${fmtTime(p.open_house_start)} – ${fmtTime(p.open_house_end)}`);

    const who = [];
    if (p.agent_name) who.push(`Agent: ${escapeHtml(p.agent_name)}`);
    if (p.office_name) who.push(`Office: ${escapeHtml(p.office_name)}`);
    if (who.length) lines.push(who.join(' | '));

    lines.push(`<a href="${p.property_url}" target="_blank">View Listing</a>`);
    lines.push(`<a href="https://www.google.com/maps/dir/?api=1&destination=${p.latitude},${p.longitude}">Get Directions</a>`);

    return lines.join('<br>');
}
```

Use a small `escapeHtml()` helper to prevent any breakage from agent/office names with quotes or angle brackets.

---

## 7. Auto-refresh — every 5 minutes

`setInterval` re-runs `computeColor()` for each marker and updates the icon. Page stays accurate as the day progresses without manual reload. Pure JS work, no network calls, negligible battery impact.

```js
function refreshAllColors() {
    markers.forEach(({ marker, data }) => {
        const newColor = computeColor(data.open_house_start, data.open_house_end);
        marker.setIcon(makeHouseIcon(newColor));
    });
}
setInterval(refreshAllColors, 5 * 60 * 1000);  // 5 minutes
```

`markers` is built during initial render as `{ marker, data }` pairs so the refresh can reference the original property data.

---

## 8. Map framing

After all markers are created:

```js
if (markers.length === 0) {
    map.setView([35.2271, -80.8431], 11);  // Charlotte center, zoom 11
} else if (markers.length === 1) {
    map.setView([markers[0].data.latitude, markers[0].data.longitude], 14);
} else {
    const group = L.featureGroup(markers.map(m => m.marker));
    map.fitBounds(group.getBounds().pad(0.2));  // 20% padding
}
```

---

## 9. "Get Directions" deep-link

Google Maps URL scheme works on both Android (opens native app) and iOS (opens Google Maps if installed, else Maps.app or browser fallback):

```
https://www.google.com/maps/dir/?api=1&destination=<lat>,<lng>
```

No platform detection needed.

---

## 10. Phone delivery

**Recommended: OneDrive sync.** Your repo lives at `C:\Users\brian\OneDrive\Documents\Coding\HomeHarvest`, so files written into `open-house-list/` auto-sync to the cloud. On the phone:

1. Open the OneDrive app
2. Navigate to `Documents/Coding/HomeHarvest/open-house-list/`
3. Tap `open_houses_<date>.html` → "Open in browser"

Test this once before relying on it in the field — some OneDrive mobile clients open HTML in a sandboxed in-app preview that breaks CDN-loaded Leaflet. Fallback if that happens: use OneDrive's "Share link" feature to get an HTTPS URL and open that in mobile Chrome/Safari.

**Backup option: GitHub Pages.** Enable Pages on a separate `gh-pages` branch of your fork. After running the script, push the HTML to that branch. Stable URL like `https://brianspringman.github.io/HomeHarvest/open_houses.html`. Requires a push step after each run; bookmark the URL on your phone.

---

## 11. Data flow

1. Existing logic in `open_houses_on()` builds the row dict per matching property. **Add `latitude` and `longitude`** to that dict (sourced from `Property.latitude` and `Property.longitude`, already populated by the scraper).
2. `main()` writes the CSV to `open-house-list/open_houses_<date>.csv` (existing behavior, just relocated).
3. `main()` calls a new `generate_map_html(rows) -> str` function and writes its return value to `open-house-list/open_houses_<date>.html`.
4. `generate_map_html()` inlines `json.dumps(rows)` as a JS `const PROPERTIES` in a `<script>` block. All map JS (icon builder, color logic, popup builder, marker loop, fitBounds, setInterval) is embedded inline. No separate template file.

---

## 12. File-by-file changes

| File | Change | Lines |
|---|---|---|
| `examples/open_houses_on_date.py` | Add `import json` and `from pathlib import Path` | 2 |
| `examples/open_houses_on_date.py` | Add `OUTPUT_DIR = Path(__file__).resolve().parent.parent / "open-house-list"` and `OUTPUT_DIR.mkdir(exist_ok=True)` | 2 |
| `examples/open_houses_on_date.py` | Add `latitude` and `longitude` keys to row dict in `open_houses_on()` | 2 |
| `examples/open_houses_on_date.py` | Change CSV write to use `OUTPUT_DIR / f"open_houses_{...}.csv"` | 1 |
| `examples/open_houses_on_date.py` | Add `generate_map_html(rows: list[dict]) -> str` function | ~100 |
| `examples/open_houses_on_date.py` | In `main()`, write HTML next to CSV; print path | 4 |
| `.gitignore` | Add `open-house-list/` (optional but recommended) | 1 |

No new files. No changes to the library tree under `homeharvest/`.

---

## 13. Acceptance criteria

- Running `python examples/open_houses_on_date.py` from any directory creates `<repo_root>/open-house-list/` if missing, and writes both `open_houses_<date>.csv` and `open_houses_<date>.html` into it.
- The CSV gains two new columns: `latitude`, `longitude`.
- Opening the HTML on desktop or mobile shows a Leaflet/OSM map with house-shaped markers — one per listing with non-null lat/long.
- Markers are green / yellow / red based on phone's current local time relative to the open-house window.
- Marker icons re-render every 5 minutes via `setInterval` without manual reload.
- Tapping a marker shows a popup with address, price/beds/baths/sqft/year (only the non-null fields), open-house window, agent/office (if present), "View Listing" link, "Get Directions" link.
- "Get Directions" opens Google Maps navigation to the property's lat/long on phone.
- Properties with null lat/long are skipped silently in the map (still in the CSV) with a console.warn per skipped record.
- Empty result set still produces a valid HTML page centered on Charlotte at zoom 11.
- No new Python dependencies — `json` and `pathlib` are stdlib.

---

## 14. Risks and open items

- **Realtor lat/long availability** — low risk; `Property.latitude` / `longitude` are populated by `parsers.py` for ~95%+ of listings. A handful of skipped markers on first run is expected.
- **OneDrive HTML preview on phone** — test once before relying on it. Mitigation noted in §10.
- **Cross-timezone usage** — documented limitation in §4. Not a risk for stated Charlotte/ET-only use.
- **Leaflet CDN dependency** — phone must have cellular/wifi to load Leaflet on first map open. For fully-offline use you'd inline ~42 KB of minified Leaflet into the HTML. Out of scope.
