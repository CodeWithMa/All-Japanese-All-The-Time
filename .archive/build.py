import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import urlopen

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
WAYBACK = re.compile(r"^https?://web\.archive\.org/web/\d+[a-z_]*/(?=https?://)")
AJATT_HOSTS = {
    "alljapaneseallthetime.com", "www.alljapaneseallthetime.com",
    "ajatt.com", "www.ajatt.com", "alljapanesealltheti.me",
}
ARTICLE = 'article[id^="post-"], div[id^="post-"].hentry, .hentry'
SITE_CHROME = (
    ".seriesmeta, .seriesbox, .rp4wp-related-posts, .sharedaddy, "
    ".jp-relatedposts, .yarpp-related, .wpcnt, fieldset, script, style, form, input, button, noscript"
)
STYLE = """
html { color-scheme: light dark; }
body { max-width: 46rem; margin: 0 auto; padding: 1.5rem 1rem 4rem;
  font: 1rem/1.65 system-ui, sans-serif; overflow-wrap: anywhere; }
nav, .source { border-block: 1px solid GrayText; margin: 1.1rem 0; padding: .6rem 0; }
h1, h2, h3 { line-height: 1.25; } a { text-underline-offset: .15em; }
img { max-width: 100%; height: auto; } pre { overflow: auto; }
blockquote { border-inline-start: .2rem solid GrayText; margin-inline: 0; padding-inline: 1rem; }
table { border-collapse: collapse; } td, th { border: 1px solid GrayText; padding: .25rem .4rem; }
""".lstrip()


def parse(html):
    return BeautifulSoup(html, "lxml")


def read_source(url, cache, checksum=None):
    path = cache / sha256(url.encode()).hexdigest()
    cached = path.exists()
    if cached:
        data = path.read_bytes()
    else:
        with urlopen(url, timeout=30) as response:
            data = response.read()
    if checksum and sha256(data).hexdigest() != checksum:
        raise ValueError(f"Image did not match its recorded checksum: {url}")
    if not cached:
        path.write_bytes(data)
    return data


def page(title, content, depth=0):
    top = "../" * depth
    title = escape(title)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · AJATT archive</title><link rel="stylesheet" href="{top}site.css"></head>
