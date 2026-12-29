const SITE_ORIGIN = "https://rashisharma-portfolio.vercel.app";
const BACKEND_ORIGIN = "https://rashi-portfolio-96cw.onrender.com";

async function fetchWithTimeout(url, options, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(function () {
    controller.abort();
  }, timeoutMs);
  try {
    return await fetch(url, Object.assign({}, options || {}, { signal: controller.signal }));
  } finally {
    clearTimeout(timer);
  }
}

function redirectTo(res, location) {
  res.statusCode = 301;
  res.setHeader("Location", location);
  res.setHeader("Content-Type", "text/plain; charset=utf-8");
  res.setHeader("Cache-Control", "public, max-age=3600");
  res.setHeader("X-Robots-Tag", "noindex, follow");
  res.end("Redirecting to " + location);
}

export default async function handler(req, res) {
  try {
    const requestUrl = new URL(req.url || "/", SITE_ORIGIN);
    const slug = (requestUrl.searchParams.get("slug") || "").trim();
    const legacyId = (requestUrl.searchParams.get("id") || "").trim();

    if (slug) {
      redirectTo(res, "/blog-post?slug=" + encodeURIComponent(slug));
      return;
    }

    if (!legacyId) {
      redirectTo(res, "/blog");
      return;
    }

    let post = null;
    let lookupOk = false;

    try {
      const response = await fetchWithTimeout(BACKEND_ORIGIN + "/api/site", {}, 6000);
      if (response.ok) {
        lookupOk = true;
        const payload = await response.json();
        const posts = payload && payload.data && Array.isArray(payload.data.blog)
          ? payload.data.blog
          : [];
        post = posts.find(function (item) {
          return item && item.status === "published" && String(item.id) === legacyId;
        }) || null;
      }
    } catch (_error) {
      lookupOk = false;
    }

    if (post && post.slug) {
      redirectTo(res, "/blog-post?slug=" + encodeURIComponent(post.slug));
      return;
    }

    if (lookupOk) {
      redirectTo(res, "/blog");
      return;
    }

    redirectTo(res, "/blog-post?id=" + encodeURIComponent(legacyId));
  } catch (_error) {
    redirectTo(res, "/blog");
  }
}
