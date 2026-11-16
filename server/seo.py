"""SEO: keyword landing pages (each with the live tool), guides, sitemap.xml, robots.txt, and canonical-URL injection."""
from __future__ import annotations

import html
import json
import os
import re
import time
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from seo_content.pages import GUIDES, PAGES

BRAND = "Musego"
PAGE_BY_SLUG = {p["slug"]: p for p in PAGES}
STATIC_PAGES = {"studio": "studio.html", "login": "login.html", "signup": "signup.html", "account": "account.html",
                "checkout": "checkout.html", "admin": "admin.html", "support": "support.html", "privacy": "privacy.html", "terms": "terms.html"}
NOINDEX = {"login", "signup", "account", "checkout", "admin"}
e = html.escape


def _bust(text: str, web: Path) -> str:
    """Add ?v=<file modified time> to css/js links so browsers always load the latest files after an update."""
    def v(m):
        f = web / m.group(1).lstrip("/")
        try:
            return f'{m.group(1)}?v={int(f.stat().st_mtime)}"'
        except OSError:
            return m.group(0)
    return re.sub(r'(/(?:css|js)/[\w\-.]+\.(?:css|js))"', v, text)


def site(request: Request) -> str:
    return (os.environ.get("MUSEGO_SITE_URL") or str(request.base_url)).rstrip("/")


def _footer() -> str:
    tools = "".join(f'<a href="/{p["slug"]}">{e(p["name"])}</a>' for p in PAGES)
    guides = "".join(f'<a href="/guides/{g["slug"]}">{e(g["title"].split(":")[0].split("(")[0].strip())}</a>' for g in GUIDES[:5])
    return f'''<footer class="footer big" role="contentinfo">
  <div class="foot-cols">
    <div><a class="brand" href="/"><img src="/assets/logo-mark.svg" alt="Musego logo" width="28" height="28"><span>MUSE<b>GO</b></span></a>
      <p class="foot-note">Free AI stem splitter, vocal remover, noise remover, mastering tool and audio converter.</p></div>
    <nav aria-label="Free tools"><h4>Free tools</h4>{tools}</nav>
    <nav aria-label="Guides"><h4>Guides</h4>{guides}<a href="/guides">All guides</a></nav>
    <nav aria-label="Company"><h4>Musego</h4><a href="/studio">Studio</a><a href="/#pricing">Pricing</a><a href="/support">Support</a><a href="/privacy">Privacy</a><a href="/terms">Terms</a><a href="/login">Log in</a><a href="/signup">Sign up</a></nav>
  </div>
  <p class="foot-copy">© <span id="yr">{time.strftime("%Y")}</span> Musego. Only process audio you have the rights to use.</p>
</footer>'''