<body><nav><a href="{top}index.html">Contents</a></nav>
<main><h1>{title}</h1>
{content}
</main></body></html>
"""


def source_url(base, href):
    url = urljoin(base, href)
    inner = WAYBACK.sub("", url)
    if WAYBACK.match(inner):
        url = inner
    return url if urlsplit(url).scheme in {"http", "https", "mailto", "tel"} else None


def slug_from_url(url):
    parts = urlsplit(WAYBACK.sub("", url))
    if parts.hostname not in AJATT_HOSTS:
        return None
    path = unquote(parts.path).removesuffix("/index.html").strip("/ ").split("/")
    if len(path) >= 2 and path[0] == "blog" and path[1] not in {"category", "tag", "archives"}:
        return path[-1]
    return None


def clean(body, base, article_paths, depth):
    for element in body.select(SITE_CHROME):
        if element.parent:
            element.decompose()
    for element in body.find_all(True):
        for attribute in list(element.attrs):
            if attribute.lower().startswith("on") or attribute.lower() in {"srcdoc", "srcset"}:
                del element[attribute]
    for anchor in body.find_all("a", href=True):
        href = source_url(base, anchor["href"].strip())
        anchor.attrs.pop("target", None)
        if not href:
            del anchor["href"]
            continue
        fragment = urlsplit(href).fragment
        if anchor["href"].startswith("#"):
            anchor["data-source-href"] = href
        elif local := article_paths.get(slug_from_url(href)):
            anchor["href"] = "../" * depth + local + (f"#{fragment}" if fragment else "")
            anchor["data-source-href"] = href
        else:
            anchor["href"] = href
    for embed in body.select("iframe, object, embed, video, audio"):
        if not embed.parent:
            continue
        src = embed.get("src") or embed.get("data")
        if not src and (source := embed.find("source", src=True)):
            src = source["src"]
        if src and (url := source_url(base, src)):
            embed.replace_with(parse(
                f'<a href="{escape(url)}">External media from the original</a>'
            ).a)
        else:
            embed.decompose()


def reconcile_fragments(pages):
    ids = {
        path: {tag["id"] for tag in html.find_all(id=True)} |
        {tag["name"] for tag in html.find_all("a", attrs={"name": True})}
        for path, html in pages.items()
    }
    for path, html in pages.items():
        for anchor in html.find_all("a", attrs={"data-source-href": True}):
            source = anchor.attrs.pop("data-source-href")
            parts = urlsplit(anchor["href"])
            target = (path.parent / unquote(parts.path)).resolve() if parts.path else path
            if target not in ids or parts.fragment and unquote(parts.fragment) not in ids[target]:
                anchor["href"] = source


def build(output, cache, manifest):
    output = output.resolve()
    output.mkdir()
    (output / "articles").mkdir()
    (output / "assets/images").mkdir(parents=True)
    cache.mkdir(parents=True, exist_ok=True)
    articles = manifest["articles"]
    article_paths = {row["slug"]: row["file"] for row in articles}
    images = {(row["article"], row["requested"]): row for row in manifest["images"]}
    sources = {row["source"]: None for row in articles}
    sources[manifest["contents"]] = None
    sources.update({row["source"]: row["sha256"] for row in images.values()})
    with ThreadPoolExecutor(max_workers=4) as pool:
        data = dict(zip(sources, pool.map(lambda url: read_source(url, cache, sources[url]), sources)))

    pages = {}
    seen_images = set()
    for row in articles:
        source = row["source"]
        original = parse(data[source]).select_one(ARTICLE)
        title = original.select_one(".entry-title").get_text(" ", strip=True)
        author = original.select_one("[rel=author], .author")
        body = original.select_one(".entry-content")
        clean(body, source, article_paths, 1)
        for image in body.find_all("img"):
            src = image.get("data-src") or image.get("src")
            requested = source_url(source, src) if src else None
            key = row["slug"], requested
            if key not in images:
                raise ValueError(f"Unrecorded image in {row['slug']}: {requested}")
            record = images[key]
            seen_images.add(key)
            (output / record["file"]).write_bytes(data[record["source"]])
            for name in ("width", "height", "data-src", "srcset"):
                image.attrs.pop(name, None)
            image["src"] = "../" + record["file"]
            image["loading"] = "lazy"
            if record["alt"]:
                image["alt"] = record["alt"]
        credit = f'By {escape(author.get_text(" ", strip=True))} · ' if author else ""
        label = "Wayback capture" if WAYBACK.match(source) else "Archived mirror"
        article = f'<p class="source">{credit}<a href="{escape(source)}">{label}</a></p>'
        article += f"<article>{body.decode_contents()}</article>"
        pages[output / row["file"]] = parse(page(title, article, 1))
    if seen_images != set(images):
        raise ValueError("The captured articles did not use all recorded images")

    toc_url = manifest["contents"]
    toc = parse(data[toc_url]).select_one("article .entry-content")
    for icon in toc.find_all("img"):
        icon.decompose()
    clean(toc, toc_url, article_paths, 0)
    index = output / "index.html"
    pages[index] = parse(page("All Japanese All The Time", toc.decode_contents()))
    reconcile_fragments(pages)
    for path, html in pages.items():
        path.write_text("\n".join(line.rstrip(" \t") for line in str(html).split("\n")))
    (output / "00-index.html").write_bytes(index.read_bytes())
    (output / "site.css").write_text(STYLE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate the static AJATT site from recorded archive sources.")
    parser.add_argument("--output", type=Path, required=True, help="a new directory")
    parser.add_argument("--cache", type=Path, required=True, help="download cache for archived source files")
    args = parser.parse_args()
    build(args.output, args.cache, json.loads((ROOT / "sources.json").read_text()))
