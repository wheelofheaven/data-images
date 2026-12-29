"""Offline rendering and layout checks for the Open Graph generator."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
from collections import Counter
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from PIL import Image
from playwright.async_api import async_playwright

if TYPE_CHECKING:
    from generate_og import Entry

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
WIDTH, HEIGHT, QUALITY = 1200, 630, 88
logger = logging.getLogger(__name__)


def bytes_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Renderer:
    """All dependencies live inside an isolated, disposable render directory."""

    def __init__(self, www: Path, assets: Path, work: Path):
        self.work = work
        self.www = www.resolve()
        self.assets = assets.resolve()
        self.theme = self.www / "themes/meridian/static"
        static = self.www / "static"
        self.template = Environment(
            loader=FileSystemLoader(TEMPLATES),
            autoescape=True,
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        ).get_template("_base.html.j2")
        self.mark = (static / "brand/logomark.svg").read_text(encoding="utf-8")
        self.wordmark = (static / "brand/wordmark.svg").read_text(encoding="utf-8")
        self.fit = (TEMPLATES / "fit.js").read_text(encoding="utf-8")
        css = (TEMPLATES / "_base.css").read_text(encoding="utf-8")
        for name, folder in [("fonts", static), ("theme-fonts", self.theme)]:
            (work / name).symlink_to(folder / "fonts/vendor", target_is_directory=True)
        fonts = [bytes_hash(work / f) for f in sorted(set(re.findall(r'url\("([^"]+)"\)', css)))]
        # Hash the actual CSS, layout checks, typefaces and encoder settings.
        # Rendered markup below includes the selected template and brand SVGs.
        self.style_hash = hashlib.sha256(
            "\n".join(
                [
                    f"clip:{WIDTH}x{HEIGHT}q{QUALITY}",
                    css,
                    self.fit,
                    *fonts,
                ]
            ).encode()
        )
        self.page = work / "index.html"
        self.page.write_text(
            '<!doctype html><meta charset="utf-8"><style>' + css + "</style><body></body>",
            encoding="utf-8",
        )
        self.images: dict[Path, str] = {}

    def image(self, card: Entry) -> str:
        if card.artwork:
            path = (self.assets / card.artwork).resolve()
            if not path.is_relative_to(self.assets / "images/wiki"):
                raise ValueError(f"Invalid artwork path for {card.key}")
        elif card.layout == "standard":
            path = self.www / "static/images/essentials/wheel-of-heaven-background.avif"
        else:
            filename = {"source": "desk", "home": "sky", "timeline": "horizon", "chapter": "land"}[
                card.layout
            ]
            path = self.theme / f"images/meridian/{filename}.webp"
        if path not in self.images:
            name = bytes_hash(path) + path.suffix
            if not (self.work / name).exists():
                (self.work / name).symlink_to(path)
            self.images[path] = name
        return self.images[path]

    def prepare(self, card: Entry) -> tuple[str, str]:
        markup = self.template.render(
            card=card,
            image=self.image(card),
            direction="rtl" if card.lang == "he" else "ltr",
            detail_direction="ltr" if card.layout == "timeline" and card.lang != "he" else "auto",
            mark=self.mark,
            wordmark=self.wordmark,
        )
        digest = self.style_hash.copy()
        digest.update(markup.encode("utf-8"))
        return markup, digest.hexdigest()


def up_to_date(path: Path, digest: str) -> bool:
    sidecar = path.with_suffix(".jpg.hash")
    if not path.is_file() or not sidecar.is_file():
        return False
    fields = sidecar.read_bytes().split()
    return (
        len(fields) == 2 and fields[0] == digest.encode() and fields[1] == bytes_hash(path).encode()
    )


def verify_capture(jpeg: bytes, logo: list[int], dark_ink: bool) -> None:
    """Check the encoded image too. A valid DOM can still yield a torn frame."""
    with Image.open(BytesIO(jpeg)) as im:
        if im.format != "JPEG" or im.size != (WIDTH, HEIGHT):
            raise ValueError("Unexpected image format or dimensions")
        mark = im.crop(logo).convert("L")
    # A little of every letter group and the emblem appears both above and
    # below the midline. A blank, clipped or repeated strip fails this test.
    for column in range(5):
        x0 = mark.width * column // 5
        x1 = mark.width * (column + 1) // 5
        for y in (0, mark.height // 2):
            box = mark.crop((x0, y, x1, y + mark.height // 2))
            levels = box.histogram()
            ink = sum(levels[:128]) if dark_ink else sum(levels[168:])
            if not 0.03 < ink / (box.width * box.height) < 0.25:
                raise ValueError("Incomplete wordmark in captured JPEG")


def save(path: Path, jpeg: bytes, digest: str) -> None:
    """Publish each complete JPEG before updating its cache key."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_bytes(jpeg)
    tmp.replace(path)
    checksum = hashlib.sha256(jpeg).hexdigest()
    path.with_suffix(".jpg.hash").write_text(f"{digest} {checksum}\n", encoding="ascii")


