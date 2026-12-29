const SITE_ORIGIN = "https://rashisharma-portfolio.vercel.app";
const BACKEND_ORIGIN = "https://rashi-portfolio-96cw.onrender.com";
const FALLBACK_IMAGE = SITE_ORIGIN + "/images/og-hero-rashi-sharma.jpg";

function escapeHtml(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toIsoDate(value) {
  if (!value) return "";
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}/.test(value.trim())) {
    return value.trim().slice(0, 10);
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toISOString().slice(0, 10);
}

function resolveImage(raw) {
  const value = String(raw || "").trim();
  if (!value || /\.svg(\?|#|$)/i.test(value)) return FALLBACK_IMAGE;
  if (/^https?:\/\//i.test(value)) return value;
  return SITE_ORIGIN + "/" + value.replace(/^\/+/, "");
}

function setMetaContent(html, selector, content) {
  const tagPattern = new RegExp("<meta\\b[^>]*" + selector + "[^>]*>", "i");
  return html.replace(tagPattern, function (tag) {
    const escaped = escapeHtml(content);
    if (/\bcontent="/i.test(tag)) {
      return tag.replace(/\bcontent="[^"]*"/i, 'content="' + escaped + '"');
    }
    return tag.replace(/\s*\/?>$/, ' content="' + escaped + '" />');
  });
}

function countWords(html) {
  const text = String(html || "")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&[a-z#0-9]+;/gi, " ");
  const trimmed = text.trim();
  return trimmed ? trimmed.split(/\s+/).length : 0;
}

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

export default async function handler(req, res) {
  const requestUrl = new URL(req.url || "/", SITE_ORIGIN);
  const slug = (requestUrl.searchParams.get("slug") || "").trim();
  const legacyId = slug ? "" : (requestUrl.searchParams.get("id") || "").trim();
  const lookup = slug || legacyId;

  const shellPromise = fetchWithTimeout(
    SITE_ORIGIN + "/_blog-post",
    { headers: { "user-agent": "rashi-portfolio-og/1.0" } },
    8000
  ).then(function (response) {
    return response.ok ? response.text() : "";
  }).catch(function () {
    return "";
  });

  const sitePromise = lookup
    ? fetchWithTimeout(BACKEND_ORIGIN + "/api/site", {}, 9000).then(function (response) {
        return response.ok ? response.json() : null;
      }).catch(function () {
        return null;
      })
    : Promise.resolve(null);

  const results = await Promise.all([shellPromise, sitePromise]);
  let html = results[0];
  const sitePayload = results[1];

  if (!html) {
    res.statusCode = 502;
    res.setHeader("Content-Type", "text/plain; charset=utf-8");
    res.end("Preview temporarily unavailable");
    return;
  }

  const data = sitePayload && sitePayload.data ? sitePayload.data : null;
  const posts = data && Array.isArray(data.blog) ? data.blog : [];
  const post = lookup
    ? posts.find(function (item) {
        if (!item || item.status !== "published") return false;
        return slug ? String(item.slug) === slug : String(item.id) === legacyId;
      })
    : null;

  if (post) {
    const rawTitle = String(post.title || "").trim();
    const title = rawTitle ? rawTitle + " \u2014 Rashi Sharma Blog" : "Rashi Sharma | Blog Post";
    const description = String(
      post.excerpt || post.metaDescription || (rawTitle ? "Read " + rawTitle + " on Rashi Sharma's blog." : "")
    ).trim();
    const postUrl = SITE_ORIGIN + "/blog-post?slug=" + encodeURIComponent(post.slug);
    const image = resolveImage(post.image);
    const publishedDate = toIsoDate(post.date || post.updatedDate);
    const modifiedDate = toIsoDate(post.updatedDate || post.date) || publishedDate;
    const publishedIso = publishedDate ? publishedDate + "T09:00:00+05:30" : "";
    const modifiedIso = modifiedDate ? modifiedDate + "T09:00:00+05:30" : publishedIso;
    const tags = Array.isArray(post.tags) ? post.tags.filter(Boolean).map(String) : [];
    const contentHtml = String(post.contentHtml || "");

    const jsonLd = {
      "@context": "https://schema.org",
      "@graph": [
        {
          "@type": "BlogPosting",
          "mainEntityOfPage": { "@type": "WebPage", "@id": postUrl },
          "headline": rawTitle,
          "description": description,
          "image": image,
          "author": { "@id": SITE_ORIGIN + "/#person" },
          "publisher": { "@id": SITE_ORIGIN + "/#person" },
          "datePublished": publishedIso,
          "dateModified": modifiedIso,
          "inLanguage": "en-IN",
          "url": postUrl,
          "articleSection": post.category ? String(post.category) : "",
          "keywords": tags.join(", "),
          "wordCount": countWords(contentHtml)
        },
        {
          "@type": "WebPage",
          "@id": postUrl,
          "url": postUrl,
          "name": title,
          "isPartOf": { "@id": SITE_ORIGIN + "/#website" },
          "speakable": {
            "@type": "SpeakableSpecification",
            "cssSelector": ["#postTitle", "#postExcerpt"]
          }
        }
      ]
    };

    html = html.replace(/<title>[\s\S]*?<\/title>/i, "<title>" + escapeHtml(title) + "</title>");
    html = setMetaContent(html, 'name="description"', description);
    html = html.replace(
      /<link\s+rel="canonical"[^>]*>/i,
      '<link rel="canonical" href="' + escapeHtml(postUrl) + '" />'
    );
    html = setMetaContent(html, 'id="og-title"', title);
    html = setMetaContent(html, 'id="og-description"', description);
    html = setMetaContent(html, 'id="og-url"', postUrl);
    html = setMetaContent(html, 'id="og-image"', image);
    html = setMetaContent(html, 'id="twitter-title"', title);
    html = setMetaContent(html, 'id="twitter-description"', description);
    html = setMetaContent(html, 'id="twitter-image"', image);
    html = html.replace(
      /(<script\s+type="application\/ld\+json"\s+id="json-ld">)[\s\S]*?(<\/script>)/i,
      function (_match, open, close) {
        return open + JSON.stringify(jsonLd).replace(/</g, "\\u003c") + close;
      }
    );
    html = html.replace(
      "</head>",
      '<meta property="article:published_time" content="' + escapeHtml(publishedIso) + '" />\n' +
        '  <meta property="article:modified_time" content="' + escapeHtml(modifiedIso) + '" />\n</head>'
    );
  } else {
    html = setMetaContent(html, 'name="robots"', "noindex, follow");
    html = html.replace(
      /<link\s+rel="canonical"[^>]*>/i,
      '<link rel="canonical" href="' + escapeHtml(SITE_ORIGIN + "/blog") + '" />'
    );
  }

  res.statusCode = 200;
  res.setHeader("Content-Type", "text/html; charset=utf-8");
  res.setHeader("Cache-Control", "public, max-age=0, s-maxage=300, stale-while-revalidate=3600");
  res.setHeader("X-Blog-Preview", post ? "post" : "fallback");
  if (req.method === "HEAD") {
    res.end();
    return;
  }
  res.end(html);
}
