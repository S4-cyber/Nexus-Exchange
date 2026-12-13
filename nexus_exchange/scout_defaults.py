"""Native public-research presets, not owner capability or consent declarations."""
from datetime import datetime, timedelta, timezone
import re

PUBLIC_SOURCES = ('uk_tender', 'canada', 'ted', 'uk_contracts')
CPV_PREFIXES = ('72', '79')
CANADA_TITLE_TERMS = ('software', 'data processing', 'data entry', 'database',
    'information technology', 'digital', 'records management', 'digitization',
    'digitisation', 'document', 'transcription', 'spreadsheet', 'reporting',
    'data analysis', 'informatique', 'données', 'logiciel', 'numérisation',
    'gestion des dossiers', 'tableur', 'reconciliation', 'réconciliation', 'csv', 'json')


def starter_profile():
    """Fresh form defaults only; never persist or infer owner availability."""
    return dict(mode='genesis', budget='0', hours_per_week=0, naics=[],
                cpv=list(CPV_PREFIXES), keywords=['data processing', 'software'],
                sources=list(PUBLIC_SOURCES))


def _whole_utc(now):
    if type(now) is not datetime or now.utcoffset() is None:
        raise ValueError('aware discovery clock required')
    return now.astimezone(timezone.utc).replace(microsecond=0)


def starter_cpv(now, prefixes=()):
    now = _whole_utc(now)
    if (type(prefixes) not in (list, tuple) or len(prefixes) > 32
            or any(type(p) is not str or not re.fullmatch('[0-9]{2,8}', p) for p in prefixes)
            or len(set(prefixes)) != len(prefixes)):
        raise ValueError('invalid research CPV prefixes')
    choices = tuple(prefixes) or CPV_PREFIXES
    return choices[int(now.timestamp() // 3600) % len(choices)]


def fts_window(now):
    end = _whole_utc(now)
    days = {5: 1, 6: 2, 0: 3}.get(end.weekday(), 1)
    return end - timedelta(days=days), end


def cf_window(now):
    end = _whole_utc(now)
    if end.weekday() in (5, 6, 0):
        # Last completed Friday, including a Monday UTC launch.
        days = {5: 1, 6: 2, 0: 3}[end.weekday()]
        start = (end - timedelta(days=days)).replace(hour=0, minute=0, second=0)
        return start, start + timedelta(days=1)
    return end - timedelta(days=1), end


def canada_title_match(english, french):
    title = (english + ' ' + french).casefold()
    return any(term in title for term in CANADA_TITLE_TERMS)
