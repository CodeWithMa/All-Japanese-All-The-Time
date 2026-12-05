import argparse
import json
import re
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter


ROOT = Path(__file__).resolve().parents[1]
WAYBACK = re.compile(r"^https?://web\.archive\.org/web/\d+[a-z_]*(?=/https?://)/")
SECTION = re.compile(r"^-?\d+\.\s*(?:\d+\s+)?\S")
BOILERPLATE = (
    ".seriesmeta, .seriesbox, .rp4wp-related-posts, .sharedaddy, "
    ".jp-relatedposts, .yarpp-related, .wpcnt, fieldset, script, style"
)
MARKUP = {
    "links": "a[href]",
    "images": "img",
    "bold": "b, strong",
    "italics": "i, em",
    "underline": "u, span[style*=underline]",
    "code": "tt, code",
    "line breaks": "br",
    "quotes": "blockquote",
    "list items": "li",
    "headings": "h1, h2, h3, h4, h5, h6",
}


def parse(html):
    return BeautifulSoup(html, "lxml")


def original(url):
    return WAYBACK.sub("", url)


def archived_link(capture, href):
    resolved = urljoin(capture, href)
    target = original(resolved)
    if WAYBACK.match(target):
        resolved = target
    return quote(resolved, safe=":/?#[]@!$&'*+,;=%")


def article_slug(url):
    parts = urlsplit(original(url))
    if parts.hostname not in {"www.alljapaneseallthetime.com", "alljapaneseallthetime.com",
                              "www.ajatt.com", "ajatt.com"}:
        return None
    path = unquote(parts.path).strip("/ ").split("/")
    if len(path) < 2 or path[0] != "blog" or path[1] in {"category", "tag", "archives"}:
        return None
    return path[-1]


def local_articles(root):
    return {
        re.sub(r"^\d+-", "", path.stem): path
        for path in (root / "articles").glob("*.md")
    }


def inventory(toc, root):
    body = parse(toc.read_bytes()).select_one("article .entry-content")
    if not body:
        raise ValueError(f"{toc}: cannot find the archived table of contents")
    articles = local_articles(root)
    section = None
    rows = []
    for node in body.find_all(recursive=False):
        heading = node.get_text(" ", strip=True)
        if node.name == "p" and SECTION.match(heading):
            section = heading
        if not section or node.name not in {"ul", "ol"}:
            continue
        for item in node.find_all("li"):
            link = item.find("a", href=True)
            if not link:
                continue
            url = urljoin("https://web.archive.org", link["href"].strip())
            slug = article_slug(url)
            local = articles.get(slug)
            if local:
                status = "ported" if local.read_text().strip() else "empty"
            else:
                status = "missing" if slug else "reference"
            rows.append({
                "section": section,
                "title": link.get_text(" ", strip=True),
                "slug": slug,
                "original": original(url),
                "archive": url,
                "local": local.relative_to(root).as_posix() if local else None,
                "status": status,
            })
    if not rows:
        raise ValueError(f"{toc}: found no table of contents entries")
    return rows


def post_body(html):
    page = parse(html)
    post = page.select_one("article.post")
    if not post:
        raise ValueError("missing WordPress article")
    heading = post.select_one(".entry-title")
    author = post.select_one("[rel=author]")
    body = post.select_one(".entry-content")
    if not heading or not author or not body:
        raise ValueError("missing article title, author, or body")
    for element in body.select(BOILERPLATE):
        if element.parent:
            element.decompose()
    for element in body.select("b, strong, i, em, span"):
        if not element.find() and not element.get_text(strip=True):
            element.unwrap()
    if not body.get_text(strip=True):
        raise ValueError("empty article body")
    return heading.get_text(" ", strip=True), author.get_text(" ", strip=True), body


class ArticleMarkdown(MarkdownConverter):
    def convert_p(self, el, text, parent_tags):
        text = re.sub(r"^(\d+)([.)])(?=\s)", r"\1\\\2", text.lstrip())
        return super().convert_p(el, text, parent_tags)

    def convert_span(self, el, text, parent_tags):
        if re.search(r"text-decoration:\s*underline", el.get("style", "")):
            return f"<u>{text}</u>"
        return text

    def convert_tt(self, el, text, parent_tags):
        return self.convert_code(el, text, parent_tags)


def normalized_text(body):
    blocks = "p, li, br, h1, h2, h3, h4, h5, h6, blockquote, table, tr, td, th"
    text = parse(str(body))
    for element in text.select(blocks):
        element.insert_before(" ")
        element.insert_after(" ")
    return " ".join(text.get_text().split())


def rendered_body(page, baseurl):
    wrapper = page.select_one("body > .markdown-body")
    if not wrapper:
        return page.body
    title = wrapper.find("h1", recursive=False)
    home = title.find("a", href=True) if title else None
    if home and urlsplit(home["href"]).path == f"{baseurl}/":
        title.decompose()
    footer = wrapper.select_one(":scope > .footer")
    if footer:
        footer.decompose()
    return wrapper


