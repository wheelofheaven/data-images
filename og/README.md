# Wheel of Heaven share cards

Meridian uses 1200 × 630 JPEGs for Open Graph and Twitter previews. This
pipeline renders the cards locally from the same publication as the site.
The Publishing section supplies its own cover.

## Quick start

Keep `data-images`, `www.wheelofheaven.world` and `assets.wheelofheaven.world`
side by side. Use the website's pinned `content` and `data/library` checkouts.
The asset checkout needs `images/wiki` for the existing illustrations and
`images/og` for a local sync. Work from `data-images/og`.

```sh
mise run setup
mise run dry-run
mise run samples
mise run test
```

Open [contact-sheet.html](contact-sheet.html) after a render. It reads
`processed/gallery.js` from the latest selection. Filter by language or
section, search by title or path and open a card to view the actual file.
The sample list in `manifest.yaml` points to real pages. All examples use
current copy.

```sh
venv/bin/python scripts/generate_og.py --only wiki/abraham
venv/bin/python scripts/generate_og.py --only he/wiki/abraham
venv/bin/python scripts/generate_og.py --only library/genesis-woh/lenses/1
venv/bin/python scripts/generate_og.py --lang ja --dry-run -v
```

Use `--www` and `--assets` for non-sibling checkouts. Python 3.11 and the
dependencies in `scripts/requirements.txt` are required. The renderer uses a
temporary offline browser context. It tries Chrome first and falls back to
Playwright Chromium. Set `OG_BROWSER_CHANNEL=chromium` to use the bundled
browser directly. Install system fonts for the scripts being rendered,
including East Asian scripts, before a full run.

## Layout and inputs

| Card | Content |
|---|---|
| Homepage | The question in `data/meridian.json` over the site's night sky |
| Timeline | Chapter years from `extra.start_year` and `extra.end_year` plus a line symbol selected by the age slug |
| Illustrated Wiki and author | Local copy of the published artwork, with a name in its original script where supplied |
| Sources | Work title and optional subtitle on paper. The longest records get the full width |
| Genesis chapters | Opening verse and reference from the published Hebrew chapter |
| Other pages | Milky Way, localized title and an optional detail such as an edition or date |

`data/meridian-og-names.json` in the website supplies the short original-script
names used by both the cards and their alt text. Library titles and credits
come from `data/library/<slug>/_meta.json` and `data/meridian-editions.json`.
The renderer reads navigation labels from `config.toml` and the Writing
heading from `data/meridian-reading.json`. Keep bibliographic titles as
published. Summaries, claim labels and changing chapter totals stay with
the page.

The shared template and CSS use the website's brand SVGs, photography and
vendored fonts. The layout measures the text after the fonts and images load.
It checks the headline, label, symbol and wordmark bounds, then checks the
captured JPEG dimensions and the ink in the logo area. A failed card stops the
run. A subsequent run uses the completed cards.

## Full build and verification

```sh
mise run render
mise run check
venv/bin/python scripts/sync_og_to_cdn.py --no-prune --dry-run
venv/bin/python scripts/sync_og_to_cdn.py --no-prune
```

`--check` verifies the input digest and the checksum of each expected JPEG
without launching a browser. The digest covers rendered HTML, CSS, the fit
script, vendored fonts, selected artwork and JPEG settings. Use `--force`
after changing the browser, host fonts or capture implementation. Use
`--jobs 1` through `--jobs 8` to adjust parallelism. The default is three.

The sync copies JPEGs to the local assets checkout. `--no-prune` retains
unrelated or earlier images during incremental work. Sidecars and the gallery
remain local. Only consider deletion after reviewing a complete inventory.

From `www.wheelofheaven.world`, compare the site with the candidate assets.

```sh
python3 scripts/build_meridian_og.py ../assets.wheelofheaven.world
mise run build-prod
mise exec -- uv run scripts/audit_meridian.py public --assets ../assets.wheelofheaven.world --strict
```

The full audit expects the **complete** CDN tree including audio and video.
It also accepts a complete Git tree JSON inventory. Review the assets changes
and deploy them before a website release that advertises new image paths.
Neither generation nor sync publishes anything.

See the [pipeline guide](https://docs.wheelofheaven.world/contributing/dev/og-image-pipeline/)
for routing, overrides and troubleshooting.
