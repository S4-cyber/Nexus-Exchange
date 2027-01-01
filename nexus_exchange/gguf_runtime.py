"""Offline CPU worker for Nexus review checklists.

Requires an owner-controlled model store and trusted ancestors. A process
boundary, a time limit and artifact verification are not an OS sandbox.
"""

import hashlib
import os
import platform
import re
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Model:
    upstream: str
    revision: str
    filename: str
    size: int
    digest: str


MODELS = {
    "deepseek": Model(
        "DeepSeek-R1-Distill-Qwen-1.5B",
        "3cb4d15544a2a5e07439592b9a0965b6445fbd34",
        "deepseek-r1-15b-q4_k_m.gguf",
        1117321312,
        "f3bdf9cf31dee4b57ae4e455a1cb0d01b5c2c1b50d72d3112141c195506c2840",
    ),
    "gemma": Model(
        "gemma-4-E2B-it",
        "0314792d7f1f7e229411f620751375812bb9faf2",
        "gemma-4-e2b-q4_k_m.gguf",
        3106738272,
        "740185b21d22ceb83a11c3aa62ad5842ef32c70f6096d756bbee85a1e4ec34b8",
    ),
}
# llama.cpp b13842. The entire selected CPU dependency tree is pinned.
ENGINES = {
    "linux": ("llama-completion", "1868e30237c1cbb734a7580c37aad0c80becd3e7a890ed00925bd885890a7379"),
    "win32": ("llama-completion.exe", "7dca0bb9f2e301785f76e4f4f722a347c91d82c6c9f4e4c4be97674c1bc40551"),
}


# Pin both self-contained Windows executables together. The CLI installer can
# still use the separate, fully pinned upstream engine in an older store.
WINDOWS_BUNDLE = "ddab2f841e72fee912f7b0718650a4469ae6bea405a3bc732a42b3711c94e184"


def engine_verified(engine):
    digest = engine_digest(engine)
    if sys.platform == "win32" and engine.name == "engine-win32" and digest == WINDOWS_BUNDLE:
        return True
    return digest == ENGINES[sys.platform][1]


def avx2_available():
    """Use the OS check, which accounts for CPU state supported by the kernel."""
    if sys.platform != "win32":
        return False
    import ctypes

    query = ctypes.WinDLL("kernel32.dll").IsProcessorFeaturePresent
    return bool(query(40))  # PF_AVX2_INSTRUCTIONS_AVAILABLE


def worker_name(engine):
    if (sys.platform == "win32" and engine.name == "engine-win32"
            and (engine / "llama-avx2.exe").is_file() and avx2_available()):
        return "llama-avx2.exe"
    return ENGINES[sys.platform][0]


