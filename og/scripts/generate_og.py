"""Build local 1200×630 Meridian social cards from the published site inputs.

python scripts/generate_og.py --samples-only
python scripts/generate_og.py --only wiki/abraham --only en/default/index
python scripts/generate_og.py --lang fr --dry-run
python scripts/generate_og.py --jobs 3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from card_text import AGE_NUMBERS, distinct, plain, source_parts, year_span

REPO_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = REPO_ROOT / "processed" / "og"
MANIFEST = REPO_ROOT / "manifest.yaml"
WWW_REPO = REPO_ROOT.parent.parent / "www.wheelofheaven.world"
ASSETS = REPO_ROOT.parent.parent / "assets.wheelofheaven.world"
LANGUAGES = ["en", "de", "fr", "es", "ru", "ja", "zh", "zh-Hant", "ko", "he"]
GENESIS = "library/genesis-woh/lenses"
TRADITIONS = "sources/tradition"
LABELS = {
    "wiki": "navbarWiki",
    "timeline": "navbarTimeline",
    "library": "navbarLibrary",
    "articles": "navbarArticles",
    "news": "navbarNews",
    "topics": "navbarTopics",
    "sheets": "librarySourceSheets",
    "sources": "navbarSources",
    "datasets": "navbarDatasets",
    "contributors": "footerContributors",
}
FRONTMATTER = re.compile(r"^\+\+\+[ \t]*\n(.*?)\n\+\+\+(?:\n|$)", re.DOTALL)


@dataclass(frozen=True)
class Entry:
    lang: str
    section: str
    slug: str
    title: str
    label: str = ""
    detail: str = ""
    sign: str = ""
    artwork: str = ""
    sample: bool = False

    def __post_init__(self) -> None:
        if self.lang not in LANGUAGES or not self.title.strip():
            raise ValueError(f"Missing language or title for {self.key}")
        parts = [self.slug]
        if self.section not in (GENESIS, TRADITIONS):
            parts.append(self.section)
        for part in parts:
            if not part or part in (".", "..") or "/" in part or "\\" in part:
                raise ValueError(f"Unsafe card path {self.key}")

    @property
    def key(self) -> str:
        return f"{self.lang}/{self.section}/{self.slug}"

    @property
    def output_path(self) -> Path:
        return OUTPUT_DIR / f"{self.key}.jpg"

    @property
    def layout(self) -> str:
        if self.artwork:
            return "portrait"
        if self.section == "default":
            return "home"
        if self.section == GENESIS and self.slug != "index":
            return "chapter"
        if self.section in ("sources", TRADITIONS) and self.slug != "index":
            return "source"
        if self.section == "timeline":
            return "timeline"
        return "standard"


def frontmatter(path: Path) -> dict:
    content = path.read_text(encoding="utf-8")
    match = FRONTMATTER.match(content)
    if not match:
        if content.startswith("+++"):
            raise ValueError(f"Unclosed frontmatter in {path}")
        return {}
    try:
        return tomllib.loads(match[1])
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: {error}") from error


def route(parts: tuple[str, ...], lang: str, fm: dict) -> tuple[str, str] | None:
    """Match Meridian's page, section and explicit source ID routing."""
    if len(parts) > 2:
        folder = "/".join(parts[:-1])
        if folder in (GENESIS, TRADITIONS):
            slug = Path(parts[-1]).stem
            return folder, "index" if slug == "_index" else fm.get("slug", slug)
        # Other generated records may be published at a flattened path.
        path = fm.get("path", "").strip("/").removeprefix(lang + "/")
        if path.count("/") != 1:
            return None
        parts = tuple(path.split("/"))
    slug = Path(parts[-1]).stem
    if slug == "_index":
        return (parts[0] if len(parts) == 2 else "default", "index")
    extra = fm.get("extra", {})
    slug = extra.get("source_id") or fm.get("slug") or slug
    return (parts[0] if len(parts) == 2 else "section", slug)


def artwork_path(image: str) -> str:
    """Use a local copy of the article art. Never fetch frontmatter URLs."""
    url = urlsplit(image)
    if url.scheme not in ("", "http", "https") or url.netloc not in (
        "",
        "assets.wheelofheaven.world",
    ):
        return ""
    path = url.path.lstrip("/")
    if re.fullmatch(r"images/wiki/[a-zA-Z0-9_.-]+\.(?:webp|avif|png|jpe?g)", path):
        return path
    return ""