def _head(title, desc, path, *, robots="index,follow,max-image-preview:large", ld=None, og_type="website"):
    ld_tags = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in (ld or []))
    canon = f"__SITE__{path}"
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{canon}">
<meta property="og:site_name" content="{BRAND}"><meta property="og:type" content="{og_type}">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{canon}"><meta property="og:image" content="__SITE__/assets/og-image.png">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{e(title)}">
<meta name="twitter:description" content="{e(desc)}"><meta name="twitter:image" content="__SITE__/assets/og-image.png">
<meta name="theme-color" content="#0B0A14">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/css/style.css">
{ld_tags}
</head>'''


def _crumbs(items):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": "__SITE__" + p} for i, (n, p) in enumerate(items)]}


def _faq_ld(faqs):
    return {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faqs]}


def _widget(web: Path) -> str:
    src = (web / "studio.html").read_text()
    m = re.search(r'<section class="studio" id="studio">.*?</section>', src, re.S)
    w = m.group(0)
    return re.sub(r'<div class="section-head">.*?</div>\s*', "", w, count=1, flags=re.S)


def _related(slugs):
    cards = "".join(f'<a class="card sm rel" href="/{s}"><h3>{e(PAGE_BY_SLUG[s]["name"])}</h3><p>{e(PAGE_BY_SLUG[s]["desc"][:110])}…</p></a>' for s in slugs)
    return f'<section class="related"><h2>More free tools</h2><div class="grid three">{cards}</div></section>'


def render_tool_page(p, widget) -> str:
    path = f"/{p['slug']}"
    ld = [{"@context": "https://schema.org", "@type": "WebApplication", "name": p["name"], "url": "__SITE__" + path,
           "applicationCategory": "MultimediaApplication", "operatingSystem": "Any (web browser)", "description": p["desc"],
           "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}, "publisher": {"@type": "Organization", "name": BRAND, "url": "__SITE__/"}},
          _faq_ld(p["faqs"]), _crumbs([("Home", "/"), (p["name"], path)])]
    steps = "".join(f"<li>{e(s)}</li>" for s in p["steps"])
    secs = "".join(f"<section class=\"prose\"><h2>{e(h)}</h2>{''.join(f'<p>{e(t)}</p>' for t in ps)}</section>" for h, ps in p["sections"])
    faqs = "".join(f"<details><summary>{e(q)}</summary><p>{e(a)}</p></details>" for q, a in p["faqs"])
    free_only = p["tool"] in ("convert", "imgc", "vidc")
    trust = ('<ul class="trust"><li>No sign-up needed</li><li>Always free</li><li>Files deleted after download</li></ul>' if free_only
             else '<ul class="trust"><li>No sign-up needed</li><li>Free plan: 10 min / month</li><li>MP3 &amp; WAV</li></ul>')
    body = f'''<body data-tool="{p["tool"]}" data-single="1" data-preset='{json.dumps(p["preset"])}'>
<header id="nav" class="nav"></header>
<main>
  <nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a> <span>›</span> <span>{e(p["name"])}</span></nav>
  <section class="page-hero"><h1>{e(p["h1"])}</h1><p class="lead">{e(p["lead"])}</p>
    {trust}</section>
  {widget}
  <section class="prose howto"><h2>How to use the {e(p["name"].replace("Free ", ""))}</h2><ol class="howlist">{steps}</ol></section>
  {secs}
  <section class="faq"><h2>Frequently asked questions</h2>{faqs}</section>
  {_related(p["related"])}
  <section class="cta"><h2>Try it now, it's free</h2><p>No card. No sign-up. Drop in a file and hear the result.</p><a class="btn btn-primary" href="#studio">Start</a></section>
</main>
{_footer()}
<script src="/js/common.js" defer></script><script src="/js/app.js" defer></script>
</body></html>'''
    return _head(p["title"], p["desc"], path, ld=ld) + body


def render_guide(g) -> str:
    path = f"/guides/{g['slug']}"
    cta = PAGE_BY_SLUG[g["cta"]]
    ld = [{"@context": "https://schema.org", "@type": "Article", "headline": g["title"], "description": g["desc"],
           "mainEntityOfPage": "__SITE__" + path, "image": "__SITE__/assets/og-image.png",
           "author": {"@type": "Organization", "name": BRAND}, "publisher": {"@type": "Organization", "name": BRAND, "logo": {"@type": "ImageObject", "url": "__SITE__/assets/logo-mark.svg"}},
           "datePublished": "2026-01-15", "dateModified": time.strftime("%Y-%m-%d")},
          _crumbs([("Home", "/"), ("Guides", "/guides"), (g["title"], path)])]
    secs = "".join(f"<section class=\"prose\"><h2>{e(h)}</h2>{''.join(f'<p>{e(t)}</p>' for t in ps)}</section>" for h, ps in g["body"])
    body = f'''<body>
<header id="nav" class="nav"></header>
<main class="article">
  <nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a> <span>›</span> <a href="/guides">Guides</a></nav>
  <article><h1>{e(g["title"])}</h1><p class="lead">{e(g["desc"])}</p>{secs}
  <aside class="note promo">Try it yourself: <a href="/{cta["slug"]}"><b>{e(cta["name"])}</b></a>, free and with no sign-up.</aside></article>
</main>
{_footer()}
<script src="/js/common.js" defer></script>
</body></html>'''
    return _head(g["title"] + " | Musego", g["desc"], path, ld=ld, og_type="article") + body


def render_guides_index() -> str:
    cards = "".join(f'<a class="card sm rel" href="/guides/{g["slug"]}"><h3>{e(g["title"])}</h3><p>{e(g["desc"])}</p></a>' for g in GUIDES)
    body = f'''<body><header id="nav" class="nav"></header>
