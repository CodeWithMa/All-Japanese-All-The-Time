# Regenerating the site

[`sources.json`](sources.json) records the table of contents, one captured source per article, and the URL and checksum of each recovered image. Every image in the generated site comes from this manifest.

Run the generator with Python, `beautifulsoup4`, and `lxml`. On Nix:

```sh
nix-shell -p 'python3.withPackages (ps: with ps; [ beautifulsoup4 lxml ])'
python3 .archive/build.py --cache /tmp/ajatt-cache --output /tmp/ajatt-generated
python3 .archive/check.py /tmp/ajatt-generated
```

The output directory must be new. The cache keeps downloaded sources between runs. If a source is unavailable or an image checksum differs, the build stops rather than publishing an incomplete site. Compare the output with [`site/`](../site/) before replacing it. The Pages workflow uploads the committed `site/` directory as-is.
