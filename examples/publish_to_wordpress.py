"""
Publish the WordPress map fragment to a private WordPress page.

One-time setup:
1. WP admin → Users → Profile → Application Passwords → create one (note the value).
2. Create C:\\Users\\<you>\\.wp_open_houses.json (NOT in OneDrive, NOT in this repo) with:
       {
           "site_url": "https://yourdomain.com",
           "user": "your_wp_username",
           "app_password": "xxxx xxxx xxxx xxxx xxxx xxxx",
           "page_id": 3979
       }

Run order:
    python examples/open_houses_on_date.py     # refresh the fragment
    python examples/publish_to_wordpress.py    # push it to WP
"""

import json
import sys
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth

FRAGMENT_PATH = Path(__file__).resolve().parent.parent / "open-house-list" / "open_houses_wp.html"
CONFIG_PATH = Path.home() / ".wp_open_houses.json"
REQUIRED_KEYS = ("site_url", "user", "app_password", "page_id")


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        sys.exit(
            f"ERROR: missing config file at {CONFIG_PATH}\n"
            f"Create it with keys: {', '.join(REQUIRED_KEYS)}"
        )
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"ERROR: {CONFIG_PATH} is not valid JSON: {e}")

    missing = [k for k in REQUIRED_KEYS if k not in cfg or cfg[k] in (None, "")]
    if missing:
        sys.exit(f"ERROR: {CONFIG_PATH} is missing keys: {', '.join(missing)}")
    if not cfg["site_url"].startswith("https://"):
        sys.exit(f"ERROR: site_url must start with https:// (got {cfg['site_url']!r})")
    return cfg


def main() -> None:
    cfg = load_config()

    if not FRAGMENT_PATH.exists():
        sys.exit(
            f"ERROR: fragment not found at {FRAGMENT_PATH}\n"
            f"Run examples/open_houses_on_date.py first."
        )
    fragment = FRAGMENT_PATH.read_text(encoding="utf-8")

    # Wrap in a Gutenberg Custom HTML block so WP's wpautop filter doesn't
    # mangle the <script>/<style> contents with stray <p> and <br /> tags.
    content = f"<!-- wp:html -->\n{fragment}\n<!-- /wp:html -->"

    url = f"{cfg['site_url'].rstrip('/')}/wp-json/wp/v2/pages/{cfg['page_id']}"
    auth = HTTPBasicAuth(cfg["user"], cfg["app_password"])

    print(f"Publishing {len(content):,} chars to {url}")
    response = requests.post(url, auth=auth, json={"content": content}, timeout=30)

    if response.status_code in (200, 201):
        data = response.json()
        print(f"  page id:  {data.get('id')}")
        print(f"  status:   {data.get('status')}")
        print(f"  modified: {data.get('modified')}")
        print(f"  link:     {data.get('link')}")
        return

    msg = {
        401: "Authentication failed. Check user + app_password in the config.",
        403: "Forbidden. Your WP user may lack permission to edit this page.",
        404: "Page not found. Check page_id and site_url.",
    }.get(response.status_code, f"HTTP {response.status_code}")
    sys.exit(f"ERROR: {msg}\n{response.text[:500]}")


if __name__ == "__main__":
    main()
