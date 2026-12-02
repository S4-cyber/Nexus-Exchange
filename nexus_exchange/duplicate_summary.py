"""Aggregate exact non-key duplicate counts over already validated local rows.

No record identifiers, field values, grouping hashes, edits or deduplication.
The caller must validate bounded rows and a non-key column before use.
"""
from collections import Counter
from itertools import groupby

METRICS = ("distinct_groups", "duplicate_groups", "duplicate_rows",
           "largest_group", "redundant_rows", "total_rows")
COLUMNS = ("metric", "value")


def duplicate_metrics(rows, key_index, check):
    groups = Counter()
    for row in rows.values():
        check()
        groups[row[:key_index] + row[key_index + 1:]] += 1
    counts = list(groups.values())
    numbers = (len(counts), sum(n > 1 for n in counts),
               sum(n for n in counts if n > 1), max(counts),
               len(rows) - len(counts), len(rows))
    check()
    return {metric: (metric, str(number)) for metric, number in zip(METRICS, numbers)}


def verify_duplicate_metrics(rows, key_index, output, check):
    # Separate sorted grouping pass: do not reuse the producer's Counter.
    signatures = []
    for row in rows.values():
        check()
        signatures.append(tuple(value for i, value in enumerate(row) if i != key_index))
    check()
    distinct = duplicates = duplicate_rows = largest = redundant = total = 0
    for _, members in groupby(sorted(signatures)):
        check()
        size = sum(1 for _ in members)
        distinct += 1
        total += size
        redundant += size - 1
        largest = max(largest, size)
        if size > 1:
            duplicates += 1
            duplicate_rows += size
    numbers = (distinct, duplicates, duplicate_rows, largest, redundant, total)
    check()
    return output == {metric: (metric, str(number)) for metric, number in zip(METRICS, numbers)}
