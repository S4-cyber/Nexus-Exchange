"""Read-only exact local archive check for a retained licensing candidate.

A match is local historical consistency only, not issuer authentication,
current source availability, qualification verification or permission.
"""
from datetime import datetime

from .licensing import validate
from .licensing_scout import _open_archive, project_history


def audit_retained(current, identifier, path, *, now, halt_check):
    """Check one retained identity outside the bounded global display queue."""
    def guard():
        if not callable(halt_check) or halt_check() is not False:
            raise PermissionError('Scout licensing audit paused.')

    def require(ok):
        if not ok:
            raise ValueError('Invalid exact Scout licensing audit.')

    guard()
    validate(current)
    require(type(now) is datetime and now.utcoffset() is not None)
    matches = [r for r in current['opportunities'] if r['id'] == identifier and 'scout' in r]
    require(type(identifier) is str and len(matches) == 1)
    retained = matches[0]
    binding = retained['scout']
    require(datetime.fromisoformat(binding['retrieved_at']) <= now)
    with _open_archive(path) as store:
        report = store.browse(now=now, source=binding['source'], lead_key=binding['key'],
                              limit=1, halted=False)
    guard()
    view = project_history(report)
    require(report.get('source_filter') == binding['source'] and
            datetime.fromisoformat(view['evaluated_at']) == now and
            view['archive_matched'] == view['returned'] and view['returned'] <= 1 and
            view['incomplete'] is False and view['excluded_historical_awards'] == 0)
    result = dict(status='ARCHIVE_NOT_FOUND', evaluated_at=view['evaluated_at'],
                  retained_observation_sha256=binding['observation_sha256'],
                  latest_observation_sha256=None, latest_retrieved_at=None,
                  blockers=['HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED'],
                  execution_eligible=False, external_authority=False)
    if view['returned']:
        row = view['candidates'][0]
        require(row['source'] == binding['source'] and row['key'] == binding['key'] and
                datetime.fromisoformat(row['retrieved_at']) <= now)
        same = (all(row[k] == v for k, v in binding.items()) and
                row['title'] == retained['title'] and row['source_url'] == retained['source'])
        result.update(status='ARCHIVE_MATCH' if same else 'ARCHIVE_CHANGED',
                      latest_observation_sha256=row['observation_sha256'],
                      latest_retrieved_at=row['retrieved_at'], blockers=row['blockers'])
    guard()
    return result