def bundled_store():
    """Resolve only from an installed executable or checkout, never from a client or cwd."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "Nexus-models"
    return Path(__file__).resolve().parents[2] / "Nexus-models"


def engine_directory(store):
    """The combined offline edition shares weights, with one pinned engine per OS."""
    if sys.platform == "win32" and (store / "engine-win32").exists():
        return store / "engine-win32"
    return store / "engine"


def plain(path, *, directory=False):
    info = path.lstat()
    if (
        (directory and not stat.S_ISDIR(info.st_mode))
        or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("unsafe store entry")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def engine_digest(engine):
    before = plain(engine, directory=True)
    inventory: list[str] = []
    size = 0
    for path in engine.iterdir():
        stamp = plain(path)
        size += stamp[2]
        if size > 64 * 1024**2 or len(inventory) >= 32 or not re.fullmatch(r"[a-zA-Z0-9_.-]+", path.name):
            raise ValueError("unexpected engine contents")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while block := stream.read(1024**2):
                digest.update(block)
        if stamp != plain(path):
            raise ValueError("engine changed")
        inventory.append(f"{path.name} {digest.hexdigest()}\n")
    if before != plain(engine, directory=True):
        raise ValueError("engine changed")
    return hashlib.sha256("".join(sorted(inventory)).encode()).hexdigest()


@contextmanager
def windows_lock(fd):
    """Nonblocking, exclusive byte zero. The CRT can lose the conflict errno."""
    if sys.platform != "win32":
        raise OSError("Windows lock unavailable")
    import ctypes
    import msvcrt

    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    # Preserve the full HANDLE on x64. The remaining DWORDs are offset and length.
    region = (ctypes.c_void_p(msvcrt.get_osfhandle(fd)), 0, 0, 1, 0)
    if not kernel.LockFile(*region):
        error = ctypes.get_last_error()
        if error == 33:  # ERROR_LOCK_VIOLATION
            raise BlockingIOError("review busy")
        raise ctypes.WinError(error)
    try:
        yield
    finally:
        if not kernel.UnlockFile(*region):
            raise ctypes.WinError(ctypes.get_last_error())


@contextmanager
def exclusive(root):
    """Lock shared by both apps. The OS releases it after a crash."""
    plain(root, directory=True)
    path = root / ".review.lock"
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags, 0o600), "r+b") as handle:
        plain(path)
        if sys.platform == "win32":
            with windows_lock(handle.fileno()):
                yield
            return
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def halt_state(halt_check):
    """Distinguish a trusted False from unknown state and a failed callback."""
    try:
        return halt_check()
    except Exception as exc:
        raise PermissionError("halt state unavailable") from exc


def stopped(root, halt_check):
    try:
        if halt_state(halt_check) is not False:
            return True
        try:
            (root / "STOP").lstat()
        except FileNotFoundError:
            return False
    except OSError:
        return True
    return True


def available_memory():
    if sys.platform == "win32":
        import ctypes

        # MEMORYSTATUSEX has two DWORDs followed by eight-byte counters.
        info = (ctypes.c_ulonglong * 8)()
        info[0] = ctypes.sizeof(info)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
            raise OSError("memory information unavailable")
        return int(info[2])
    fields = Path("/proc/meminfo").read_text(encoding="ascii").splitlines()
    values = {row.split()[0]: int(row.split()[1]) for row in fields}
    free = values.get("MemAvailable:", 0) * 1024
    group = Path("/sys/fs/cgroup")
    try:
        limit = (group / "memory.max").read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return free
    if limit != "max":
        current = int((group / "memory.current").read_text(encoding="ascii"))
        counters = dict(
            row.split() for row in (group / "memory.stat").read_text(encoding="ascii").splitlines()
        )
        free = min(free, int(limit) - current + int(counters.get("inactive_file", 0)))
    return free


def command(engine, weight, model, text, labels):
    if (
        model not in MODELS
        or not 0 < len(text.encode()) <= 4096
        or "\0" in text
        or "ABSTAIN" not in labels
        or not 2 <= len(labels) <= 24
        or any(not re.fullmatch("[A-Z][A-Z_]{0,39}", label) for label in labels)
    ):
        raise ValueError("invalid classifier input")
    prompt = (
        "<｜User｜>" + text + "<｜Assistant｜><think>\n\n</think>\n\n"
        if model == "deepseek"
        else "<|turn>user\n" + text + "<turn|>\n<|turn>model\n"
    )
    grammar = "root ::= " + " | ".join(f'"{label}"' for label in labels)
    args = [
        str(engine / worker_name(engine)),
        "--offline",
        "-m",
        str(weight),
        "--device",
        "none",
        "--no-repack",
        "--fit",
        "off",
        "-c",
        "2048",
        "-t",
        "2",
        "-tb",
        "2",
        "-b",
        "128",
        "-ub",
        "64",
        "-n",
        "24",
        "--temp",
        "0",
        "--seed",
        "42",
        "--no-display-prompt",
        "--no-warmup",
        "--no-context-shift",
        "--no-escape",
        "--no-conversation",
        "--color",
        "off",
        "--simple-io",
        "--grammar",
        grammar,
        "-p",
        prompt,
    ]
    env = {"OMP_NUM_THREADS": "2", "LANG": "C.UTF-8"}
    if sys.platform == "win32":
        env["SystemRoot"] = os.environ["SystemRoot"]
    return args, env


MAX_REPLY = 128
START_RESERVE = 2304 * 1024**2
RUN_RESERVE = 1024**3


def require_memory(minimum):
    if available_memory() < minimum:
        raise MemoryError("insufficient headroom")


def decode(raw, labels):
    # Require completion, not a prefix that happened to hit the token cap.
    if len(raw) > MAX_REPLY:
        raise ValueError("oversized response")
    match = re.fullmatch(rb"([A-Z_]+) \[end of text\](?:\r?\n){3}", raw)
    if not match or match[1].decode("ascii") not in labels:
        raise ValueError("invalid response")
    return match[1].decode("ascii")


def _read_ready(stream, limit):
    """Read only pending bytes from our sole, unbuffered pipe reader.

    None means the writer is still open but has no bytes. An empty read
    means EOF. Windows Python 3.10 lacks nonblocking pipe descriptors.
    """
    if sys.platform != "win32":
        os.set_blocking(stream.fileno(), False)
        return stream.read(limit)

    import ctypes
    import msvcrt

    api = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
    pending = ctypes.c_ulong()
    if not api.PeekNamedPipe(handle, None, 0, None, ctypes.byref(pending), None):
        error = ctypes.get_last_error()
        if error == 109:  # ERROR_BROKEN_PIPE after the last writer closes
            return b""
        raise ctypes.WinError(error)
    return stream.read(min(pending.value, limit)) if pending.value else None


@contextmanager
def _launch(args, env, engine, ready):
    if sys.platform == "win32":
        from . import gguf_windows

        with gguf_windows.spawn(args[0], subprocess.list2cmdline(args), env, engine, ready) as child:
            yield child
        return
    yield subprocess.Popen(
        args,
        cwd=engine,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        bufsize=0,
        stderr=subprocess.DEVNULL,
    )


def run_worker(args, env, engine, halt_check, *, seconds=90):
    end = time.monotonic() + seconds

    def before_resume():
        if halt_state(halt_check) is not False:
            raise PermissionError("review stopped")
        require_memory(RUN_RESERVE)
        if time.monotonic() >= end:
            raise TimeoutError("review timed out")

    with _launch(args, env, engine, before_resume) as child:
        return _collect(child, halt_check, end)


def _collect(child, halt_check, end):
    try:
        output = bytearray()
        eof = False
        while True:
            if halt_state(halt_check) is not False:
                raise PermissionError("review stopped")
            remaining = end - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("review timed out")
            if child.returncode:
                raise RuntimeError("local engine failed")
            require_memory(RUN_RESERVE)
            if child.returncode is None:
                try:
                    child.wait(timeout=min(0.2, remaining))
                except (subprocess.TimeoutExpired, TimeoutError):
                    pass
                else:
                    # A stop, memory drop or timeout can race a successful exit.
                    continue
            # Never buffer all stdout. One byte over the cap is enough to
            # reject a noisy child, even when it keeps the pipe open.
            while not eof:
                chunk = _read_ready(child.stdout, MAX_REPLY + 1 - len(output))
                if chunk is None:
                    break
                if not chunk:
                    eof = True
                    break
                output.extend(chunk)
                if len(output) > MAX_REPLY:
                    raise ValueError("oversized response")
            if child.returncode is not None:
                if not eof:
                    raise ValueError("worker output still open")
                return bytes(output)
    finally:
        if child.returncode is None:
            child.kill()
            child.wait()
        if child.stdout is not None:
            child.stdout.close()


def classify(store, model, text, labels, *, approved, halt_check, inspect_weights):
    """Run one bounded, pinned CPU process. No fallback service or retries."""
    if approved is not True or model not in MODELS or not store:
        raise PermissionError("opt-in required")
    root = Path(store).absolute()

    def halted():
        return stopped(root, halt_check)

    if halted():
        raise PermissionError("review stopped")
    if sys.platform not in ENGINES or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise OSError("unsupported platform")
    spec = MODELS[model]
    weight, engine = root / "weights" / spec.filename, engine_directory(root)
    args, env = command(engine, weight, model, text, labels)
    with exclusive(root):
        require_memory(spec.size + START_RESERVE)
        before = plain(weight)
        inspect_weights(weight.parent, spec, halted)
        if not engine_verified(engine) or before != plain(weight):
            raise ValueError("artifact integrity failure")
        # Checking several GiB of weights can take seconds. The initial
        # headroom estimate no longer describes the machine at launch.
        require_memory(spec.size + START_RESERVE)
        if halted():
            raise PermissionError("review stopped")
        raw = run_worker(args, env, engine, halted)
        if halted() or before != plain(weight):
            raise PermissionError("review invalidated")
        return decode(raw, labels)
