# Local second opinion for Scout document checks

The checklist works offline with Python 3.10+ and no weights. Run commands
from this source checkout. The optional reviewer is a separate experiment.
It can highlight one existing task or abstain. Rules determine the order,
all holds stay in place and every result has `execution_authorized=false`.
Keep inference off for routine work. No desktop launch, background service,
account integration or cloud inference is involved.

## Generate a checklist

```sh
python -m tools.local_review --example --markdown
python -m tools.local_review --benchmark
```

Supply a JSON array of existing Scout hold identifiers. Raw notices, source
URLs, contracts and customer text are outside this interface. The Governor
must permit local research. An unknown or empty set cannot start inference.
Terminal award handling and the original deadline guidance stay in force.

```sh
echo '["MISSING_DEADLINE","MISSING_VALUE"]' | python -m tools.local_review --markdown
```

Without `--example` the tool reads a single UTF-8 JSON input from standard
input, capped at 64 KiB. Omit `--markdown` for JSON. Redirect the printable
checklist only to a private file you intend to create. Review a fresh input
after a change. The tool has no live connection to the application's stop state.

## Optional install

Use a private local directory outside both repositories. Both checkouts
can point to the same store on one machine. Choose one model initially.
The first command only lists the planned artifacts. The second downloads
public pinned files and license notices using HTTPS. It requires free space
for the weight plus at least 128 MiB and a filesystem supporting hard links.

```sh
python -m tools.install_review --model gemma --store ../Nexus-models
python -m tools.install_review --model gemma --store ../Nexus-models --download
```

The installer verifies SHA-256 and sizes, keeps existing matching files
and stops on a mismatch. Use a fresh owned directory for a damaged store.
The directory and all ancestors must be trustworthy. Runtime components
come from [llama.cpp b13842](https://github.com/ggml-org/llama.cpp/releases/tag/b13842)
under the MIT license. The two Q4_K_M text conversions come from Unsloth.

| Option | Pinned source and disk bytes | Original model |
| --- | --- | --- |
| `deepseek` | [1,117,321,312](https://huggingface.co/unsloth/DeepSeek-R1-Distill-Qwen-1.5B-GGUF/tree/3cb4d15544a2a5e07439592b9a0965b6445fbd34) | [DeepSeek R1 Distill Qwen 1.5B](https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B), MIT and Qwen base terms |
| `gemma` | [3,106,738,272](https://huggingface.co/unsloth/gemma-4-E2B-it-GGUF/tree/0314792d7f1f7e229411f620751375812bb9faf2) | [Google Gemma 4 E2B IT](https://huggingface.co/google/gemma-4-E2B-it), Apache 2.0 |

The installer accepts `--model both`. Inference always uses one model.
Linux x86-64 was exercised. The Windows x64 archive projection was
verified on Linux. Native Windows inference and packaged use still need
separate review. No GPU build, projector, speculative model, server or
RPC backend is installed.

## Run only when local research is permitted and unhalted

```sh
python -m tools.local_review --example --model gemma --store ../Nexus-models --confirm-unhalted --markdown
python -m tools.local_review --benchmark --model gemma --store ../Nexus-models --confirm-unhalted
```

Replace `--example` with standard input for owner work. Only fixed reason
codes and app-defined choices reach the worker. They can be visible in the
local process list. The benchmark instead uses the existing 12 fictional
first-check cases in `tools/reasoning_eval.py` with their original labels.
These are two different tasks. Small synthetic scores do not establish
production reliability. The grammar permits only one label and excludes
free-form reasoning. Existing Ollama and advisory contracts stay separate.

The review command requires explicit opt-in. Create an empty file named
`STOP` in the store to prevent another review or interrupt active inference.
Clear that file only after a human has resolved the stop. File verification
checks the stop between reads. Blocking OS calls can delay cancellation.
During inference the parent checks every 200 ms and enforces a 90-second
worker deadline. An invalid, unavailable or blocked review leaves the
checklist intact and exits with code 2. An abstention is a valid response.
The benchmark stops on worker or verification failure.

One advisory job holds the store lock across both apps. The worker uses
CPU memory mapping, no weight repacking, two threads, a 2,048-token context,
128/64 token batches and at most 24 generated tokens. It exits after each
check. Startup verifies the selected weight with `nexus_exchange/model_pack.py` and pins
the entire CPU engine directory. The estimate requires available memory
of at least the weight size plus 2,304 MiB. OS and container limits can
change. This check is a conservative estimate. The child runs as the same
user, with a restricted environment. The tool cannot isolate a hostile
filesystem or replace OS sandboxing.

## Maintenance

Keep `tools/gguf_runtime.py` and `tools/install_review.py` byte-identical
across both projects when changing pins. Keep app-specific inspection,
policy and task projection in `tools/local_review.py`. Rerun both offline
test suites before any rollout. Never add weights, downloaded engines or
private checklists to version control.
