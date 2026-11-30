"""Fixed public-search vocabulary; never free text or authorization.

Keep previously issued phrases readable when extending this catalogue.
The first phrase is the legacy default, the second is an explicit alternative.
"""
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
