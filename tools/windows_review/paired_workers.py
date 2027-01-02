"""Use both review applications with a single, trusted offline store.

Run with Python 3.12 from the release environment. Supply the directory
containing Nexus-Exchange, Nexus-Operative and Nexus-models. Close both
apps first. No private review state is opened. No download or restart.
"""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep


def components(folder, name):
    sys.path.insert(0, str(folder / ("Nexus-" + name)))
    if name == "Exchange":
        from nexus_exchange import gguf_runtime, local_review
    else:
        from nexus import gguf_runtime, local_review
    assert gguf_runtime.bundled_store() == folder / "Nexus-models"
    return gguf_runtime, local_review


def check(application, store, model, halt, expected):
    sample = application.example()
    original = application.review(sample)
    card = application.review(sample, model=model, store=store, approved=True, halt_check=halt)
    assert card["status"] == expected, card["status"]
    assert card["highlight"] is None and card["execution_authorized"] is False
    assert card["tasks"] == original["tasks"]
    assert sample == application.example()


def owner(folder, name, model, markers):
    runtime, review = components(folder, name)
    real_launch = runtime._launch
    observed = []

    @contextmanager
    def record_launch(*args, **kwargs):
        # Signal only after real worker admission. Keep the production
        # supervisor, store lock, stop polls and cleanup in the test.
        with real_launch(*args, **kwargs) as child:
            observed.append(child)
            (markers / "running").touch(exist_ok=False)
            yield child

    runtime._launch = record_launch
    try:
        check(review, runtime.bundled_store(), model, (markers / "cancel").exists, "blocked")
    finally:
        runtime._launch = real_launch
    child, = observed
    assert child.returncode is not None and child.stdout.closed


def exercise(folder, name, model, rival, other):
    runtime, review = components(folder, rival)
    store = runtime.bundled_store()
    with TemporaryDirectory(prefix="nexus-pair-") as tmp:
        markers = Path(tmp)
        command = [sys.executable, "-I", "-B", str(Path(__file__).resolve()), str(folder),
                   "--owner", name, "--model", model, "--markers", tmp]
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "LANG", "TEMP", "TMP", "TMPDIR")
               if k in os.environ}
        with subprocess.Popen(command, cwd=tmp, env=env, stdin=subprocess.DEVNULL) as process:
            try:
                deadline = monotonic() + 115
                while not (markers / "running").exists():
                    if process.poll() is not None or monotonic() >= deadline:
                        raise RuntimeError("No active reviewer")
                    sleep(.01)
                check(review, store, other, lambda: False, "busy")
            finally:
                start = monotonic()
                (markers / "cancel").touch()
                process.wait(timeout=15)
            assert process.returncode == 0
            with runtime.exclusive(store):
                elapsed = monotonic() - start
    return dict(owner=name, running=model, contender=rival, refused=other, result="busy",
                cleanup_seconds=round(elapsed, 3), slot_reacquired=True,
                worker_reaped=True, checklists_preserved=True, execution_authorized=False)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--owner", choices=["Exchange", "Operative"], help=argparse.SUPPRESS)
    parser.add_argument("--model", choices=["deepseek", "gemma"], help=argparse.SUPPRESS)
    parser.add_argument("--markers", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = args.folder.resolve(strict=True)
    if args.owner:
        owner(root, args.owner, args.model, args.markers)
    else:
        print(json.dumps([exercise(root, "Operative", "deepseek", "Exchange", "gemma"),
                          exercise(root, "Exchange", "gemma", "Operative", "deepseek")], indent=2))
