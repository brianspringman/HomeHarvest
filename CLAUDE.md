# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

HomeHarvest is a Python library that scrapes real estate listings from Realtor.com and returns them as pandas DataFrames, Pydantic models, or raw JSON. The public entry point is the single function `scrape_property()` exported from the top-level `homeharvest` package.

## Commands

This project uses Poetry. Python >= 3.9.

```bash
poetry install                  # install deps (including dev group)
poetry run pytest               # run the full test suite
poetry run pytest tests/test_realtor.py::test_realtor_pending_or_contingent   # run a single test
poetry run black --line-length=120 .    # format (also runs via pre-commit)
poetry build                    # build sdist + wheel
```

CI (`.github/workflows/publish-to-pypi.yml`) builds with Poetry on Python 3.10 and publishes to PyPI when a tag is pushed. Releases are tag-driven, and recent commits follow a "Version bump to X.Y.Z" convention — bump `pyproject.toml`'s `version` field when cutting a release.

**Tests hit the live Realtor.com API.** They are not mocked — they perform real GraphQL requests, depend on real listing data in specific cities/addresses (Surprise AZ, San Diego, Dallas, "2530 Al Lipscomb Way", etc.), and will fail if Realtor.com is rate-limiting, has changed its schema, or has rotated the listings being asserted against. Expect flakiness; debug by reading the actual API response before assuming a code bug.

## Architecture

### The request path

`homeharvest.scrape_property()` (in `homeharvest/__init__.py`) is a thin façade that:
1. Validates and normalizes all user inputs via helpers in `homeharvest/utils.py` (listing types, dates, limits, filter ranges, sort fields, datetime/timedelta coercion).
2. Auto-applies sort heuristics — e.g. `sort_by="last_update_date"` when `updated_since`/`updated_in_past_hours` is set, or `sort_by="pending_date"` for time-filtered PENDING queries — because pagination's early-termination optimization depends on a date-sorted server response.
3. Builds a `ScraperInput` Pydantic model and instantiates `RealtorScraper`.
4. For `return_type="pandas"`, post-processes each `Property` into a row using `ordered_properties` (the canonical column order in `utils.py`).

`ScraperInput` is the contract between the façade and the scraper — adding a new user-facing parameter means adding it in **three** places: the `scrape_property()` signature, the `ScraperInput` model (`homeharvest/core/scrapers/__init__.py`), and `Scraper.__init__` field-copying.

### The Realtor scraper

`RealtorScraper` (in `homeharvest/core/scrapers/realtor/__init__.py`) is the only scraper. It talks to `https://www.realtor.com/frontdoor/graphql` directly via `requests`. Key behaviors:

- **GraphQL string templating, not variables.** Filters (date ranges, beds/baths/sqft/price ranges, sort, status, foreclosure, `or_filters` for pending/contingent) are spliced into the query string with `%s` formatting in `general_search()`. The GraphQL fragments themselves live in `realtor/queries.py` (`GENERAL_RESULTS_QUERY`, `HOMES_DATA`, `SEARCH_SUGGESTIONS_QUERY`). Queries are minified before sending via `_minify_query()`.
- **Three search modes** picked from `location` shape: `address` (single-property lookup via `handle_home`), `comps` (radius search around an address using GeoJSON `[lon, lat]` coordinates), and `area` (city/zip/county/state). `handle_location()` calls a `Search_suggestions` GraphQL query to resolve the location string and decide which mode applies.
- **Pagination.** Page size is 200, max 10,000 results (Realtor API hard cap). After the first page, `parallel=True` (default) fetches all remaining pages via `ThreadPoolExecutor` and re-sorts by offset to preserve API order; `parallel=False` walks pages sequentially with `_should_fetch_more_pages()` early-termination when the last property's date falls outside the time filter. Within a single page, property processing also runs through a `ThreadPoolExecutor` (NUM_PROPERTY_WORKERS=20) and is re-sorted by original index to preserve order.
- **Auth.** Most requests use `DEFAULT_HEADERS` (web client headers from `core/scrapers/__init__.py`); a separate mobile-app token flow exists via `Scraper.get_access_token()` for endpoints that need it. A 403 without a proxy raises `AuthenticationError`; with a proxy it raises a generic Exception so tenacity retries.

