"""Offline regression tests for Meridian card content, cache and delivery."""

import json
import os
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import generate_og as og
import sync_og_to_cdn as sync
from card_text import AGE_NUMBERS, distinct, plain, source_parts, year_span
from render_cards import TEMPLATES, Renderer, save, up_to_date, verify_capture


class Text(unittest.TestCase):
    def test_bibliographic_subtitle_is_complete(self):
        title = "1 Enoch (Book of the Watchers, Book of Parables, Astronomical Book)"
        self.assertEqual(source_parts(title), ("1 Enoch", title[9:-1]))
        self.assertEqual(
            source_parts("The Tablets (Part II (new edition))"),
            ("The Tablets", "Part II (new edition)"),
        )
        self.assertEqual(source_parts("Genesis 1:1"), ("Genesis 1:1", ""))
        self.assertEqual(plain(" **A** [text](/a/) &amp; <i>art</i>  "), "A text & art")

    def test_pointing_does_not_duplicate_a_hebrew_name(self):
        self.assertEqual(distinct("אַבְרָהָם", "אברהם"), "")
        self.assertEqual(distinct("אַבְרָהָם", "Abraham"), "אַבְרָהָם")

    def test_era_and_thousands_are_local(self):
        self.assertEqual(year_span("−21810", "-19650", "de"), "21.810–19.650 v. Chr.")
        self.assertEqual(year_span("-210", "1946", "en"), "210 BCE – 1946")
        self.assertEqual(year_span("-210", "1946", "ja"), "紀元前210年 – 西暦1946年")
        self.assertEqual(year_span("1946", "4106", "fr"), "1946–4106")
        self.assertFalse(year_span("unknown", "", "en"))

    def test_age_data_comes_from_chapter(self):
        self.assertEqual(len(AGE_NUMBERS), 12)
        fm = {"title": "Ère du Verseau", "extra": {"start_year": "1946", "end_year": "4106"}}
        card = og.make_entry(
            "fr", "timeline", "age-of-aquarius", fm, {"navbarTimeline": "Chronologie"}, {}, set()
        )
        self.assertEqual(
            (card.label, card.sign, card.detail), ("Chronologie / XII", "aquarius", "1946–4106")
        )
        del fm["extra"]["start_year"]
        with self.assertRaisesRegex(ValueError, "Missing chapter date"):
            og.make_entry(
                "fr", "timeline", card.slug, fm, {"navbarTimeline": "Chronologie"}, {}, set()
            )

    def test_reader_title_and_edition_win_over_stub_and_counts(self):
        fm = {"title": "2 John", "description": "One chapter, one verse."}
        meta = {"titles": {"he": "השנייה ליוחנן"}}
        card = og.make_entry(
            "he", "library", "2-john", fm, {"navbarLibrary": "ספרייה"}, {}, set(), meta=meta
        )
        self.assertEqual((card.title, card.detail), ("השנייה ליוחנן", ""))
        version = {"titles": {"de": "Jesaja"}, "shortVersionTitles": {"en": "WoH, 2026"}}
        self.assertEqual(
            og.library_text("de", fm, version, {"credits": {"de": {"name": "Elberfelder 1905"}}}),
            ("Jesaja", "Elberfelder 1905"),
        )

    def test_live_section_labels_override_english_placeholders(self):
        fm = {"title": "Sources"}
        card = og.make_entry("de", "sources", "index", fm, {"navbarSources": "Quellen"}, {}, set())
        self.assertEqual((card.title, card.label), ("Quellen", ""))

    def test_paths_for_home_tools_sources_and_nested_pages(self):
        self.assertEqual(og.route(("_index.md",), "fr", {}), ("default", "index"))
        self.assertEqual(og.route(("graph.md",), "fr", {}), ("section", "graph"))
        self.assertEqual(
            og.route(
                ("sources", "_generated", "abc.md"),
                "de",
                {"path": "/de/sources/abc/", "extra": {"source_id": "abc-"}},
            ),
            ("sources", "abc-"),
        )
        self.assertEqual(
            og.route(("sources", "tradition", "_index.md"), "en", {}), (og.TRADITIONS, "index")
        )
        self.assertEqual(
            og.route(("library", "genesis-woh", "lenses", "1.md"), "en", {}), (og.GENESIS, "1")
        )
        with self.assertRaises(ValueError):
            og.Entry("en", "wiki", "../elsewhere", "No")

    def test_only_local_illustrations_are_used(self):
        url = "https://assets.wheelofheaven.world/images/wiki/pic.webp"
        self.assertEqual(og.artwork_path(url), "images/wiki/pic.webp")
        for invalid in (
            "https://example.org/images/wiki/pic.webp",
            "/images/wiki/../../pic.jpg",
            "file:///images/wiki/pic.webp",
            "images/wiki/remote.svg",
        ):
            self.assertFalse(og.artwork_path(invalid))