def convert(sources, output):
    rows = json.loads(sources.read_text())
    available = {
        slug: path.name for slug, path in local_articles(ROOT).items() if path.read_text().strip()
    }
    available.update({
        row["slug"]: row["file"]
        for row in rows if row["archive"]
    })
    output.mkdir(parents=True, exist_ok=True)
    for row in rows:
        if not row["archive"]:
            print(f"Skipped (no capture): {row['title']}")
            continue
        filename = Path(row["file"]).name
        if filename != row["file"] or not filename.endswith(".md"):
            raise ValueError(f"expected a Markdown filename, got {row['file']}")
        source = sources.parent / f"{row['slug']}.html"
        title, author, body = post_body(source.read_bytes())
        for link in body.find_all("a", href=True):
            href = link["href"]
            if not href.startswith("#"):
                slug = article_slug(urljoin(row["archive"], href))
                local = available.get(slug)
                fragment = urlsplit(href).fragment
                if local:
                    link["href"] = local + (f"#{fragment}" if fragment else "")
                else:
                    link["href"] = archived_link(row["archive"], href)
        for image in body.find_all("img", src=True):
            remote = urljoin(row["archive"], image["src"])
            local = row.get("images", {}).get(remote)
            image["src"] = local or archived_link(row["archive"], image["src"])
            if not local:
                print(f"Review image in {filename}: {remote}")
        markdown = ArticleMarkdown(
            heading_style="ATX", bullets="-", strong_em_symbol="*", newline_style="BACKSLASH"
        ).convert(str(body))
        credit = f"Originally published by {author} on [All Japanese All The Time (archived)]({row['archive']})."
        (output / filename).write_text(
            f"---\ntitle: {json.dumps(title, ensure_ascii=False)}\n---\n\n"
            f"{markdown.strip()}\n\n---\n\n{credit}\n"
        )


def verify(sources, site, baseurl):
    rows = json.loads(sources.read_text())
    index = parse((site / "00-index.html").read_bytes())
    links = [node["href"] for node in index.find_all("a", href=True)]
    last = -1
    for row in rows:
        if not row["archive"]:
            continue
        path = Path("articles", row["file"]).with_suffix(".html")
        route = f"{baseurl}/{path.as_posix()}"
        position = links.index(route)
        if position <= last:
            raise ValueError(f"{path}: out of order in table of contents")
        last = position
        _, _, source = post_body((sources.parent / f"{row['slug']}.html").read_bytes())
        page = parse((site / path).read_bytes())
        body = rendered_body(page, baseurl)
        credit = body.find("a", href=row["archive"])
        if not credit or not credit.parent.get_text().startswith("Originally published by "):
            raise ValueError(f"{path}: no archive credit")
        credit.parent.decompose()
        if normalized_text(source) != normalized_text(body):
            raise ValueError(f"{path}: rendered text differs from archive")
        for label, selector in MARKUP.items():
            if len(source.select(selector)) != len(body.select(selector)):
                raise ValueError(f"{path}: {label} differ from archive")
        for node in body.select("a[href], img[src]"):
            href = node.get("href") or node.get("src")
            parts = urlsplit(urljoin(route, href))
            if parts.scheme or parts.netloc:
                continue
            if not parts.path.startswith(f"{baseurl}/"):
                raise ValueError(f"{path}: link leaves site: {href}")
            target = site / unquote(parts.path).removeprefix(f"{baseurl}/")
            if not target.is_file():
                raise ValueError(f"{path}: link is missing: {href}")
            if parts.fragment and target.suffix == ".html":
                destination = body if target == site / path else parse(target.read_bytes())
                if not destination.find(id=unquote(parts.fragment)) and not destination.find(
                    "a", attrs={"name": unquote(parts.fragment)}
                ):
                    raise ValueError(f"{path}: link fragment is missing: {href}")
        print(f"Verified {path}")


def main():
    parser = argparse.ArgumentParser(description="Inventory or convert archived AJATT HTML.")
    commands = parser.add_subparsers(dest="command", required=True)
    toc = commands.add_parser("inventory")
    toc.add_argument("html", type=Path)
    port = commands.add_parser("convert")
    port.add_argument("sources", type=Path)
    port.add_argument("output", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("sources", type=Path)
    check.add_argument("site", type=Path)
    check.add_argument("--baseurl", default="")
    args = parser.parse_args()
    if args.command == "inventory":
        print(json.dumps(inventory(args.html, ROOT), ensure_ascii=False, indent=2))
    elif args.command == "convert":
        convert(args.sources, args.output)
    else:
        verify(args.sources, args.site, args.baseurl.rstrip("/"))


if __name__ == "__main__":
    main()
