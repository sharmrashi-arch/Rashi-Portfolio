# Blog Automation Agent

Creates a blog post **on the portfolio site itself** (via the Render backend admin API) and publishes it. No Google/Blogger token needed — refresh tokens kept expiring, so the agent now posts directly to your own blog.

## Setup

1. **Copy env template**
   ```bash
   cd blog-agent
   cp .env.example .env
   ```

2. **Fill `.env`** with your keys (never commit this file):
   - `GROQ_API_KEY` — Groq API key
   - `GROQ_MODEL` — e.g. `llama-3.1-70b-versatile`
   - `SERPAPI_KEY` — SerpAPI key (optional)
   - `PIXABAY_API_KEY` — Pixabay key (optional, for post image)
   - `ADMIN_USER` / `ADMIN_PASS` — same login you use for the `/admin` panel
   - `SITE_BACKEND_URL` — Render backend URL (default works)
   - `SITE_URL` — your portfolio URL (default works)
   - `AI_DISCLOSURE` — `true` or `false`

3. **Install deps**
   ```bash
   pip install -r requirements.txt
   ```

## Run locally

```bash
# Dry run (prints JSON + HTML, no changes)
python post_to_blogger.py --dry-run

# Publish to the site (default)
python post_to_blogger.py

# Pick a specific topic by ID
python post_to_blogger.py --topic 5

# Skip SerpAPI research
python post_to_blogger.py --no-serp

# Legacy: post to Blogger instead (needs Google refresh token)
python post_to_blogger.py --blogger
```

## GitHub Actions

Workflow runs **Saturday & Sunday 10:00 IST**. Publishes one post to the site, commits changed files.

### Add these secrets in GitHub repo → Settings → Secrets → Actions:

| Secret name | Value |
|---|---|
| GROQ_API_KEY | your key |
| GROQ_MODEL | your model |
| SERPAPI_KEY | your key (optional) |
| PIXABAY_API_KEY | your key (optional) |
| ADMIN_USER | admin panel username |
| ADMIN_PASS | admin panel password |

Google/Blogger secrets are no longer used.

### Manual trigger

Actions → Blog Automation → Run workflow → choose `dry_run` true/false.

## Files created/updated by the agent

- `blog-agent/topics.json` — marks topic `used: true`
- `blog-agent/state/posted.json` — appends record
- `frontend/images/blog/<slug>.jpg` — downloaded image
- The post itself is created on the backend via `POST /api/admin/blog` (status: published)

## Testing (no keys needed)

```bash
python -m py_compile config.py post_to_blogger.py
python -m pytest tests/ -v   # if tests folder added
```

## Notes

- Images saved to `frontend/images/blog/` so Vercel serves them.
- Posts go live immediately (status `published`) and show up in the admin panel.
- Refresh token expires if unused ~6 months. Regenerate if you get `invalid_grant` (only affects legacy `--blogger` mode).