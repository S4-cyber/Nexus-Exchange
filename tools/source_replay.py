"""Check retained source tiles independently using synthetic records and SQL window functions."""
import json
from random import Random

from nexus_exchange.source_dashboard import source_history

LABELS = {"ted": "EU TED", "canada": "CanadaBuys", "sam": "SAM.gov"}
SEED = 20261218
FIELDS = ("total", "completed", "attention", "skipped", "stopped", "attention_streak", "last_completed")

# The newest state wins before filtering settled stages. A fresh active state
# must not expose an older terminal row under the same run key.
QUERY = """
WITH raw AS (
    SELECT unnest(?) AS batch, unnest(?) AS source_id, unnest(?) AS slot, unnest(?) AS state,
           unnest(?) AS pos, unnest(?) AS stamp
), newest AS (
    SELECT * FROM raw
    QUALIFY row_number() OVER (PARTITION BY batch, source_id, slot ORDER BY pos) = 1
), ranked AS (
    SELECT *, row_number() OVER (PARTITION BY batch, source_id ORDER BY pos) AS recency
    FROM newest WHERE state IN ('Completed', 'Needs attention', 'Skipped', 'Stopped')
)
SELECT batch, source_id, count(*), count(*) FILTER (state = 'Completed'),
       count(*) FILTER (state = 'Needs attention'), count(*) FILTER (state = 'Skipped'),
       count(*) FILTER (state = 'Stopped'),
       coalesce(min(recency) FILTER (state <> 'Needs attention') - 1, count(*)),
       arg_min(stamp, pos) FILTER (state = 'Completed')
FROM ranked WHERE recency <= 10 GROUP BY batch, source_id ORDER BY batch, source_id
"""


def histories():
    rng = Random(SEED)
    for batch in range(512):
        rows = []
        for pos in range(1 + batch % 100):
            source = rng.choice(tuple(LABELS))
            state = rng.choice(("Pending", "Engaged", "Completed", "Needs attention", "Skipped", "Stopped"))
            slot = rng.randrange(30)
            stamp = f"2026-12-18T12:{(99-pos)//60:02d}:{(99-pos)%60:02d}+00:00"
            row = (f"{slot:032x}/{source}", state, LABELS[source], "", stamp)
            rows.append((row, (batch, source, slot, state, pos, stamp)))
        yield batch, rows


def compare(db):
    actual, records = {}, []
    for batch, rows in histories():
        report = source_history([r for r, _ in rows], LABELS)
        for source, values in report.items():
            actual[batch, source] = tuple(values[field] for field in FIELDS)
        records.extend(item for _, item in rows)
    expected = {(b, s): tuple(values) for b, s, *values in db.execute(QUERY, list(zip(*records))).fetchall()}
    if not actual or actual.keys() != expected.keys():
        raise AssertionError("missing or unexpected source windows")
    for key, values in actual.items():
        if values != expected[key]:
            raise AssertionError(f"batch/source {key} seed {SEED}: {values} vs {expected[key]}")
    return dict(seed=SEED, windows=len(actual), records=len(records), checks_per_window=len(FIELDS),
                repeated_attention=sum(v[5] >= 2 for v in actual.values()), execution_authorized=False)


def main():
    import duckdb
    if duckdb.__version__ != "2.0.1":
        raise SystemExit("Use the DuckDB version in tools/source-replay-linux.txt")
    config = dict(enable_external_access=False, threads=1, memory_limit="128MB", max_temp_directory_size="0B")
    with duckdb.connect(":memory:", config=config) as db:
        print(json.dumps(compare(db), sort_keys=True))


if __name__ == "__main__":
    main()
