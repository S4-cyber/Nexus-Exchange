"""Fixed public-search vocabulary; never free text or authorization.

Keep previously issued phrases readable when extending this catalogue.
The first phrase is the legacy default, the second is an explicit alternative.
"""
from datetime import datetime, timedelta, timezone
import re
import unicodedata

_PHRASES = {
    'csv_preserve_and_standardize_v2': ('csv sorting', 'csv standardization'),
    'json_string_records_to_csv_v1': ('json to csv', 'json records to csv'),
    'csv_column_quality_profile_v1': ('csv quality report', 'csv completeness report'),
    'csv_key_reconciliation_v1': ('csv reconciliation', 'compare two csv files'),
    'csv_exact_duplicate_summary_v1': ('csv duplicate summary', 'csv duplicate report'),
}


def phrases_for(capability_id):
    if type(capability_id) is not str or capability_id not in _PHRASES:
        raise ValueError('Unknown discovery capability.')
    return _PHRASES[capability_id]


def choose_phrase(capability_id, alternate=None):
    primary, alternative = phrases_for(capability_id)
    if alternate is None:
        return primary
    if type(alternate) is not str or alternate != alternative:
        raise ValueError('Unsupported alternate search phrase.')
    return alternative


def valid_historical_phrase(capability_id, phrase):
    return (type(capability_id) is str and type(phrase) is str
            and phrase in _PHRASES.get(capability_id, ()))


PUBLIC_SOURCES = ('uk_tender', 'canada', 'ted', 'uk_contracts')
CPV_PREFIXES = ('72', '79')
CANADA_TITLE_TERMS = ('software', 'data processing', 'data entry', 'database',
    'information technology', 'digital', 'records management', 'digitization',
    'digitisation', 'document', 'transcription', 'spreadsheet', 'reporting',
    'data analysis', 'informatique', 'données', 'logiciel', 'numérisation',
    'gestion des dossiers', 'tableur', 'reconciliation', 'réconciliation', 'csv', 'json',
    'data management', 'data conversion', 'data quality', 'data migration',
    'information management', 'information systems', 'it services', 'technical support',
    'administrative support', 'business intelligence', 'analytics', 'archiving',
    'scanning', 'record keeping', 'gestion documentaire', 'traitement de données',
    'saisie de données', 'services numériques', 'soutien administratif',
    'systèmes d information', 'archivage', 'analyse de données')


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


def _search_words(value):
    folded = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(char for char in folded if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", plain))


_CANADA_NORMAL_TERMS = tuple(dict.fromkeys(_search_words(term) for term in CANADA_TITLE_TERMS))


def canada_title_match(english, french):
    return any(term in title for title in (_search_words(english), _search_words(french))
               for term in _CANADA_NORMAL_TERMS)


def ted_starter_scope(now, prefixes=()):
    """Rotate bounded date bands as well as CPV; revisit older active notices."""
    now = _whole_utc(now)
    prefix = starter_cpv(now, prefixes)
    choices = tuple(prefixes) or CPV_PREFIXES
    bands = ((0, 6), (7, 13), (14, 20), (21, 30), (31, 60))
    recent, older = bands[(int(now.timestamp() // 3600) // len(choices)) % len(bands)]
    return prefix, now.date() - timedelta(days=older), now.date() - timedelta(days=recent)


SAM_TITLE_TERMS = ('data processing', 'software', 'information technology', 'records',
                   'document', 'digitization', 'administrative support', 'professional services')


def sam_starter_scope(now, keywords=()):
    """Rotate a single broad title/type pair; saved keywords override defaults."""
    now = _whole_utc(now)
    if (type(keywords) not in (list, tuple) or len(keywords) > 24
            or any(type(word) is not str or not re.fullmatch('[a-z0-9][a-z0-9 -]{1,47}', word)
                   or word != word.strip() for word in keywords)
            or len(set(keywords)) != len(keywords)):
        raise ValueError('invalid research title keywords')
    terms = tuple(keywords) or SAM_TITLE_TERMS
    slot = int(now.timestamp() // 3600) % (2 * len(terms))
    end = now.date()
    return end - timedelta(days=30), end, terms[slot // 2], ('k', 'o')[slot % 2]
