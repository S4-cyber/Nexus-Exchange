# Understanding a source tile

Hover, focus or select a source on Home. The existing tile count measures retained findings. The additional history summarizes up to ten settled source stages, one per saved run and source. The current status and latest detail remain visible. A run that needs attention can reflect a local storage check before a network request, a retrieval issue or an unsaved result. A finished run can still return zero results.

Pending and active stages do not count as settled. The newest retained state wins before selecting the ten most recent settled rows. A skipped, stopped or completed stage ends an attention streak. The displayed last finish only covers this window. History disappears when the activity projection is unavailable. No provider call, quota consumption, retry, search expansion, eligibility change or new storage is involved. This is a retained sample and cannot measure provider uptime.

## Development

Run `python -m unittest discover -s tests -p 'test_source*.py'`. The desktop test checks that hover information refreshes and old details disappear. The independent replay partitions synthetic history by source, keeps the newest row per run, filters settled stages and ranks them in SQL. It checks seven fields against the desktop code for each nonempty source window.

For deeper coverage diagnostics, prefer versioned structured counts supplied directly by each adapter. Never infer historical yield by parsing human-readable messages or treating retained findings as the results of the last request.

## Reproduce the independent check

The [free-resources topic](https://github.com/topics/free-resources) led to the [data engineering guide](https://github.com/Ralpberry-Labs/how-to-learn-data-engineering) (README blob `f61a9f3446a2959d681ffd0306c773c5ecb6aa63`). It recommends local DuckDB and testing data quality and deduplication. [Developer testing resources](https://github.com/Sujon-Ahmed/free-developer-resources) (README blob `4bc0ec5bbb0742d82a127a867e2e94fe0fdb41f9`) also point to pytest and Playwright. The application and SQL checks were written for this repository. No code or prompts were copied from the catalogs.

In a temporary CPython 3.12 environment on Linux x86-64, run the following from the repository root.

```sh
python -m pip install --no-deps --only-binary=:all: --require-hashes -r tools/source-replay-linux.txt
python -B -m tools.source_replay
```

The tool uses [DuckDB 2.0.1](https://pypi.org/project/duckdb/2.0.1/) (MIT) as a development dependency. The lock pins one Linux wheel. The in-memory connection disables external access and disk spill. It sees only generated rows, accepts no SQL or paths from a caller and never opens application data. Seed 20261218 produces 25,328 rows. The job prints counts only. A mismatch exits with an error identifying a reproducible batch. The comparison checks agreement between implementations on those fixtures. It cannot guarantee correctness on real feeds.

The workflow runs on selected same-repository public pull requests using standard GitHub runners with read-only checkout. Changing visibility, host type or package version requires a fresh cost and dependency review. No paid API, hosted database or model account is needed.
