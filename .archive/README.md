# Porting AJATT posts

The [archived table of contents](https://web.archive.org/web/20220402213444/http://www.alljapaneseallthetime.com/blog/all-japanese-all-the-time-ajatt-how-to-learn-japanese-on-your-own-having-fun-and-to-fluency/) sets the reading order. `ajatt.py inventory TOC.html` lists article entries, external references, and the state of each local article. It does not treat an empty placeholder as a completed port.

Run the tool with Python and `beautifulsoup4`, `lxml`, and `markdownify`. On Nix:

```sh
nix-shell -p 'python3.withPackages (ps: with ps; [ beautifulsoup4 lxml markdownify ])'
```

1. Download the archived contents as HTML and run `python .archive/ajatt.py inventory TOC.html`. Pick one section in source order.
2. Save the batch manifest and the archived `SLUG.html` files together in a scratch directory. Use the actual capture URL after redirects. [The first batch manifest](start-of-the-journey.json) shows the format. Set `archive` to `null` if no usable capture exists.
3. Run `python .archive/ajatt.py convert SCRATCH/sources.json SCRATCH/generated`. Review the generated Markdown before moving it into `articles/` and adding links to `00-index.md`. Existing article files are not migration inputs.
4. Build with the GitHub Pages Jekyll plugins, then run `python .archive/ajatt.py verify SCRATCH/sources.json SITE --baseurl /All-Japanese-All-The-Time`. Use the base URL passed to that build. The check compares article text and formatting against the captures and checks the order and local links in the built site.

For posts with images, check each capture separately. Download and inspect usable images before placing them under `assets/images/`. An optional `images` map in a manifest entry maps the full archived image URL to its relative local path, such as `../assets/images/example.webp`. If the archive only has a broken or degraded copy, keep a known-good local image and record it in the map.