### Client-side filtering (important)

The Realtor API has known limitations that the scraper compensates for **after** fetching:

- **Hour-precision dates.** The API only supports day-level date filtering. When `past_hours` is set, or `date_from`/`date_to` is parsed with hour precision (`detect_precision_and_convert` in `utils.py` decides this), the scraper expands the API request to cover full days, then narrows results with `_apply_hour_based_date_filter()`.
- **PENDING listings.** Server-side `pending_date` and `contract_date` filters are broken. The scraper queries PENDING as `FOR_SALE` + `or_filters: { contingent: true, pending: true }` and applies `_apply_pending_date_filter()` afterward. Contingent properties without a `pending_date` are kept (this is intentional — they have no date but are still relevant).
- **`last_update_date` filters.** `updated_since` / `updated_in_past_hours` are entirely client-side (`_apply_last_update_date_filter()`).
- **`return_type="raw"` bypasses `process_property()`.** Filters that normally live there (`exclude_pending`, `mls_only`) are re-applied in `_apply_raw_data_filters()` for raw output.
- **Final sort pass.** `_apply_sort()` re-sorts results client-side after filtering — necessary because filtering disrupts page-boundary ordering.

When adding a new filter, decide upfront whether the API supports it. Server-side filters go into the query template in `general_search()`; client-side filters go into one of the `_apply_*` methods called from `search()`. Time-based filters generally need both: a coarse server-side filter to limit the result set, plus a client-side pass for precision.

### Data shaping

`homeharvest/core/scrapers/models.py` defines the Pydantic models — `Property` is the root, with nested `Address`, `Description`, `Advertisers` (agent/broker/office/builder), `Estimate`, etc. `parsers.py` converts raw GraphQL dicts into these models (address parts, descriptions, photos, open houses, units, tax records, estimates, neighborhoods). `processors.py` ties it together via `process_property()` — applying `exclude_pending` / `mls_only` filters at the per-property level and optionally fetching extra detail via `process_extra_property_details()`. The DataFrame schema is fixed by `ordered_properties` in `utils.py`; new fields surfaced to pandas users need to be added there.

### Exceptions

Defined in `homeharvest/exceptions.py`: `InvalidListingType`, `InvalidDate`, `AuthenticationError` (the last carries the offending `response` object). User input validation raises these from `utils.py`.

## Examples / personal workflow

The `examples/` directory holds scripts that exercise the library for a recurring open-house workflow:

- `open_houses_on_date.py` — scrapes for-sale listings with an open house on `TARGET_DATE` (edit the constants at the top), filters out new construction and a configurable list of agencies, and writes three artifacts into `<repo_root>/open-house-list/`:
  - `open_houses.csv` (one row per listing)
  - `open_houses.html` (self-contained Leaflet map)
  - `open_houses_wp.html` (WordPress-embeddable fragment of the same map)
- `publish_to_wordpress.py` — POSTs the `_wp` fragment to a WordPress page via `wp-json/wp/v2/pages/{id}`. Credentials/page id come from `~/.wp_open_houses.json` (outside the repo and OneDrive). Run order: scrape script first, then publish.

**WordPress wpautop gotcha.** WordPress runs `wpautop()` on REST-API content, which inserts `<p>`/`<br />` tags around `<script>` and `<style>` blocks and breaks the embedded Leaflet map. `publish_to_wordpress.py` wraps the fragment in Gutenberg `<!-- wp:html -->…<!-- /wp:html -->` block delimiters before sending — the block parser treats that as a Custom HTML block and skips wpautop. Don't strip the wrapper. If the map ever publishes blank again, re-fetch the rendered page source and check whether `<p>` tags reappeared inside the script — that's the same failure mode.
