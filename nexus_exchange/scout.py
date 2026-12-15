"""Offline opportunity normalization. Source assertions are not verification."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from urllib.parse import urlsplit
from html.parser import HTMLParser
import unicodedata

_FIELDS = frozenset('source external_id title source_url retrieved_at deadline currency amount'.split())


def _text(value, limit):
    if type(value) is not str or not value.strip() or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('invalid text')
    # JSON escapes can represent lone surrogates, but UTF-8/SQLite cannot.
    if any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError('invalid Unicode text')
    return value.strip()


def _timestamp(value):
    value = _text(value, 64)
    # fromisoformat can silently carry out-of-range offset minutes into hours.
    # Validate the offset components before using it to normalize provenance.
    if not re.fullmatch(
            r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?'
            r'(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])', value):
        raise ValueError('timestamp requires explicit offset')
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError('invalid timestamp') from exc


def _url(value):
    value = _text(value, 2048)
    if any(c.isspace() for c in value) or '\\' in value:
        raise ValueError('invalid source URL')
    try:
        parts = urlsplit(value)
        port = parts.port
        if parts.scheme != 'https' or not parts.hostname or parts.username is not None or parts.password is not None or port not in (None, 443):
            raise ValueError('invalid source URL')
    except ValueError as exc:
        raise ValueError('invalid source URL') from exc
    return value


@dataclass(frozen=True, slots=True)
class Opportunity:
    key: str
    source: str
    external_id: str
    title: str
    source_url: str
    retrieved_at: datetime
    deadline: datetime | None
    currency: str | None
    amount: Decimal | None


def _opportunity_key(source, external_id):
    """Stable key for already validated canonical source and external ID."""
    return hashlib.sha256(json.dumps([source, external_id], ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()


def normalize(raw):
    if type(raw) is not dict or any(type(k) is not str for k in raw) or set(raw) != _FIELDS:
        raise ValueError('invalid opportunity schema')
    source = _text(raw['source'], 100)
    external_id = _text(raw['external_id'], 256)
    title = _text(raw['title'], 512)
    url = _url(raw['source_url'])
    retrieved = _timestamp(raw['retrieved_at'])
    deadline = None if raw['deadline'] is None else _timestamp(raw['deadline'])
    currency, amount = raw['currency'], raw['amount']
    if (currency is None) != (amount is None):
        raise ValueError('amount and currency must be paired')
    if currency is not None:
        if type(currency) is not str or not re.fullmatch('[A-Za-z]{3}', currency):
            raise ValueError('invalid currency code format')
        currency = currency.upper()
        if type(amount) is not str or not re.fullmatch(r'\d{1,12}(?:\.\d{1,4})?', amount):
            raise ValueError('invalid decimal amount')
        try:
            amount = Decimal(amount)
        except InvalidOperation as exc:
            raise ValueError('invalid decimal amount') from exc
    key = _opportunity_key(source, external_id)
    return Opportunity(key, source, external_id, title, url, retrieved, deadline, currency, amount)


def deduplicate(records):
    """Latest observation wins; conflicting equal-time snapshots fail closed."""
    latest = {}
    seen = {}
    for item in records:
        if type(item) is not Opportunity:
            raise ValueError('expected normalized opportunity')
        snapshot = (item.key, item.retrieved_at)
        if snapshot in seen and seen[snapshot] != item:
            raise ValueError('conflicting snapshots')
        seen[snapshot] = item
        if item.key not in latest or item.retrieved_at > latest[item.key].retrieved_at:
            latest[item.key] = item
    return tuple(latest[key] for key in sorted(latest))


# Bounded, extractive source descriptions for local notice review.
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
    missing = "No source description excerpt is saved. Consult the official notice for the actual requirements."
    if lead["source"] == "sam":
        missing += " SAM.gov provides a separate authenticated description endpoint; automatic retrieval is not enabled."
    if lead["source"] == "usaspending":
        missing = "Historical award information, not a current solicitation. No new procurement requirement is established."
    return "\n\n".join((
        lead["title"],
        "WHAT THE NOTICE SAYS (SOURCE EXCERPT, NOT COMPLETE REQUIREMENTS)\n" + (excerpt or missing),
        "SOURCE\n" + lead["source"] + " · " + lead["notice_id"] + "\n" + lead["source_url"],
        "Reported deadline: " + (lead.get("deadline") or lead.get("earliest_deadline_date") or "Not verified"),
        "Latest saved observation: " + lead["retrieved_at"],
        "Historical source information; review the complete notice and eligibility before acting. No commercial authority."))
