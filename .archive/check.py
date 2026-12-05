import argparse
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

from build import ROOT, parse


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(site, manifest):
    site = site.resolve()
    articles = [row["file"] for row in manifest["articles"]]
    images = {row["file"]: row["sha256"] for row in manifest["images"]}
    pages = {file: parse((site / file).read_bytes()) for file in ["index.html", "00-index.html", *articles]}
    files = {path.relative_to(site).as_posix() for path in site.rglob("*") if path.is_file()}
    require(files == {*pages, *images, "site.css"}, "Site files do not match the manifest")
    require((site / "index.html").read_bytes() == (site / "00-index.html").read_bytes(), "Index alias differs")
    for file, digest in images.items():
        require(sha256((site / file).read_bytes()).hexdigest() == digest, f"Image checksum differs: {file}")
    links = [node["href"] for node in pages["index.html"].select("main a[href]")]
    order = [links.index(file) for file in articles]
    require(order == sorted(order), "Article links are out of table-of-contents order")
    for file in articles:
        body = pages[file].select_one("main article")
        require(body and body.get_text(strip=True), f"Empty article: {file}")
    ids = {
        file: {tag["id"] for tag in html.find_all(id=True)} |
        {tag["name"] for tag in html.find_all("a", attrs={"name": True})}
        for file, html in pages.items()
    }
    used_images = set()
    for file, html in pages.items():
        for node in html.select("a[href], img[src], link[href]"):
            href = node.get("href") or node.get("src")
            parts = urlsplit(href)
            if parts.scheme or parts.netloc:
                require(node.name != "img", f"Image not included in the site: {file} → {href}")
                continue
            page = site / file
            target = (page.parent / unquote(parts.path)).resolve() if parts.path else page
            require(target.is_relative_to(site), f"Link leaves the site: {file} → {href}")
            relative = target.relative_to(site).as_posix()
            require(relative in files, f"Missing link target: {file} → {href}")
            if parts.fragment and relative in ids:
                require(unquote(parts.fragment) in ids[relative], f"Missing fragment: {file} → {href}")
            if node.name == "img":
                used_images.add(relative)
    require(used_images == set(images), "Published image references differ from the manifest")
    print(f"Verified {len(articles)} articles, {len(images)} images, table-of-contents order, and local links.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check the generated AJATT site.")
    parser.add_argument("site", type=Path)
    args = parser.parse_args()
    check(args.site, json.loads((ROOT / "sources.json").read_text()))