<main><nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a> <span>›</span> <span>Guides</span></nav>
<section class="page-hero"><h1>Audio guides</h1><p class="lead">Practical, plain-English guides to stems, vocals, noise, mastering and file formats.</p></section>
<section><div class="grid three">{cards}</div></section></main>{_footer()}<script src="/js/common.js" defer></script></body></html>'''
    return _head("Audio Guides: Stems, Vocals, Mastering & Formats | Musego", "Learn how to remove vocals, clean noisy recordings, master a song and choose between MP3 and WAV.", "/guides",
                 ld=[_crumbs([("Home", "/"), ("Guides", "/guides")])]) + body


def register(app, web: Path):
    widget = _widget(web)
    cache = {p["slug"]: render_tool_page(p, widget) for p in PAGES}
    gcache = {g["slug"]: render_guide(g) for g in GUIDES}
    gindex = render_guides_index()

    def out(request: Request, text: str) -> HTMLResponse:
        return HTMLResponse(_bust(text.replace("__SITE__", site(request)), web), headers={"Cache-Control": "public, max-age=300"})

    def page_file(name):
        def view(request: Request):
            return out(request, (web / name).read_text())
        return view

    def static_text(text):
        def view(request: Request):
            return out(request, text)
        return view

    for slug, text in cache.items():
        app.add_api_route(f"/{slug}", static_text(text), include_in_schema=False, response_class=HTMLResponse)
    for slug, text in gcache.items():
        app.add_api_route(f"/guides/{slug}", static_text(text), include_in_schema=False, response_class=HTMLResponse)
    app.add_api_route("/guides", static_text(gindex), include_in_schema=False, response_class=HTMLResponse)
    app.add_api_route("/", page_file("index.html"), include_in_schema=False, response_class=HTMLResponse)
    for route, fname in STATIC_PAGES.items():
        app.add_api_route(f"/{route}", page_file(fname), include_in_schema=False, response_class=HTMLResponse)

    @app.get("/robots.txt", include_in_schema=False)
    def robots(request: Request):
        return PlainTextResponse("User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /account\nDisallow: /checkout\nDisallow: /api/\nDisallow: /files/\n"
                                 f"\nSitemap: {site(request)}/sitemap.xml\n")

    @app.get("/sitemap.xml", include_in_schema=False)
    def sitemap(request: Request):
        base, today = site(request), time.strftime("%Y-%m-%d")
        urls = [("/", "1.0", "weekly"), ("/studio", "0.9", "weekly")] + [(f"/{p['slug']}", "0.9", "monthly") for p in PAGES] + \
               [("/guides", "0.6", "weekly")] + [(f"/guides/{g['slug']}", "0.7", "monthly") for g in GUIDES] + [("/support", "0.3", "yearly"), ("/privacy", "0.2", "yearly"), ("/terms", "0.2", "yearly")]
        xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(
            f"  <url><loc>{base}{u}</loc><lastmod>{today}</lastmod><changefreq>{cf}</changefreq><priority>{pr}</priority></url>\n" for u, pr, cf in urls) + "</urlset>\n"
        return Response(xml, media_type="application/xml")

    @app.get("/site.webmanifest", include_in_schema=False)
    def manifest():
        return Response(json.dumps({"name": "Musego", "short_name": "Musego", "start_url": "/studio", "display": "standalone",
                                    "background_color": "#0B0A14", "theme_color": "#0B0A14",
                                    "icons": [{"src": "/assets/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"},
                                              {"src": "/assets/icon-512.png", "sizes": "512x512", "type": "image/png"}]}), media_type="application/manifest+json")

    @app.middleware("http")
    async def headers(request: Request, call_next):
        resp = await call_next(request)
        p = request.url.path
        if p.startswith(("/assets/", "/css/", "/js/")):
            resp.headers.setdefault("Cache-Control", "public, max-age=3600")
        if p.lstrip("/").split("/")[0] in NOINDEX or p.startswith(("/api/", "/files/")):
            resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return resp
