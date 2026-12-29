#!/usr/bin/env python3
"""Blog automation: picks a topic, researches, writes, gets image, publishes to the portfolio site."""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import List, Dict, Optional
from urllib.parse import urlencode

import requests
from PIL import Image

from config import (
    GROQ_API_KEY,
    GROQ_MODEL,
    SERPAPI_KEY,
    PIXABAY_API_KEY,
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    GOOGLE_REFRESH_TOKEN,
    BLOGGER_BLOG_ID,
    SITE_URL,
    SITE_BACKEND_URL,
    ADMIN_USER,
    ADMIN_PASS,
    AI_DISCLOSURE,
    TIMEOUT,
    MAX_RETRIES,
)

TOPICS_FILE = Path(__file__).with_name("topics.json")
POSTED_FILE = Path(__file__).with_name("state") / "posted.json"

MAX_GROQ_ATTEMPTS = 3
MIN_WORDS = 550
MAX_WORDS = 1200
TARGET_WORDS = "800-950"
MAX_TOKENS = 3000
DEFAULT_LABELS = ["web development", "seo", "beginners"]

# Cloudflare (Pixabay etc.) blocks Python's default UA — use a browser one.
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# ────────────────────────── helpers ──────────────────────────

def slugify(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = re.sub(r"[\s-]+", "-", text).strip("-")
    return text[:80]


def word_count(html: str) -> int:
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    return len(text.split())


def retry_post(url: str, **kwargs) -> requests.Response:
    headers = dict(kwargs.pop("headers", {}) or {})
    headers.setdefault("User-Agent", BROWSER_UA)
    last_err = None
    for _ in range(MAX_RETRIES + 1):
        try:
            return requests.post(url, headers=headers, timeout=TIMEOUT, **kwargs)
        except requests.RequestException as e:
            last_err = e
            time.sleep(1)
    raise last_err


def retry_get(url: str, **kwargs) -> requests.Response:
    headers = dict(kwargs.pop("headers", {}) or {})
    headers.setdefault("User-Agent", BROWSER_UA)
    last_err = None
    for _ in range(MAX_RETRIES + 1):
        try:
            return requests.get(url, headers=headers, timeout=TIMEOUT, **kwargs)
        except requests.RequestException as e:
            last_err = e
            time.sleep(1)
    raise last_err


# ────────────────────────── topics ──────────────────────────

def load_topics() -> List[Dict]:
    with open(TOPICS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_topics(topics: List[Dict]) -> None:
    with open(TOPICS_FILE, "w", encoding="utf-8") as f:
        json.dump(topics, f, indent=2, ensure_ascii=False)


def load_posted() -> List[Dict]:
    if POSTED_FILE.exists():
        with open(POSTED_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_posted(posted: List[Dict]) -> None:
    with open(POSTED_FILE, "w", encoding="utf-8") as f:
        json.dump(posted, f, indent=2, ensure_ascii=False)


def pick_topic(topics: List[Dict], topic_id: Optional[int]) -> Optional[Dict]:
    if topic_id:
        for t in topics:
            if t["id"] == topic_id:
                return t
        raise SystemExit(f"Topic ID {topic_id} not found")
    for t in topics:
        if not t.get("used", False):
            return t
    return None


# ────────────────────────── labels ──────────────────────────

def normalize_labels(labels: List[str], topic_keyword: str = "") -> List[str]:
    cleaned: List[str] = []
    seen: set = set()
    for raw in labels:
        if not raw:
            continue
        s = str(raw).strip().lower()
        if not s or s in seen:
            continue
        seen.add(s)
        cleaned.append(s)

    if len(cleaned) > 5:
        cleaned = cleaned[:5]

    # Fill only if fewer than 3 labels
    if len(cleaned) < 3:
        fillers: List[str] = []
        if topic_keyword:
            tk = topic_keyword.strip().lower()
            if tk and tk not in seen:
                fillers.append(tk)
        for f in DEFAULT_LABELS:
            if f not in seen:
                fillers.append(f)

        for f in fillers:
            if len(cleaned) >= 5:
                break
            if f not in seen:
                cleaned.append(f)
                seen.add(f)

    return cleaned[:5]


# ────────────────────────── SerpAPI research ──────────────────────────

def serpapi_research(keyword: str) -> Dict:
    url = "https://serpapi.com/search.json"
    params = {"engine": "google", "q": keyword, "hl": "en", "gl": "in", "api_key": SERPAPI_KEY}
    try:
        r = retry_get(url, params=params)
        if r.status_code != 200:
            return {}
        data = r.json()
        return {
            "questions": [q.get("question", "") for q in data.get("related_questions", [])[:3]],
            "searches": [s.get("query", "") for s in data.get("related_searches", [])[:5]],
            "organic": [
                {"title": o.get("title", ""), "snippet": o.get("snippet", "")}
                for o in data.get("organic_results", [])[:5]
            ],
        }
    except Exception:
        return {}


# ────────────────────────── Groq generation ──────────────────────────

SYSTEM_PROMPT = """You are an SEO content writer for a beginner-friendly developer blog.
Write in simple, clear English. Target 800-900 words.
Output ONLY valid JSON with these keys:
title, meta_description (max 155 chars), labels (exactly 4 short strings), image_queries, image_keywords, image_alt, html_body.

Image rules:
- image_queries: array of exactly 3 photo-search queries (2-4 words each), ordered most to least relevant.
- Pixabay returns real photographs. Every query must describe a SCENE a photographer would shoot for this article: concrete, visible objects.
- Never use abstract or technical terms that have a different real-world meaning. Example: for an article about "environment variables" do NOT search "environment" or "environment variables" (you will get forests and plants) — use "code screen", "server room", "developer desk" instead.
- image_keywords: array of 8 short lowercase content words from the article, used to verify a photo actually matches (e.g. ["code", "screen", "editor", "server", "developer", "terminal", "config", "web"]).
- image_alt: one sentence describing the intended photo.

Rules for html_body:
- No <h1>. Use <h2> for sections, <h3> for subsections.
- Use <p> and <ul><li> only.
- Intro paragraph, 3-5 sections, short conclusion.
- Answer 2-3 "People also ask" questions naturally in sections.
- One link to the author's portfolio at the end: <a href="SITE_URL">Rashi Sharma's portfolio</a>
- No placeholders like [Your Name].
- HONESTY: Do NOT invent personal experiences, client stories, statistics, quotes, prices, dates, or version numbers.
- General educational content only.
- Facts you MAY use about the author:
  * Rashi Sharma is a web developer and digital marketing learner from Pundri, Haryana.
  * She built her own portfolio with Vercel, Render and Supabase.
  * She set up Google Search Console, Google Analytics and Bing Webmaster Tools for it.
"""


def build_user_prompt(topic: dict, research: dict, extra: str = "") -> str:
    parts = [
        f"Topic: {topic['topic']}",
        f"Target keyword: {topic['keyword']}",
    ]
    if research.get("questions"):
        parts.append("People also ask:\n- " + "\n- ".join(research["questions"]))
    if research.get("searches"):
        parts.append("Related searches:\n- " + "\n- ".join(research["searches"]))
    if research.get("organic"):
        parts.append("Top results (for context only, do not copy):")
        for o in research["organic"]:
            parts.append(f"  - {o['title']}: {o['snippet'][:160]}")
    if extra:
        parts.append(extra)
    return "\n\n".join(parts)


def groq_generate(prompt: str) -> Dict:
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": GROQ_MODEL,
        "temperature": 0.7,
        "max_tokens": MAX_TOKENS,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT.replace("SITE_URL", SITE_URL)},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
    }
    for attempt in range(2):
        r = retry_post(url, headers=headers, json=payload)
        if r.status_code != 200:
            continue
        try:
            content = r.json()["choices"][0]["message"]["content"]
            data = json.loads(content)
            return data
        except Exception:
            continue
    raise SystemExit("Groq: failed to get valid JSON after retries")


def image_queries_of(data: Dict) -> List[str]:
    """New image_queries list, falling back to legacy single image_query."""
    qs = data.get("image_queries")
    if isinstance(qs, list) and qs:
        out = [str(q).strip() for q in qs if str(q).strip()]
        if out:
            return out[:3]
    q = str(data.get("image_query") or "").strip()
    return [q] if q else []


def image_keywords_of(data: Dict) -> List[str]:
    """Content words used to score whether a stock photo matches the article."""
    kws: List[str] = []

    def add(word: str) -> None:
        w = str(word).strip().lower()
        if w and w not in kws:
            kws.append(w)

    for k in data.get("image_keywords") or []:
        add(k)
    for lab in data.get("labels") or []:
        add(lab)
    for w in re.findall(r"[a-z]{4,}", str(data.get("title") or "").lower()):
        add(w)
    return kws[:15]


def validate_post(data: Dict, posted_titles: List[str]) -> None:
    required = ["title", "meta_description", "labels", "image_alt", "html_body"]
    for k in required:
        if not data.get(k):
            raise SystemExit(f"Missing field in Groq output: {k}")
    if not image_queries_of(data):
        raise SystemExit("Missing field in Groq output: image_queries")
    if data["title"] in posted_titles:
        raise SystemExit("Duplicate title (already posted)")
    if len(data["meta_description"]) > 155:
        raise SystemExit("meta_description too long (>155 chars)")


# ────────────────────────── Pixabay image ──────────────────────────

def _hit_score(tags: str, keywords: List[str], query: str) -> int:
    """How well a Pixabay hit's tags match the article keywords + query."""
    terms = [t.strip().lower() for t in str(tags or "").split(",") if t.strip()]
    if not terms:
        return 0
    score = 0
    for kw in keywords:
        kw = kw.lower()
        if len(kw) < 4:
            continue
        if any(kw in t or t in kw for t in terms):
            score += 2
    for w in query.lower().split():
        if len(w) < 4:
            continue
        if any(w in t or t in w for t in terms):
            score += 1
    return score


def pixabay_download(image_queries: List[str], keywords: List[str], slug: str) -> Optional[Dict]:
    """Try each query, score every hit against article keywords, download the best match."""
    if not image_queries:
        return None
    url = "https://pixabay.com/api/"
    best = None  # (score, favorites, hit)
    for q in image_queries:
        params = {
            "key": PIXABAY_API_KEY,
            "q": q,
            "image_type": "photo",
            "orientation": "horizontal",
            "safesearch": "true",
            "per_page": 15,
        }
        try:
            r = retry_get(url, params=params)
            if r.status_code != 200:
                continue
            for hit in r.json().get("hits", []):
                if not (hit.get("largeImageURL") or hit.get("webformatURL")):
                    continue
                sc = _hit_score(hit.get("tags", ""), keywords, q)
                fav = int(hit.get("favorites") or 0)
                if best is None or (sc, fav) > (best[0], best[1]):
                    best = (sc, fav, hit)
            if best and best[0] >= 4:
                break  # strong keyword match — stop searching
        except Exception:
            continue
    if not best:
        return None
    hit = best[2]
    try:
        img_url = hit.get("largeImageURL") or hit.get("webformatURL")
        img_r = retry_get(img_url)
        if img_r.status_code != 200:
            return None
        img_path = Path(__file__).parents[1] / "frontend" / "images" / "blog" / f"{slug}.jpg"
        img_path.parent.mkdir(parents=True, exist_ok=True)
        with open(img_path, "wb") as f:
            f.write(img_r.content)
        with Image.open(img_path) as im:
            if im.width > 1200:
                ratio = 1200 / im.width
                new_size = (1200, int(im.height * ratio))
                im = im.resize(new_size, Image.LANCZOS)
            im.save(img_path, "JPEG", quality=80, optimize=True)
            w, h = im.size
        return {
            "url": f"{SITE_URL}/images/blog/{slug}.jpg",
            "width": w,
            "height": h,
            "credit": hit.get("user", "Pixabay"),
        }
    except Exception:
        return None


# ────────────────────────── SEO files (sitemap + llms.txt) ──────────────────────────

def update_seo_files(slug: str, title: str, excerpt: str) -> None:
    """Append the new post to frontend/_sitemap.xml and frontend/llms.txt (GEO).

    _sitemap.xml is the FALLBACK copy: /sitemap.xml itself is generated live by
    frontend/api/sitemap.mjs from /api/site, so it must never be recreated at
    frontend/sitemap.xml or the Vercel rewrite stops matching.
    """
    url = f"{SITE_URL}/blog-post?slug={slug}"
    try:
        sm_path = Path(__file__).parents[1] / "frontend" / "_sitemap.xml"
        sm = sm_path.read_text(encoding="utf-8")
        if url not in sm and slug not in sm:
            block = (
                "  <url>\n"
                f"    <loc>{url}</loc>\n"
                f"    <lastmod>{time.strftime('%Y-%m-%d')}</lastmod>\n"
                "    <changefreq>monthly</changefreq>\n"
                "    <priority>0.6</priority>\n"
                "  </url>\n"
            )
            sm = sm.replace("</urlset>", block + "</urlset>")
            sm_path.write_text(sm, encoding="utf-8", newline="\n")
            print("_sitemap.xml updated")
    except Exception as e:
        print(f"WARN: sitemap update failed: {e}")
    try:
        ll_path = Path(__file__).parents[1] / "frontend" / "llms.txt"
        ll = ll_path.read_text(encoding="utf-8")
        if url not in ll and slug not in ll:
            line = f"- [{title}]({url}): {excerpt.rstrip('.')}\n"
            if "\n\n## Optional" in ll:
                ll = ll.replace("\n\n## Optional", "\n" + line + "\n## Optional", 1)
            elif "## Blog posts" in ll:
                ll = ll.replace("## Blog posts\n", "## Blog posts\n\n" + line, 1)
            else:
                ll = ll.rstrip() + "\n\n## Blog posts\n\n" + line
            ll_path.write_text(ll, encoding="utf-8", newline="\n")
            print("llms.txt updated")
    except Exception as e:
        print(f"WARN: llms.txt update failed: {e}")


# ────────────────────────── Blogger API ──────────────────────────

def refresh_access_token() -> str:
    url = "https://oauth2.googleapis.com/token"
    data = {
        "client_id": GOOGLE_CLIENT_ID,
        "client_secret": GOOGLE_CLIENT_SECRET,
        "refresh_token": GOOGLE_REFRESH_TOKEN,
        "grant_type": "refresh_token",
    }
    r = retry_post(url, data=data)
    if r.status_code == 400:
        err = r.json().get("error", "")
        if err == "invalid_grant":
            raise SystemExit("Refresh token expired or revoked. Regenerate it.")
    if r.status_code != 200:
        raise SystemExit(f"Token refresh failed: {r.status_code}")
    return r.json()["access_token"]


def blogger_create_post(access_token: str, title: str, content: str, labels: List[str], publish: bool) -> Dict:
    url = f"https://www.googleapis.com/blogger/v3/blogs/{BLOGGER_BLOG_ID}/posts"
    params = {"isDraft": "false" if publish else "true"}
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
    body = {"kind": "blogger#post", "title": title, "content": content, "labels": labels}
    r = retry_post(url, params=params, headers=headers, json=body)
    if r.status_code == 401:
        raise SystemExit("401 Unauthorized: check OAuth scopes and token")
    if r.status_code == 403:
        raise SystemExit("403 Forbidden: check Blogger API enabled and permissions")
    if r.status_code == 404:
        raise SystemExit("404 Not Found: check BLOGGER_BLOG_ID")
    if r.status_code >= 400:
        raise SystemExit(f"Blogger API error: {r.status_code}")
    return r.json()


# ────────────────────────── Site publish (portfolio backend) ──────────────────────────
# Google refresh token har mahine expire hota hai — isliye default ab
# seedha portfolio ke apne backend par publish karta hai (admin API).

def guess_category(labels: List[str], keyword: str) -> str:
    """Return admin category label (matches BLOG_CATEGORIES in server.js)."""
    blob = (" ".join(list(labels) + [keyword])).lower()
    if any(k in blob for k in ("ai", "chatgpt", "groq", "llm", "gemini", "claude", "chatbot")):
        return "AI"
    if any(k in blob for k in ("seo", "search console", "ranking", "sitemap", "keyword")):
        return "SEO"
    if any(k in blob for k in ("marketing", "social media", "branding", "freelanc", "client")):
        return "Digital Marketing"
    return "Web Development"


def site_login() -> requests.Session:
    if not ADMIN_USER or not ADMIN_PASS:
        raise SystemExit(
            "ADMIN_USER / ADMIN_PASS set nahi hain. "
            "Same username-password daalein jo aap admin panel me use karte hain "
            "(env me ya GitHub Actions secrets me)."
        )
    s = requests.Session()
    s.headers.update({"User-Agent": BROWSER_UA})
    last_err = None
    r = None
    for _ in range(MAX_RETRIES + 1):
        try:
            r = s.post(
                f"{SITE_BACKEND_URL}/api/admin/login",
                json={"username": ADMIN_USER, "password": ADMIN_PASS},
                timeout=TIMEOUT,
            )
            break
        except requests.RequestException as e:
            last_err = e
            time.sleep(1)
    if r is None:
        raise SystemExit(f"Admin login request failed: {last_err}")
    if r.status_code == 401:
        raise SystemExit("Admin login failed (401): ADMIN_USER/ADMIN_PASS galat hain.")
    if r.status_code == 429:
        raise SystemExit("Admin login rate-limited (429): thodi der baad retry karein.")
    if not r.ok:
        raise SystemExit(f"Admin login failed: HTTP {r.status_code} {r.text[:200]}")
    return s


def site_create_post(session: requests.Session, payload: Dict) -> Dict:
    r = session.post(
        f"{SITE_BACKEND_URL}/api/admin/blog",
        json=payload,
        timeout=TIMEOUT,
    )
    if r.status_code == 401:
        raise SystemExit("Site publish rejected (401): session nahi bana, login dobara check karein.")
    if not r.ok:
        raise SystemExit(f"Site publish failed: HTTP {r.status_code} {r.text[:300]}")
    body = r.json()
    if not body.get("ok"):
        raise SystemExit(f"Site publish failed: {body.get('error', 'unknown error')}")
    return body


def fetch_existing_site_posts() -> List[Dict]:
    try:
        r = retry_get(f"{SITE_BACKEND_URL}/api/site")
        if r.status_code != 200:
            return []
        data = r.json()
        posts = (data.get("data") or {}).get("blog") or []
        return [p for p in posts if isinstance(p, dict) and p.get("status") == "published"]
    except Exception as e:
        print(f"WARN: could not fetch existing site posts: {e}")
        return []


def find_existing_post_for_topic(site_posts: List[Dict], topic: Dict) -> Optional[Dict]:
    keyword = str(topic.get("keyword") or "").strip().lower()
    topic_id = int(topic.get("id") or 0)
    for post in site_posts:
        if keyword and str(post.get("focusKeyword") or "").strip().lower() == keyword:
            return post
        if topic_id and int(post.get("topicId") or 0) == topic_id:
            return post
    return None


def mark_topic_published(topic: Dict, topics: List[Dict], posted: List[Dict], site_post: Dict) -> None:
    topic["used"] = True
    save_topics(topics)
    post_id = site_post.get("id")
    if any(str(p.get("site_post_id")) == str(post_id) for p in posted):
        return
    image_url = str(site_post.get("image") or "")
    image_file = image_url.rsplit("/", 1)[-1] if "/images/blog/" in image_url else None
    posted.append({
        "topic_id": topic["id"],
        "title": site_post.get("title") or topic.get("topic", ""),
        "date": site_post.get("date") or time.strftime("%Y-%m-%d"),
        "site_post_id": post_id,
        "slug": site_post.get("slug") or "",
        "image_file": image_file,
    })
    save_posted(posted)


# ────────────────────────── build final HTML ──────────────────────────

def build_final_html(data: Dict, image_info: Optional[Dict]) -> str:
    parts = []
    if image_info:
        parts.append(
            f'<figure><img src="{image_info["url"]}" alt="{data["image_alt"]}" '
            f'width="{image_info["width"]}" height="{image_info["height"]}" loading="lazy" />'
            f'<figcaption>Image: {image_info["credit"]} on Pixabay</figcaption></figure>'
        )
    parts.append(data["html_body"])
    parts.append(
        f'<div style="margin-top:2rem;padding:1rem;border-top:1px solid #ddd;font-size:0.9rem;">'
        f'<strong>Rashi Sharma</strong> — Web developer & digital marketing learner from Pundri, Haryana. '
        f'<a href="{SITE_URL}">Visit portfolio</a>.'
        f'</div>'
    )
    if AI_DISCLOSURE:
        parts.append(
            '<p style="font-size:0.85rem;color:#666;margin-top:0.5rem;">'
            'This post was drafted with AI assistance and reviewed by Rashi Sharma.</p>'
        )
    return "\n\n".join(parts)


# ────────────────────────── main flow ──────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Research & write, print result, no changes")
    parser.add_argument("--topic", type=int, help="Specific topic ID to use")
    parser.add_argument("--no-serp", action="store_true", help="Skip SerpAPI research")
    parser.add_argument("--publish", action="store_true", help="(blogger mode) publish immediately instead of draft")
    parser.add_argument("--blogger", action="store_true", help="Legacy: post to Blogger (needs Google refresh token)")
    args = parser.parse_args()

    topics = load_topics()
    posted = load_posted()
    posted_titles = [p["title"] for p in posted]

    topic = pick_topic(topics, args.topic)
    if not topic:
        print("No unused topics left.")
        return 0

    print(f"Picked topic: {topic['id']} — {topic['topic']}")

    if not args.blogger and not args.dry_run:
        existing = find_existing_post_for_topic(fetch_existing_site_posts(), topic)
        if existing:
            print(f"Topic already published on site as post id={existing.get('id')} — skipping generation.")
            mark_topic_published(topic, topics, posted, existing)
            if existing.get("slug"):
                update_seo_files(
                    existing.get("slug", ""),
                    existing.get("title") or topic.get("topic", ""),
                    existing.get("excerpt") or "",
                )
            return 0

    # 1. Research — ONE call only
    research = {} if args.no_serp else serpapi_research(topic["keyword"])
    if research:
        print(f"SerpAPI: {len(research.get('questions',[]))} questions, {len(research.get('organic',[]))} organic")

    # 2. Generate + validate with retries (max 3)
    prompt = build_user_prompt(topic, research)
    data = None
    last_error = ""

    for attempt in range(1, MAX_GROQ_ATTEMPTS + 1):
        try:
            data = groq_generate(prompt)
            data["labels"] = normalize_labels(data.get("labels", []), topic.get("keyword", ""))
            validate_post(data, posted_titles)
            wc = word_count(data["html_body"])
            if not (MIN_WORDS <= wc <= MAX_WORDS):
                if attempt < MAX_GROQ_ATTEMPTS:
                    prompt = build_user_prompt(
                        topic,
                        research,
                        extra=f"Previous post was {wc} words. Please write {TARGET_WORDS} words, and complete all sections.",
                    )
                    continue
                raise SystemExit(f"Word count {wc} outside {MIN_WORDS}-{MAX_WORDS} range after {MAX_GROQ_ATTEMPTS} attempts")
            break
        except SystemExit as e:
            last_error = str(e)
            msg = str(e)
            if "Duplicate title" in msg:
                raise
            if attempt < MAX_GROQ_ATTEMPTS and ("Word count" in msg or "Missing field" in msg):
                continue
            raise

    if data is None:
        raise SystemExit(f"Groq failed after {MAX_GROQ_ATTEMPTS} attempts: {last_error}")

    print(f"Title: {data['title']}")
    print(f"Words: {word_count(data['html_body'])}")
    print(f"Labels: {len(data['labels'])}")

    # 3. Image — only after validation passes
    slug = slugify(data["title"])
    image_info = None if args.dry_run else pixabay_download(
        image_queries_of(data), image_keywords_of(data), slug
    )
    if image_info:
        print(f"Image saved: {image_info['url']} ({image_info['width']}x{image_info['height']})")
    else:
        print("No image (or dry run)")

    # 4. Final HTML
    final_html = build_final_html(data, image_info)

    if args.dry_run:
        print("\n=== FINAL JSON ===")
        print(json.dumps({**data, "html_body": final_html}, indent=2, ensure_ascii=True))
        return 0

    # 5. Publish — site by default (Blogger = legacy flag only)
    published_title = data["title"]
    published_slug = slug
    published_excerpt = data.get("meta_description", "")
    published_image_file = f"{slug}.jpg" if image_info else None
    if args.blogger:
        access_token = refresh_access_token()
        result = blogger_create_post(access_token, data["title"], final_html, data["labels"], args.publish)
        post_ref = {"blogger_post_id": result.get("id")}
        print(f"Blogger post created: {result.get('id')} (draft={not args.publish})")
    else:
        category = guess_category(data["labels"], topic.get("keyword", ""))
        payload = {
            "title": data["title"],
            "slug": slug,
            "metaTitle": data["title"],
            "metaDescription": data["meta_description"],
            "excerpt": data["meta_description"],
            "category": category,
            "tags": data["labels"],
            "focusKeyword": topic.get("keyword", ""),
            "topicId": topic.get("id") or 0,
            "language": "English",
            "image": image_info["url"] if image_info else "",
            "imageAlt": data.get("image_alt", ""),
            "contentHtml": final_html,
            "status": "published",
            "authorName": "Rashi Sharma",
        }
        session = site_login()
        body = site_create_post(session, payload)
        post = body.get("data") or {}
        post_ref = {"site_post_id": post.get("id")}
        if body.get("duplicate"):
            print(f"Duplicate topic already published: reused site post id={post.get('id')}")
            if image_info:
                existing_image = str(post.get("image") or "").rsplit("/", 1)[-1]
                generated_name = f"{slug}.jpg"
                if existing_image and existing_image != generated_name:
                    published_image_file = existing_image
                if existing_image != generated_name:
                    orphan = Path(__file__).parents[1] / "frontend" / "images" / "blog" / generated_name
                    try:
                        orphan.unlink()
                    except OSError:
                        pass
        else:
            print(f"Site post published: id={post.get('id')} status={post.get('status')} category={category}")
        published_title = post.get("title") or data["title"]
        published_slug = post.get("slug") or slug
        published_excerpt = post.get("excerpt") or data["meta_description"]

    # 6. State update — only after successful publish
    topic["used"] = True
    save_topics(topics)
    posted.append({
        "topic_id": topic["id"],
        "title": published_title,
        "date": time.strftime("%Y-%m-%d"),
        **post_ref,
        "slug": published_slug,
        "image_file": published_image_file,
    })
    save_posted(posted)
    print("State updated.")

    # 7. SEO files — new post into sitemap.xml + llms.txt (site mode only)
    if post_ref.get("site_post_id"):
        update_seo_files(published_slug, published_title, published_excerpt)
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