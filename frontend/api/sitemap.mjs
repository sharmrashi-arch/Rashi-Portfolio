const SITE_ORIGIN = "https://rashisharma-portfolio.vercel.app";
const BACKEND_ORIGIN = "https://rashi-portfolio-96cw.onrender.com";

const HERO_IMAGE = SITE_ORIGIN + "/images/rashi-hero-scene.jpg";
const OG_IMAGE = SITE_ORIGIN + "/images/og-hero-rashi-sharma.jpg";
const OG_TITLE = "Rashi Sharma, web developer and digital marketing specialist";
const OG_CAPTION =
  "Rashi Sharma, web developer and digital marketing specialist, working on her laptop in Pundri, Kaithal, Haryana";

function escapeXml(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function toIsoDate(value) {
  if (!value) return "";
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}/.test(value.trim())) {
    return value.trim().slice(0, 10);
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toISOString().slice(0, 10);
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

function buildXml(posts) {
  const today = new Date().toISOString().slice(0, 10);
  const urls = [
    {
      loc: SITE_ORIGIN + "/",
      lastmod: today,
      changefreq: "weekly",
      priority: "1.0",
      images: [
        {
          loc: HERO_IMAGE,
          title: "Rashi Sharma - web developer and digital marketer",
          caption:
            "Rashi Sharma, web developer and digital marketing specialist from Pundri, Haryana, working on her laptop"
        },
        { loc: OG_IMAGE, title: OG_TITLE, caption: OG_CAPTION }
      ]
    },
    {
      loc: SITE_ORIGIN + "/rashi-sharma",
      lastmod: today,
      changefreq: "monthly",
      priority: "0.9",
      images: [{ loc: OG_IMAGE, title: OG_TITLE, caption: OG_CAPTION }]
    },
    { loc: SITE_ORIGIN + "/blog", lastmod: today, changefreq: "monthly", priority: "0.8" }
  ];

  posts.forEach(function (post) {
    const lastmod = toIsoDate(post.updatedDate || post.date) || today;
    urls.push({
      loc: SITE_ORIGIN + "/blog-post?slug=" + encodeURIComponent(String(post.slug)),
      lastmod: lastmod,
      changefreq: "monthly",
      priority: "0.6"
    });
  });

  const body = urls
    .map(function (url) {
      const images = (url.images || [])
        .map(function (image) {
          return (
            "    <image:image>\n" +
            "      <image:loc>" + escapeXml(image.loc) + "</image:loc>\n" +
            "      <image:title>" + escapeXml(image.title) + "</image:title>\n" +
            "      <image:caption>" + escapeXml(image.caption) + "</image:caption>\n" +
            "    </image:image>\n"
          );
        })
        .join("");
      return (
        "  <url>\n" +
        "    <loc>" + escapeXml(url.loc) + "</loc>\n" +
        "    <lastmod>" + escapeXml(url.lastmod) + "</lastmod>\n" +
        "    <changefreq>" + escapeXml(url.changefreq) + "</changefreq>\n" +
        "    <priority>" + escapeXml(url.priority) + "</priority>\n" +
        images +
        "  </url>\n"
      );
    })
    .join("");

  return (
    '<?xml version="1.0" encoding="UTF-8"?>\n' +
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" ' +
    'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n' +
    body +
    "</urlset>\n"
  );
}

async function fetchLivePosts() {
  const response = await fetchWithTimeout(BACKEND_ORIGIN + "/api/site", {}, 9000);
  if (!response.ok) return null;
  const payload = await response.json();
  const data = payload && payload.data ? payload.data : null;
  if (!data || !Array.isArray(data.blog)) return null;
  return data.blog.filter(function (post) {
    return (
      post &&
      post.status === "published" &&
      post.slug &&
      post.hideFromGoogle !== true
    );
  });
}

async function fetchFallbackXml() {
  const response = await fetchWithTimeout(SITE_ORIGIN + "/_sitemap.xml", {}, 6000);
  if (!response.ok) return "";
  const text = await response.text();
  return text && text.indexOf("<urlset") !== -1 ? text : "";
}

export default async function handler(req, res) {
  let xml = "";

  /* 1. Live store — naye posts apne aap aa jate hain */
  try {
    const posts = await fetchLivePosts();
    if (posts) xml = buildXml(posts);
  } catch (err) {
    /* neeche fallback */
  }

  /* 2. Static fallback file (/_sitemap.xml) */
  if (!xml) {
    try {
      xml = await fetchFallbackXml();
    } catch (err) {
      /* neeche minimal */
    }
  }

  /* 3. Minimal — kabhi 500/empty na ho */
  if (!xml) xml = buildXml([]);

  res.statusCode = 200;
  res.setHeader("Content-Type", "application/xml; charset=utf-8");
  res.setHeader("Cache-Control", "public, max-age=3600, stale-while-revalidate=86400");
  res.setHeader("X-Robots-Tag", "noindex");
  if (req.method === "HEAD") {
    res.end();
    return;
  }
  res.end(xml);
}
