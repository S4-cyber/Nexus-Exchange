"""Bounded, extractive notice text for local review; never action authority."""
from html.parser import HTMLParser
import re
import unicodedata

MAX_SCAN = 16000
MAX_EXCERPT = 1000
_PRIVATE = re.compile(r"@|https?://|\b(?:e-?mail|courriel|telephone|téléphone|fax)\b|\b\d{3}[-. ]\d{3}[-. ]\d{4}\b", re.I)


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        elif tag in ("p", "br", "div", "li", "tr", "h1", "h2", "h3"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1
        elif tag in ("p", "div", "li", "tr", "h1", "h2", "h3"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain_source_text(value):
    if type(value) is not str or not value:
        return ""
    parser = _TextParser()
    try:
        parser.feed(value[:MAX_SCAN])
        parser.close()
    except (ValueError, AssertionError):
        return ""
    cleaned = "".join(" " if unicodedata.category(c).startswith("C") else c
                      for c in "".join(parser.parts))
    return " ".join(cleaned.split())[:MAX_SCAN]


def source_excerpt(text):
    """Return a short display excerpt, withholding obvious contact/URL content.

    This is not comprehensive personal-data detection or a semantic summary.
    The input is already cleaned by plain_source_text.
    """
    if type(text) is not str or not text or len(text) > MAX_SCAN or _PRIVATE.search(text):
        return None
    if len(text) <= MAX_EXCERPT:
        return text
    return text[:MAX_EXCERPT + 1].rsplit(" ", 1)[0] if " " in text[:MAX_EXCERPT + 1] else text[:MAX_EXCERPT]


def render_notice(lead):
    excerpt = lead.get("source_description_excerpt")
    return "\n\n".join((
        lead["title"],
        "WHAT THE NOTICE SAYS\n" + (excerpt or "No source description excerpt is saved. Only the published title is available; consult the official notice for the actual requirements."),
        "SOURCE\n" + lead["source"] + " · " + lead["notice_id"] + "\n" + lead["source_url"],
        "Reported deadline: " + (lead.get("deadline") or lead.get("earliest_deadline_date") or "Not verified"),
        "Latest saved observation: " + lead["retrieved_at"],
        "Historical source information; review the complete notice and eligibility before acting. No commercial authority."))