class Files(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, filename, value):
        path = self.root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        return path

    def test_bad_frontmatter_does_not_pass_as_empty(self):
        with self.assertRaisesRegex(ValueError, "Unclosed"):
            og.frontmatter(self.write("doc.md", "+++\ntitle = 'Incomplete'"))

    def test_chapter_uses_exact_stable_first_verse(self):
        verse = "בְּרֵאשִׁ֖ית"
        record = {
            "bookSlug": "genesis-woh",
            "n": 1,
            "translation": {"status": "stable"},
            "paragraphs": [{"n": 1, "text": verse, "i18n": {"en": "In the beginning"}}],
        }
        fm = {"title": "Genesis 1", "extra": {"chapter": 1}}
        path = self.write("data/library/genesis-woh/chapter-1.json", json.dumps(record))
        card = og.chapter_entry(self.root, "en", "1", fm, set())
        self.assertEqual((card.title, card.label, card.layout), (verse, "Genesis 1:1", "chapter"))
        record["translation"]["status"] = "draft"
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, "reviewed"):
            og.chapter_entry(self.root, "en", "1", fm, set())

    def test_sample_is_never_a_chapter_override(self):
        manifest = self.write(
            "test.yaml", "entries:\n- {section: timeline, slug: age-of-aquarius, title: Old}\n"
        )
        args = Namespace(
            manifest=manifest, no_walk=False, www=self.root, lang=[], samples_only=False, only=[]
        )
        live = og.Entry(
            "en",
            "timeline",
            "age-of-aquarius",
            "Age of Aquarius",
            detail="1946–4106",
            sign="aquarius",
        )
        with patch.object(og, "walk_content", return_value=[live]):
            self.assertEqual(og.collect(args), [live])
            args.only = ["timeline/age-of-aquarius", "timeline/missing"]
            with self.assertRaisesRegex(ValueError, "timeline/missing"):
                og.collect(args)

    def test_sidecar_rejects_stale_inputs_and_damaged_output(self):
        path = self.root / "en/wiki/name.jpg"
        save(path, b"original", "first")
        self.assertTrue(up_to_date(path, "first"))
        self.assertFalse(up_to_date(path, "second"))
        path.write_bytes(b"replaced")
        self.assertFalse(up_to_date(path, "first"))
        path.with_suffix(".jpg.hash").write_bytes(b"\xff")
        self.assertFalse(up_to_date(path, "first"))

    def test_sync_compares_contents_even_with_equal_sizes_and_times(self):
        card = Path("en/wiki/name.jpg")
        source = self.write("out/" + str(card), "ABC")
        dest = self.write("cdn/" + str(card), "XYZ")
        os.utime(source, (10, 10))
        os.utime(dest, (10, 10))
        self.write("out/en/wiki/name.jpg.hash", "ignore")
        self.write("cdn/legacy.png", "keep")
        self.write("cdn/en/wiki/old.jpg", "keep")
        out, cdn = self.root / "out", self.root / "cdn"
        self.assertEqual(sync.plan_sync(out, cdn), ([], [card], [Path("en/wiki/old.jpg")]))
        with (
            patch("sys.argv", ["sync", "--source", str(out), "--dest", str(cdn), "--no-prune"]),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(sync.main(), 0)
        self.assertEqual(dest.read_text(), "ABC")
        self.assertEqual((cdn / "en/wiki/old.jpg").read_text(), "keep")
        self.assertFalse((cdn / "en/wiki/name.jpg.hash").exists())

    @unittest.skipUnless(
        (og.WWW_REPO / "static/brand/wordmark.svg").is_file(), "website checkout required"
    )
    def test_fingerprints_include_templates_glyphs_and_image_contents(self):
        art = self.write("images/wiki/sample.webp", "first")

        def fingerprint(name, card):
            work = self.root / name
            work.mkdir()
            return Renderer(og.WWW_REPO, self.root, work).prepare(card)

        card = og.Entry("he", "wiki", "sample", "A & B", artwork="images/wiki/sample.webp")
        markup, before = fingerprint("one", card)
        self.assertIn('dir="rtl"', markup)
        self.assertIn("A &amp; B", markup)
        self.assertEqual(fingerprint("two", card)[1], before)
        art.write_text("other")
        self.assertNotEqual(fingerprint("three", card)[1], before)
        glyphs = (TEMPLATES / "timeline.html.j2").read_text()
        for sign in AGE_NUMBERS:
            self.assertIn('name == "' + sign + '"', glyphs)

    def test_encoded_frame_guard_with_local_sample(self):
        card = og.OUTPUT_DIR / "en/wiki/abraham.jpg"
        if not card.is_file():
            self.skipTest("render samples first")
        data = card.read_bytes()
        verify_capture(data, [42, 502, 518, 582], True)
        with self.assertRaisesRegex(ValueError, "wordmark"):
            verify_capture(data, [42, 580, 518, 660], True)


if __name__ == "__main__":
    unittest.main()
