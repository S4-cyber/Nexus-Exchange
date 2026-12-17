# Faster Exchange checks

From a development checkout, use an isolated worktree per task. For example,
run `git worktree add --detach ../exchange-check HEAD` to try a change in a
second directory without moving the current checkout.

## Local loop

Use `python -m tools.dev_checks --focus test_genesis_diagnostic` to run one
area. The filter is a case-sensitive substring of unittest IDs. A filter
that matches nothing fails. This is advisory feedback only.
For the full suite use `python -m unittest discover -s tests -v`.
The usual desktop and security checks in AGENTS.md remain required.

To reproduce a Windows failure in group 2, run
`python -m tools.dev_checks --shard 2 --count 4`. Each worker checks the
packaging inputs, discovers the entire suite and runs its own modules in
discovery order. An import failure blocks the run. Module and class fixtures
stay together. Re-exported TestCase classes may yield identical names and
their distinct discovery occurrences are preserved.

## Pull request and preview checks

A separate standard Linux job checks changed Python files with the
SHA-256-pinned MIT-licensed Ruff 0.17.8 executable in runner temporary
storage. It never rewrites files. Inspect its file annotations first.
No local installation, service account, paid API or runtime package is needed.

Four Windows jobs must all pass before the preview job runs. The existing
source and packaged desktop, recovery, Genesis and archive verification
steps still run. Neither a passing subset nor a hosted preview supplies
ordinary-owner acceptance. The Python 3.10 and 3.13 jobs still run all tests.

The slow-module table uses approximate gaps between test log timestamps in
[Windows run 50096223171](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50096223171).
Every worker uses the same table. Long modules go to the least loaded slot.
Unknown modules are assigned by name hash and always participate. Review
the slowest module timings after several Windows runs before updating the
tenths-of-a-second estimates. Compare the longest parallel job plus build
time against an equivalent single-worker run, including setup time.

See [development search and local model comparison](FREE_DEVELOPMENT.md) for the focused test finder and synthetic decision checks.
