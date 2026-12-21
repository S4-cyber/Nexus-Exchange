# Exchange development and local reasoning

## What changed

Scout details show the first evidence check. Archive exports include the ordered `research_queue` with the reasons behind each step. An award remains contractor research only. A closed tender stays on hold. A stale or conflicting notice needs a new source observation before cost modeling. Eligibility, licensing, owner approval and every original hold still apply.

## Reproduce a change

Use a disposable checkout with no real data. From its root, try these commands.

```sh
python -m tools.find_tests notice deadline
python -m tools.dev_checks --focus test_canada_search
python -m tools.dev_checks --focus test_research_queue
python -m tools.reasoning_eval
```

A deadline change should include a missing time zone, boundary time and a conflicting amendment. Confirm the revised lead keeps its source identity, original holds and audit evidence. Run the [full review](../AGENTS.md) before acceptance. The Windows preview still needs the packaged GUI, recovery and Genesis tests.

## Run parallel checks from a clean Git checkout

Use a separate, activated development environment with Python 3.11 or 3.12. Start with two workers on a laptop. Raise the count only when there is spare memory and CPU. The plan command checks the Windows worker count without running the suite.

```sh
git status --short --branch
git diff --check
python -m pip install "pytest>=8,<10" "pytest-split==0.11.0"
python -m tools.parallel_checks --workers 4 --plan
python -m tools.parallel_checks --workers 2
```

[pytest-split](https://github.com/jerry-git/pytest-split) 0.11.0 (MIT) assigns the timed units with `least_duration`. The wrapper checks each assignment against the native scheduler and rejects missing, extra, empty, repeated or moved units. Untimed cases keep the existing stable fallback. All workers must finish successfully. Exchange keeps each unittest module on one worker. It preserves imported test instances with repeated IDs and existing class and module fixtures. The standard-library discovery path stays authoritative. Plain pytest discovery can differ.

The pull request feedback job uses the Linux Python 3.12 lock in `tools/split.txt`. Keep the adapter and lock together when updating the plugin. The release workflow consumes the same placement hints without requiring the plugin. Local checks never substitute for Windows validation or review.

### Refresh the hints

Start from a complete green [Windows run](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50337043008). Use the 15 slowest module records per worker. Round module seconds to tenths and update `SLOW_MODULES` in `tools/dev_checks.py` with integer tenths. Retain earlier estimates below the reporting cutoff. Treat these incomplete timings as relative weights. Compare the slowest worker and total pass, skip and failure counts across complete runs before attributing a speed change to the schedule. Never commit raw duration caches or test arguments.

## Next product checks

1. Collect separately labeled, owned test cases for CanadaBuys, TED, SAM, UK notices and historical awards. Include duplicates, missing lots, amended notices and an award that mentions a future tender. Require zero historical awards promoted to current solicitations.
2. Compare supplier-name candidates with [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) in a separate worker. Measure mistaken matches against known identifiers. Never join records based on similarity alone.
3. Let the Operator draft a local checklist only after notice version, requirements, license evidence, capacity and cash constraints have been checked. Test one expired license and one changed notice. Both must invalidate the draft. Preserve the [protected knowledge plan](LOCAL_OPERATOR_INTELLIGENCE.md) and separate execution review. No automated outreach, bids, commitments or payments.

## Find tests quickly

The finder indexes file and test names in memory using [SQLite FTS5](https://sqlite.org/fts5.html). It uses a word match fallback on builds without FTS5. Enter two or three words from the code. It prints up to five suggested commands. Try fewer words if no file matches all terms. It never imports test code, stores an index or runs a suggested command. Search can miss indirect dependencies.

## Measure a model before trusting it

The default benchmark tests twelve fixed synthetic decisions against independently specified expected labels. No network or model is needed. For a local comparison use [Ollama](https://github.com/ollama/ollama/releases/tag/v0.40.23) with cloud features disabled, bound to loopback. The following explicit downloads require disk and bandwidth. Skip any already installed tag with the correct digest.

```sh
ollama pull qwen3:4b
python -m tools.reasoning_eval --ollama qwen3:4b
ollama pull qwen3:14b
python -m tools.reasoning_eval --ollama qwen3:14b
```

- [4B](https://ollama.com/library/qwen3:4b) is about 2.5 GB. [14B](https://ollama.com/library/qwen3:14b) is about 9.3 GB. Allow additional working memory. A 4 GB graphics card needs CPU or system memory for the larger model. Measure on the target machine before choosing a default.
- Exact manifest pins are in [the evaluator](../tools/reasoning_eval.py). It checks the local inventory before and after each request and accepts one [structured label](https://docs.ollama.com/capabilities/structured-outputs). Do not replace pins just to pass a check. A local server can misreport its identity. A new tag or protocol needs a separate review.
- Compare `model_correct`, abstentions, individual mistakes, cold first request and total milliseconds on the same hardware. Seed and temperature are fixed. Timing includes inventory calls. Completed runs can have wrong answers. A malformed reply or failed pin stops evaluation. Only the tool sees predictions. No model chooses commands, files or application actions.
- These cases are public development examples. Retain new, unseen test cases for independent acceptance. Compare the same hardware and runtime, include conflicting evidence and review every missed hold before expanding model use.

## Free compute and coding tools

The [comparison workflow](../.github/workflows/local-reasoning.yml) runs only for selected changes on same-repository public pull requests. It uses two temporary [standard GitHub runners](https://docs.github.com/en/billing/concepts/product-billing/github-actions), read-only checkout, a SHA-256 checked MIT-licensed Ollama build and independently pinned Qwen3 manifests. Each job pulls one local model, checks the downloaded manifest and prints scores. The jobs retain no model cache or benchmark artifacts. No paid API, persistent cloud machine or [metered Codespace](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces) is needed. The application has no new dependency.

Optional coding experiment for a separate, disposable development environment with [Aider](https://aider.chat/docs/llms/ollama.html) installed and configured for local Ollama only. Use an isolated profile without credentials or automatic cloud fallback. Start with one small public test file, no repository map, and [ask mode](https://aider.chat/docs/usage/modes.html).

```sh
aider --model ollama_chat/qwen3:4b --chat-mode ask --map-tokens 0 --no-auto-commits --no-analytics --no-check-update tests/test_research_queue.py
```

Ask for a missing boundary test, the exact input, and the outcome that should remain blocked. Review proposed code before applying it. Require a failing test before the fix and run the full suite after it. Measure accepted tests and review time before trying [Qwen3 Coder 30B](https://ollama.com/library/qwen3-coder:30b), a roughly 19 GB download. Neither Aider nor the coding model is installed by these workflows.

See [boundary tests and the optional coding model](BOUNDARY_LAB.md) for reproducible synthetic cases, solver checks and interpretation.

See [source history checks](SOURCE_REPLAY.md) for the independent SQL replay and offline fixtures.
