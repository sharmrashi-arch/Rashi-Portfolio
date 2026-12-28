#!/usr/bin/env python3
"""Update public site settings on the production backend (admin API)."""
import os
import re
import sys
import time
from typing import Dict

import requests

BACKEND_URL = os.getenv("SITE_BACKEND_URL", "https://rashi-portfolio-96cw.onrender.com").rstrip("/")
ADMIN_USER = os.getenv("ADMIN_USER", "").strip()
ADMIN_PASS = os.getenv("ADMIN_PASS", "")
CONFIRM = os.getenv("SITE_UPDATE_CONFIRM", "").strip()
CONTACT_EMAIL = os.getenv("SITE_CONTACT_EMAIL", "").strip()
HERO_IMAGE = os.getenv("SITE_HERO_IMAGE", "").strip()
ALLOWED_FIELDS = ("contactEmail", "heroImage")


def build_session() -> requests.Session:
    if not ADMIN_USER or not ADMIN_PASS:
        raise SystemExit("ADMIN_USER / ADMIN_PASS are not set.")
    session = requests.Session()
    session.headers.update({"User-Agent": "rashi-portfolio-site-update/1.0"})
    r = session.post(
        f"{BACKEND_URL}/api/admin/login",
        json={"username": ADMIN_USER, "password": ADMIN_PASS},
        timeout=30,
    )
    if r.status_code == 401:
        raise SystemExit("Admin login failed (401).")
    if r.status_code == 429:
        raise SystemExit("Admin login rate-limited (429); try again later.")
    if not r.ok:
        raise SystemExit(f"Admin login failed: HTTP {r.status_code} {r.text[:200]}")
    return session


def fetch_admin_site(session: requests.Session) -> Dict:
    r = session.get(f"{BACKEND_URL}/api/admin/site", timeout=30)
    if not r.ok:
        raise SystemExit(f"Could not read admin site settings: HTTP {r.status_code} {r.text[:200]}")
    body = r.json()
    if not body.get("ok"):
        raise SystemExit(f"Admin site settings error: {body.get('error') or r.text[:200]}")
    return body.get("data") or {}


def fetch_public_site(session: requests.Session) -> Dict:
    r = session.get(f"{BACKEND_URL}/api/site", timeout=30)
    if not r.ok:
        raise SystemExit(f"Could not read public site settings: HTTP {r.status_code} {r.text[:200]}")
    body = r.json()
    if not body.get("ok"):
        raise SystemExit(f"Public site settings error: {body.get('error') or r.text[:200]}")
    return (body.get("data") or {}).get("site") or {}


def validate_payload(payload: Dict) -> None:
    if "contactEmail" in payload and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", payload["contactEmail"]):
        raise SystemExit(f"Invalid contact email: {payload['contactEmail']!r}")
    if "heroImage" in payload:
        value = payload["heroImage"]
        if not (value.startswith("images/") or value.startswith("https://") or value.startswith("http://")):
            raise SystemExit(f"Invalid hero image path/URL: {value!r}")


def main() -> int:
    payload = {}
    if CONTACT_EMAIL:
        payload["contactEmail"] = CONTACT_EMAIL
    if HERO_IMAGE:
        payload["heroImage"] = HERO_IMAGE

    if not payload:
        raise SystemExit("Nothing to update: set SITE_CONTACT_EMAIL and/or SITE_HERO_IMAGE.")
    validate_payload(payload)

    dry_run = "--dry-run" in sys.argv
    if not dry_run and CONFIRM != "UPDATE":
        raise SystemExit("Refusing to modify production: set SITE_UPDATE_CONFIRM=UPDATE.")

    session = build_session()
    before = fetch_admin_site(session)
    print("Before:")
    for key in ALLOWED_FIELDS:
        print(f"  {key} = {before.get(key)!r}")

    changes = {k: v for k, v in payload.items() if before.get(k) != v}
    if not changes:
        print("Production already has the requested values; nothing changed.")
        return 0

    print("Planned changes:")
    for key, value in changes.items():
        print(f"  {key}: {before.get(key)!r} -> {value!r}")
    if dry_run:
        print("Dry run complete; no changes written.")
        return 0

    r = session.put(f"{BACKEND_URL}/api/admin/site", json=changes, timeout=30)
    if not r.ok:
        raise SystemExit(f"Updating site settings failed: HTTP {r.status_code} {r.text[:300]}")
    body = r.json()
    if not body.get("ok"):
        raise SystemExit(f"Updating site settings failed: {body.get('error') or r.text[:300]}")

    time.sleep(2)
    after = fetch_public_site(session)
    print("After (public /api/site):")
    for key in changes:
        print(f"  {key} = {after.get(key)!r}")
        if after.get(key) != changes[key]:
            raise SystemExit(f"Verification failed for {key}: expected {changes[key]!r}, got {after.get(key)!r}")
    print("Verification passed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as e:
        if e.code:
            print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(e.code if isinstance(e.code, int) else 1)
    except Exception as e:
        print(f"UNEXPECTED ERROR: {e}", file=sys.stderr)
        sys.exit(1)
