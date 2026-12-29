"""Short, localized text for Meridian's share cards. No network access."""

from __future__ import annotations

import html
import re
import unicodedata

# Same sign order as the twelve age chapters, not calendar-month order.
AGE_NUMBERS = dict(
    zip(
        [
            "capricorn",
            "sagittarius",
            "scorpio",
            "libra",
            "virgo",
            "leo",
            "cancer",
            "gemini",
            "taurus",
            "aries",
            "pisces",
            "aquarius",
        ],
        ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"],
        strict=True,
    )
)


def plain(value: str) -> str:
    """Keep display text from an inline Markdown/HTML title."""
    value = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"</?[a-zA-Z][^>]*>", "", value)
    value = html.unescape(value.replace("**", "").replace("*", "").replace(chr(96), ""))
    return " ".join(value.split())


def distinct(original: str, title: str) -> str:
    """Don't repeat a name simply because one spelling has pointing."""

    def key(value: str) -> str:
        return "".join(
            char for char in unicodedata.normalize("NFD", value.casefold()) if char.isalnum()
        )

    return original if key(original) != key(title) else ""


def source_parts(title: str) -> tuple[str, str]:
    """Break a bibliographic title at a natural subtitle boundary."""
    if len(title) > 28:
        # Keep balanced parentheticals together, including inner parentheses.
        main, mark, tail = title.partition(" (")
        if (
            mark
            and title.endswith(")")
            and tail.count(")") == tail.count("(") + 1
            and len(main) <= 48
        ):
            return main, tail[:-1]
        parts = re.split(r" — |: ", title, maxsplit=1)
        if len(parts) == 2 and 3 <= len(parts[0]) <= 48 and parts[1]:
            return parts[0], parts[1]
    return title, ""


def year_span(start: str, end: str, lang: str) -> str:
    """Mirror Meridian's local era names. Common-era years can stand alone."""
    start, end = [str(v).strip().replace("−", "-") for v in (start, end)]
    if not re.fullmatch(r"-?\d+", end) or not re.fullmatch(r"-?\d+", start):
        return ""
    a, b = int(start), int(end)

    def common(text: str) -> str:
        if lang == "ja":
            return f"西暦{text}年"
        if lang in ("zh", "zh-Hant"):
            return ("公元" if lang == "zh" else "西元") + f" {text} 年"
        if lang == "ko":
            return f"서기 {text}년"
        return text

    if a >= 0:
        return common(f"{a}–{b}")
    separator = "." if lang in ("de", "es") else "\u202f" if lang in ("fr", "ru") else ","

    def number(year: int) -> str:
        return f"{abs(year):,}".replace(",", separator)

    def before(text: str) -> str:
        if lang == "ja":
            return f"紀元前{text}年"
        if lang in ("zh", "zh-Hant"):
            return ("公元前" if lang == "zh" else "西元前") + f" {text} 年"
        if lang == "ko":
            return f"기원전 {text}년"
        suffix = {
            "de": "v. Chr.",
            "fr": "av. J.-C.",
            "es": "a. C.",
            "ru": "до н. э.",
            "he": "לפנה״ס",
        }.get(lang, "BCE")
        return f"{text} {suffix}"

    if b < 0:
        return before(f"{number(a)}–{number(b)}")
    return f"{before(number(a))} – {common(str(b))}"
