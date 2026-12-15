"""Summarize historical qualification proposals for local research only."""


def summarize_proposals(opportunities, active):
    """Consume validated registry rows and current exact owner-review matches.

    Counts are candidate/entity scopes, not distinct market opportunities,
    verified requirements, forecasts or execution permissions. This projection
    neither promotes proposals nor persists credential coverage.
    """
    by_lead = {}
    counts = {}
    for row in opportunities:
        if 'scout' not in row or 'declaration' not in row:
            continue
        keys = sorted((req['category'], req['jurisdiction'], req['qualification'])
                      for req in row['declaration']['requirements'])
        uncovered = [key for key in keys if (row['entity'], key) not in active]
        by_lead[row['id']] = dict(proposed_requirements=keys, proposed_uncovered=uncovered)
        missing = set(uncovered)
        for key in keys:
            total, gaps = counts.get(key, (0, 0))
            counts[key] = (total + 1, gaps + int(key in missing))
    groups = [dict(requirement=key, proposed_scopes=total, uncovered_scopes=gaps)
              for key, (total, gaps) in counts.items()]
    groups.sort(key=lambda item: (-item['uncovered_scopes'], -item['proposed_scopes'], item['requirement']))
    return dict(categories=sorted({key[0] for key in counts}), by_lead=by_lead, groups=groups)