async def render_all(entries: list[Entry], args) -> None:
    with TemporaryDirectory(prefix="woh-cards-") as temp:
        renderer = Renderer(args.www, args.assets, Path(temp))
        queue = asyncio.Queue()
        skipped = 0
        for card in entries:
            _, digest = renderer.prepare(card)
            if not args.force and up_to_date(card.output_path, digest):
                skipped += 1
            else:
                queue.put_nowait(card)
        total = queue.qsize()
        print(f"{total} to render, {skipped} unchanged.", flush=True)
        if args.check and total:
            examples = ", ".join(queue.get_nowait().key for _ in range(min(total, 5)))
            raise SystemExit(f"{total} missing, stale or damaged cards including {examples}")
        if not total:
            return
        sizes = Counter()
        wide = completed = 0

        async def worker(context):
            nonlocal completed, wide
            page = await context.new_page()
            try:
                await page.goto(renderer.page.as_uri(), wait_until="load")
                while not queue.empty():
                    card = queue.get_nowait()
                    markup, digest = renderer.prepare(card)
                    try:
                        fit = await page.evaluate(renderer.fit, markup)
                        jpeg = await page.screenshot(
                            type="jpeg",
                            quality=QUALITY,
                            timeout=30000,
                            clip={"x": 0, "y": 0, "width": WIDTH, "height": HEIGHT},
                        )
                        verify_capture(jpeg, fit["logo"], card.layout in ("source", "portrait"))
                        save(card.output_path, jpeg, digest)
                    except Exception as error:
                        raise RuntimeError(f"{card.key}: {error}") from error
                    sizes[fit["pixels"]] += 1
                    wide += fit["full"]
                    completed += 1
                    if args.verbose:
                        logger.info(
                            "%s %dpx %s",
                            card.key,
                            fit["pixels"],
                            "full" if fit["full"] else card.layout,
                        )
                    elif completed % 250 == 0:
                        logger.info("Checked and rendered %d/%d", completed, total)
            finally:
                await page.close()

        async with async_playwright() as playwright:
            channel = os.environ.get("OG_BROWSER_CHANNEL", "chrome")
            try:
                browser = await playwright.chromium.launch(
                    channel=channel if channel != "chromium" else None, args=["--disable-gpu"]
                )
            except Exception:
                if channel == "chromium":
                    raise
                logger.warning("System Chrome unavailable, trying bundled Chromium")
                browser = await playwright.chromium.launch(args=["--disable-gpu"])
            try:
                context = await browser.new_context(
                    # Leave room beyond the clip. A viewport-sized capture on
                    # macOS can repeat the top of a frame under browser chrome.
                    viewport={"width": WIDTH + 80, "height": HEIGHT + 170},
                    device_scale_factor=1,
                    offline=True,
                    service_workers="block",
                    reduced_motion="reduce",
                )
                async with asyncio.TaskGroup() as workers:
                    for _ in range(min(total, args.jobs)):
                        workers.create_task(worker(context))
                await context.close()
            finally:
                await browser.close()
        print(
            f"Rendered {completed} cards, including {wide} full-width sources. "
            f"Title sizes {min(sizes)}–{max(sizes)}px."
        )