def library_text(lang: str, fm: dict, meta: dict, edition: dict) -> tuple[str, str]:
    """Use the same title and edition credit as the reader, even for a stub."""
    titles = meta.get("titles", {})
    title = titles.get(lang) or fm["title"]
    credits = edition.get("credits", {})
    credit = credits.get(lang) or credits.get("en") or {}
    versions = meta.get("versionTitles", {})
    short = meta.get("shortVersionTitles", {})
    original = meta.get("originalLang") or meta.get("primaryLang")
    detail = (
        credit.get("name")
        or versions.get(lang)
        or versions.get("en")
        or short.get(lang)
        or short.get("en")
        or titles.get(original)
        or ""
    )
    return plain(title), plain(detail)


def chapter_entry(www: Path, lang: str, slug: str, fm: dict, samples: set[str]) -> Entry:
    """The card quotes only a signed-off opening verse, with its reference."""
    chapter = fm["extra"]["chapter"]
    if str(chapter) != slug or not slug.isdecimal():
        raise ValueError(f"Invalid Genesis chapter {slug}")
    filename = www / "data/library/genesis-woh" / f"chapter-{slug}.json"
    record = json.loads(filename.read_bytes())
    verse = record["paragraphs"][0]
    if (
        record["translation"]["status"] != "stable"
        or record["n"] != chapter
        or record["bookSlug"] != "genesis-woh"
        or verse["n"] != 1
    ):
        raise ValueError(f"Expected a reviewed opening verse in {filename}")
    return Entry(
        lang,
        GENESIS,
        slug,
        verse["text"],
        f"{plain(fm['title'])}:1",
        sample=f"{GENESIS}/{slug}" in samples,
    )


def make_entry(
    lang: str,
    section: str,
    slug: str,
    fm: dict,
    labels: dict,
    originals: dict,
    samples: set[str],
    *,
    meta=None,
    edition=None,
) -> Entry:
    extra = fm.get("extra", {})
    key = f"{section}/{slug}"
    title = plain(fm["title"])
    label = labels[LABELS[section]] if section in LABELS and slug != "index" else ""
    if section == "default":
        title = labels["question"]
    elif section == "sources" and slug == "index":
        title = labels["navbarSources"]
    elif section == "articles" and slug == "index":
        title = labels["writing"]
    elif section == TRADITIONS:
        label = labels["navbarSources"]
    elif section == GENESIS:
        label = labels["navbarLibrary"]
    if section == "author" and slug != "index":
        label = extra.get("role", "")
    art = ""
    if section in ("wiki", "author"):
        art = artwork_path(extra.get("image", ""))
    detail = plain(extra.get("original_title") or originals.get(key, ""))
    sign = ""
    if section == "sources" and slug != "index":
        title, detail = source_parts(title)
    elif section == "timeline":
        sign = slug.removeprefix("age-of-") if slug.startswith("age-of-") else ""
        if sign and sign not in AGE_NUMBERS:
            raise ValueError(f"Unknown age {key}")
        detail = year_span(extra.get("start_year", ""), extra.get("end_year", ""), lang)
        if sign and not detail:
            raise ValueError(f"Missing chapter date range for {lang}/{key}")
        if sign:
            label += " / " + AGE_NUMBERS[sign]
    elif section in ("news", "articles") and slug != "index":
        detail = str(extra.get("event_date") or fm.get("date") or "")[:10]
    elif section == "library" and slug != "index":
        title, attribution = library_text(lang, fm, meta or {}, edition or {})
        detail = detail or attribution
    if not art and section == "wiki":
        detail = ""
    return Entry(
        lang, section, slug, title, plain(label), distinct(detail, title), sign, art, key in samples
    )


