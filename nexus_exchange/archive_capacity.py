"""Read-only capacity observations, not a write permit or retention policy."""


def archive_capacity(connection, *, row_limit, batch_limit):
    """Read a bounded count from the durable archive in the caller's snapshot."""
    if (type(row_limit) is not int or not 1 <= row_limit <= 1_000_000
            or type(batch_limit) is not int or not 1 <= batch_limit <= row_limit):
        raise ValueError('invalid archive capacity limits')
    count = connection.execute('''SELECT COUNT(*) FROM (
        SELECT 1 FROM main.observations_v1 LIMIT ?)''', (row_limit + 1,)).fetchone()[0]
    remaining = max(0, row_limit - count)
    if count > row_limit:
        state = 'OVER_LIMIT'
    elif count == row_limit:
        state = 'FULL'
    elif remaining < batch_limit:
        state = 'NEAR_LIMIT'
    else:
        state = 'AVAILABLE'
    return dict(observations_at_least=count, count_exact=count <= row_limit,
                row_limit=row_limit, remaining=remaining, max_batch=batch_limit, state=state)


def capacity_message(report):
    """Format an internally generated snapshot; no raw observation content."""
    count = str(report['observations_at_least'])
    if not report['count_exact']:
        count = 'at least ' + count
    message = (f"Archive capacity: {count} / {report['row_limit']} observations; "
               f"{report['remaining']} remaining.")
    if report['state'] in ('FULL', 'OVER_LIMIT'):
        message += ' Capacity review required; no automatic deletion.'
    elif report['state'] == 'NEAR_LIMIT':
        message += ' Less than one maximum batch remains; plan retention review.'
    return message
