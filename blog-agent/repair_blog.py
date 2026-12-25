#!/usr/bin/env python3
"""Repair production blog data: remove the duplicate sitemap post and fix post 4's image credit."""
import argparse
import os
import re
import sys
import time
from typing import Dict, List, Optional

import requests

BACKEND_URL = os.getenv("SITE_BACKEND_URL", "https://rashi-portfolio-96cw.onrender.com").rstrip("/")
ADMIN_USER = os.getenv("ADMIN_USER", "").strip()
ADMIN_PASS = os.getenv("ADMIN_PASS", "")
CONFIRM = os.getenv("BLOG_REPAIR_CONFIRM", "").strip()

KEPT_SLUG = "stepbystep-guide-creating-a-sitemapxml-for-a-static-site"
DUPLICATE_SLUG = "how-to-create-a-sitemapxml-for-a-static-site-beginner-guide"
SITEMAP_KEYWORD = "sitemap.xml static site"
NEW_IMAGE_ALT = "Hand-drawn sitemap diagram on a whiteboard showing a homepage linked to About, Products and Contact pages."
NEW_CAPTION = "Image: fumingli on Pixabay"
NEW_WIDTH = "1200"
NEW_HEIGHT = "902"


def build_session() -> requests.Session:
    if not ADMIN_USER or not ADMIN_PASS:
        raise SystemExit("ADMIN_USER / ADMIN_PASS are not set.")
    session = requests.Session()
    session.headers.update({"User-Agent": "rashi-portfolio-repair/1.0"})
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


def fetch_posts(session: requests.Session) -> List[Dict]:
    r = session.get(f"{BACKEND_URL}/api/admin/blog", timeout=30)
    if not r.ok:
        raise SystemExit(f"Could not list blog posts: HTTP {r.status_code} {r.text[:200]}")
    body = r.json()
    return body.get("data") or []


def is_duplicate(post: Dict, kept_id: int) -> bool:
    pid = int(post.get("id") or 0)
    if pid == kept_id:
        return False
    slug = str(post.get("slug") or "").strip().lower()
    keyword = str(post.get("focusKeyword") or "").strip().lower()
    title = str(post.get("title") or "").strip().lower()
    if slug == DUPLICATE_SLUG:
        return True
    if keyword == SITEMAP_KEYWORD:
        return True
    if title == "how to create a sitemap.xml for a static site - beginner guide":
        return True
    return False


def find_kept_post(posts: List[Dict]) -> Optional[Dict]:
    matches = [p for p in posts if str(p.get("slug") or "").strip().lower() == KEPT_SLUG]
    if not matches:
        return None
    matches.sort(key=lambda p: int(p.get("id") or 0))
    return matches[0]


def fix_content_html(post: Dict) -> str:
    html = str(post.get("contentHtml") or "")
    image = str(post.get("image") or "").strip()
    if not image:
        image = f"https://rashisharma-portfolio.vercel.app/images/blog/{KEPT_SLUG}.jpg"
    figure = (
        f'<figure><img src="{image}" alt="{NEW_IMAGE_ALT}" '
        f'width="{NEW_WIDTH}" height="{NEW_HEIGHT}" loading="lazy" />'
        f'<figcaption>{NEW_CAPTION}</figcaption></figure>'
    )
    if re.search(r"<figure\b[^>]*>.*?</figure>", html, flags=re.S | re.I):
        return re.sub(r"<figure\b[^>]*>.*?</figure>", figure, html, count=1, flags=re.S | re.I)
    return figure + "\n\n" + html


def update_kept_post(session: requests.Session, post: Dict, dry_run: bool) -> None:
    new_html = fix_content_html(post)
    if post.get("imageAlt") == NEW_IMAGE_ALT and NEW_CAPTION in str(post.get("contentHtml") or ""):
        print(f"Post id={post.get('id')} already has the corrected image credit.")
        return
    print(f"Updating post id={post.get('id')}: imageAlt + sitemap image caption/credit.")
    if dry_run:
        return
    r = session.put(
        f"{BACKEND_URL}/api/admin/blog/{post.get('id')}",
        json={"imageAlt": NEW_IMAGE_ALT, "contentHtml": new_html},
        timeout=30,
    )
    if not r.ok:
        raise SystemExit(f"Updating post id={post.get('id')} failed: HTTP {r.status_code} {r.text[:300]}")


def delete_post(session: requests.Session, post: Dict, dry_run: bool) -> None:
    print(f"Deleting duplicate post id={post.get('id')} slug={post.get('slug')}")
    if dry_run:
        return
    r = session.delete(f"{BACKEND_URL}/api/admin/blog/{post.get('id')}", timeout=30)
    if not r.ok:
        raise SystemExit(f"Deleting post id={post.get('id')} failed: HTTP {r.status_code} {r.text[:300]}")


def verify(session: requests.Session, kept_id: int) -> None:
    time.sleep(2)
    posts = fetch_posts(session)
    print("Remaining posts:")
    for p in posts:
        print(f"  id={p.get('id')} status={p.get('status')} slug={p.get('slug')}")
    kept = next((p for p in posts if int(p.get("id") or 0) == kept_id), None)
    if not kept:
        raise SystemExit(f"Verification failed: kept post id={kept_id} is missing.")
    if NEW_CAPTION not in str(kept.get("contentHtml") or "") or kept.get("imageAlt") != NEW_IMAGE_ALT:
        raise SystemExit("Verification failed: kept post image credit/alt was not updated.")
    remaining_dupes = [p for p in posts if is_duplicate(p, kept_id)]
    if remaining_dupes:
        raise SystemExit("Verification failed: duplicate sitemap posts still exist: " + ", ".join(str(p.get("id")) for p in remaining_dupes))
    print("Verification passed.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Show planned changes without writing")
    args = parser.parse_args()

    if not args.dry_run and CONFIRM != "REPAIR":
        raise SystemExit("Refusing to modify production: set BLOG_REPAIR_CONFIRM=REPAIR.")

    session = build_session()
    posts = fetch_posts(session)
    kept = find_kept_post(posts)
    if not kept:
        raise SystemExit(f"Kept post not found (slug={KEPT_SLUG}); aborting.")
    kept_id = int(kept.get("id") or 0)

    duplicates = [p for p in posts if is_duplicate(p, kept_id)]
    if not duplicates:
        print("No duplicate sitemap posts found.")
    for post in duplicates:
        delete_post(session, post, args.dry_run)

    update_kept_post(session, kept, args.dry_run)

    if not args.dry_run:
        verify(session, kept_id)
    else:
        print("Dry run complete; no changes written.")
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