def walk_content(www: Path, manifest: dict) -> list[Entry]:
    config = tomllib.loads((www / "config.toml").read_text(encoding="utf-8"))
    ui = json.loads((www / "data/meridian.json").read_bytes())
    reading = json.loads((www / "data/meridian-reading.json").read_bytes())
    labels = {}
    for lang in LANGUAGES:
        table = config if lang == "en" else config["languages"][lang]
        labels[lang] = {
            **table["translations"],
            "question": ui[lang]["question"],
            "writing": reading[lang]["writing"],
        }
    samples = set(manifest.get("samples", []))
    # The site reuses these original-script names in accessible card text.
    originals = json.loads((www / "data/meridian-og-names.json").read_bytes())
    editions = json.loads((www / "data/meridian-editions.json").read_bytes())
    books = {}
    content = www / "content"
    if not (content / "_index.md").is_file():
        raise ValueError(f"Missing content checkout at {content}")
    entries = {}
    for path in sorted(content.rglob("*.md")):
        parts = path.relative_to(content).parts
        if any(x.startswith(".") for x in parts):
            continue
        lang = "en"
        if parts[0] in LANGUAGES and parts[0] != "en":
            lang, parts = parts[0], parts[1:]
        if parts[0] in ("i18n", "publishing"):
            # The two Publishing pages share their own cover card in www.
            continue
        fm = frontmatter(path)
        if (
            fm.get("draft")
            or fm.get("render") is False
            or fm.get("template") == "search-index.html"
            or not fm.get("title")
        ):
            continue
        pair = route(parts, lang, fm)
        if not pair:
            continue
        section, slug = pair
        if section == "library" and slug in editions and slug not in books:
            books[slug] = json.loads((www / "data/library" / slug / "_meta.json").read_bytes())
        if section == GENESIS and slug != "index":
            entry = chapter_entry(www, lang, slug, fm, samples)
        else:
            entry = make_entry(
                lang,
                *pair,
                fm,
                labels[lang],
                originals,
                samples,
                meta=books.get(slug),
                edition=editions.get(slug),
            )
        if entry.key in entries:
            raise ValueError(f"Duplicate OG destination {entry.key} at {path}")
        entries[entry.key] = entry
    if not entries:
        raise ValueError(f"No published entries in {content}")
    return list(entries.values())


def collect(args: argparse.Namespace) -> list[Entry]:
    manifest = yaml.safe_load(args.manifest.read_text(encoding="utf-8")) or {}
    entries = [] if args.no_walk else walk_content(args.www, manifest)
    combined = {e.key: e for e in entries}
    for raw in manifest.get("entries", []):
        if not raw.get("enabled", True):
            continue
        card = Entry(
            raw.get("lang", "en"),
            raw["section"],
            raw["slug"],
            plain(raw["title"]),
            plain(raw.get("section_label", "")),
            plain(raw.get("original_title", "")),
            sample=bool(raw.get("sample")),
        )
        # A sample must never replace published copy or a dated chapter.
        combined.setdefault(card.key, card)
    selected = [
        e
        for e in combined.values()
        if (not args.lang or e.lang in args.lang)
        and (not args.samples_only or e.sample)
        and (not args.only or e.key in args.only or f"{e.section}/{e.slug}" in args.only)
    ]
    matched = {key for e in selected for key in (e.key, f"{e.section}/{e.slug}")}
    if unknown := set(args.only) - matched:
        raise ValueError(f"No matching card for {', '.join(sorted(unknown))}")
    return selected


def write_gallery(entries: list[Entry]) -> None:
    """Keep the local contact sheet in sync with the most recent selection."""
    rows = []
    for entry in entries:
        rows.append(
            {
                "key": entry.key,
                "title": entry.label if entry.layout == "chapter" else entry.title,
                "alt": " · ".join(x for x in (entry.label, entry.title, entry.detail) if x),
                "sample": entry.sample,
            }
        )
    data = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    (OUTPUT_DIR.parent / "gallery.js").write_text(f"window.ogCards = {data};\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--www", type=Path, default=WWW_REPO, help="Website with its pinned content"
    )
    parser.add_argument(
        "--assets", type=Path, default=ASSETS, help="Local CDN tree with images/wiki"
    )
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument(
        "--only", action="append", default=[], help="section/slug or lang/section/slug"
    )
    parser.add_argument("--lang", action="append", default=[], choices=LANGUAGES)
    parser.add_argument(
        "--samples-only", action="store_true", help="Limit to the manifest sample list"
    )
    parser.add_argument(
        "--no-walk", action="store_true", help="Only custom entries from an explicit manifest"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--force", action="store_true", help="Ignore cached inputs")
    mode.add_argument(
        "--check", action="store_true", help="Fail for missing, stale or damaged output"
    )
    parser.add_argument("--jobs", type=int, default=3, choices=range(1, 9))
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        entries = collect(args)
    except (ValueError, OSError, KeyError) as error:
        parser.error(str(error))
    if not entries:
        parser.error("No entries matched")
    if args.dry_run:
        print(f"Would render {len(entries)} entries")
        for lang in LANGUAGES:
            count = sum(e.lang == lang for e in entries)
            if count:
                print(f"  {lang}: {count}")
        if args.verbose:
            for entry in entries:
                print(f"{entry.key} [{entry.layout}] {entry.title} | {entry.detail}")
        return
    from render_cards import render_all

    asyncio.run(render_all(entries, args))
    if not args.check:
        write_gallery(entries)


if __name__ == "__main__":
    main()
