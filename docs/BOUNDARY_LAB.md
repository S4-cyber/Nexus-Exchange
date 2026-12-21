# Testing commercial scenarios at their limits

The Scout scenario evaluation now shows the smallest compensation in cents that would produce a strictly positive modeled net given the declared delivery probability, conditional payment probability and seven upfront cost categories. It shows the difference from the entered fee and the amount by which costs exceed the declared budget. These quantities describe one hypothetical USD scenario. Actual work, eligibility, profitability and owner approval remain unverified.

For example, $120 of costs, 80% delivery and 75% payment conditional on delivery give exactly zero modeled net at $200 compensation. The next cent reaches $200.01 and gives only $0.006 modeled net. If the budget is $100, the $20 upfront shortfall still applies. An unknown cost leaves the minimum unresolved. A zero probability makes a positive result unreachable. A price above the editor's limit is reported separately. A missing offered fee leaves the fee difference unknown.

Reproduce this with a disposable synthetic plan. In the scenario editor set materials to 120, the other six costs to zero, the two probabilities to 8000 and 7500, and compensation to 200. Save and evaluate it. Check the same plan again at 200.01. No ranking, approval or dispatch policy changes.

## Developer loop

Start with `python -m tools.find_tests cash feasibility` and `python -m tools.dev_checks --focus test_cash_feasibility`. The lab runs the real lead-bound calculator on temporary Python values under low decimal precision. Test-only constants give 60% joint payment probability and 21 hours per week. The independent integer checks compare costs and budget, three times the fee and five times costs, and hours and three times delivery days. All amounts in the generator are cents. It verifies that one cent below each calculated minimum fails the strict positive-net gate.

Next, broaden the cases to cover partial payments and time-dependent cost schedules if those assumptions enter the product. Keep those policies separate from historical award screening, supplier identity and licensing. Verify both sides of every new numeric limit before connecting the result to an Operator work product.

## Fast checks and independent generators

```sh
python -m tools.boundary_lab
python -m unittest discover -s tests -p test_boundary_lab.py
```

These commands run offline with the standard library. In a disposable Linux x86-64 environment using CPython 3.12, run the additional checks with the following commands. The lock pins the exact wheels used by CI.

```sh
python -m pip install --only-binary=:all: --require-hashes -r tools/boundary-linux.txt
python -m tools.boundary_lab --generated
```

[Hypothesis](https://hypothesis.readthedocs.io/en/latest/quickstart.html) exercises up to 400 generated examples, shrinking failures to simpler examples. [Z3](https://github.com/Z3Prover/z3) constructs cases meeting each side and exact equality of the named comparisons. Both feed the actual application functions. A missing solver case fails the workflow. The coverage score counts distinct below, equal and above outcomes across the specified comparisons. It measures neither line coverage nor all interactions. Preserve each confirmed defect as a focused regression before changing the code.

## Optional AI test design

The separate developer experiment uses [Qwen2.5 Coder 7B](https://ollama.com/library/qwen2.5-coder:7b) and [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs). The 4.7 GB download needs additional working memory. On a 4 GB GPU, expect system RAM and CPU use. To reproduce locally with a trusted loopback Ollama service and cloud features off, use the following commands. Skip the pull if already installed.

```sh
ollama pull qwen2.5-coder:7b
python -m tools.boundary_lab --coder
```

This tool sends a fixed public exercise. Only three small integer records can enter the tests. It cannot load user data or run generated code. A pinned model reports its own identity locally. Hosted runs also check the downloaded manifest and the Ollama binary archive. Changed tags or invalid results stop the experiment. Preserve the checks when upgrading. Review the missed outcomes in the report. A valid test input can still miss important conditions. Keep the independent solver and reference cases in place.

## Cost and scope

The additional jobs use [standard GitHub-hosted runners for public repositories](https://docs.github.com/en/billing/concepts/product-billing/github-actions), limited to relevant same-repository PRs with read-only checkout. There is no paid API, new running cloud machine, model cache, credential or production dependency. The developer tools live outside the application packages. The existing model advisory contracts and application authority are unchanged.
