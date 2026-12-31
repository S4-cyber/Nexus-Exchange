"""Plan a shared CPU store. Only --download permits explicit public artifact downloads."""

import argparse
import hashlib
import os
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from urllib.request import urlopen

from nexus_exchange import gguf_runtime as rt

ARCHIVES = {
    "linux": (
        "ubuntu-x64.tar.gz",
        24914138,
        "77d2cc20229571c4cbd219449eff19c3e3cd19bb414bff5e78327c066fbe22f4",
    ),
    "win32": (
        "win-cpu-x64.zip",
        27846331,
        "a6c9d4ab72451987e386e99ea1c44e8770eff8ae1593cbfd57e2b52ec0691a01",
    ),
}
NOTICES = {
    "Apache-2.0.txt": (
        "https://www.apache.org/licenses/LICENSE-2.0.txt",
        11358,
        "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
    ),
    "DeepSeek-MIT.txt": (
        "https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B/raw/ad9f0ae0864d7fbcd1cd905e3c6c5b069cc8b562/LICENSE",
        1064,
        "1c8f573e830ca9b3ebfeb7ace1823146e22b66f99ee223840e7637c9e745e1c7",
    ),
    "llama.cpp-MIT.txt": (
        "https://raw.githubusercontent.com/ggml-org/llama.cpp/b13842/LICENSE",
        1078,
        "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d",
    ),
}


def fetch(dest, url, size, pin):
    """Stream once. Publish only a complete pinned file, without replacing any existing path."""

    def consume(source, output=None):
        digest = hashlib.sha256()
        total = 0
        while block := source.read(1024**2):
            total += len(block)
            if total > size:
                raise ValueError("artifact too large")
            digest.update(block)
            if output:
                output.write(block)
        if total != size or digest.hexdigest() != pin:
            raise ValueError("artifact mismatch")

    try:
        rt.plain(dest)
    except FileNotFoundError:
        pass
    else:
        with dest.open("rb") as current:
            consume(current)
        return

    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        part = Path(tmp) / "download"
        with urlopen(url, timeout=90) as response, part.open("xb") as output:
            if response.status != 200 or not response.url.startswith("https://"):
                raise ValueError("unexpected transport")
            consume(response, output)
        os.link(part, dest)
    dest.chmod(0o400)


def selected(name, system):
    if system == "win32":
        if name in {
            "ggml-base.dll",
            "ggml.dll",
            "libomp.dll",
            "LICENSE-LLVM-OpenMP",
            "llama-common.dll",
            "llama-completion-impl.dll",
            "llama-completion.exe",
            "llama.dll",
            "mtmd.dll",
        } or re.fullmatch(r"ggml-cpu-[a-z0-9]+\.dll", name):
            return name
    else:
        if name in {"llama-completion", "libllama-completion-impl.so", "LICENSE"} or re.fullmatch(
            r"libggml-cpu-[a-z0-9]+\.so", name
        ):
            return name
        if re.fullmatch(r"lib(?:llama|llama-common|ggml|ggml-base|mtmd)\.so\.1\.[23]\.0", name):
            return name.rsplit(".", 2)[0]
    return None


def extract(archive, engine, system):
    """Project only the pinned release CPU files. Never extract paths, links, servers or RPC."""
    engine.mkdir(mode=0o700)
    if system == "win32":
        with zipfile.ZipFile(archive) as bundle:
            for entry in bundle.infolist():
                name = selected(entry.filename, system)
                if name:
                    with bundle.open(entry) as stream, (engine / name).open("xb") as file:
                        shutil.copyfileobj(stream, file)
    else:
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar:
                name = selected(Path(member.name).name, system)
                if name:
                    source = tar.extractfile(member) if member.isfile() else None
                    if source is None:
                        raise ValueError("unexpected archive entry")
                    with source, (engine / name).open("xb") as file:
                        shutil.copyfileobj(source, file)
    if rt.engine_digest(engine) != rt.ENGINES[system][1]:
        raise ValueError("unexpected runtime contents")
    if system == "linux":
        for path in engine.iterdir():
            path.chmod(0o500 if path.name == "llama-completion" else 0o400)


def install(root, specs):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    weights = root / "weights"
    engine = rt.engine_directory(root)
    with rt.exclusive(root):
        weights.mkdir(mode=0o700, exist_ok=True)
        rt.plain(weights, directory=True)
        if rt.stopped(root, lambda: False):
            raise PermissionError("store stopped")
        need = sum(spec.size for spec in specs if not (weights / spec.filename).exists())
        if shutil.disk_usage(root).free < need + 128 * 1024**2:
            raise OSError("insufficient storage")
        for name, notice in NOTICES.items():
            if name == "DeepSeek-MIT.txt" and rt.MODELS["deepseek"] not in specs:
                continue
            fetch(root / name, *notice)
        if engine.exists():
            if rt.engine_digest(engine) != rt.ENGINES[sys.platform][1]:
                raise ValueError("unexpected existing engine")
        else:
            suffix, size, pin = ARCHIVES[sys.platform]
            url = (
                "https://github.com/ggml-org/llama.cpp/releases/download/b13842/llama-b13842-bin-"
                + suffix
            )
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                archive = Path(tmp) / "archive"
                fetch(archive, url, size, pin)
                staged = Path(tmp) / "engine"
                extract(archive, staged, sys.platform)
                staged.rename(engine)
        for spec in specs:
            base = spec.upstream
            url = f"https://huggingface.co/unsloth/{base}-GGUF/resolve/{spec.revision}/{base}-Q4_K_M.gguf"
            fetch(weights / spec.filename, url, spec.size, spec.digest)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--model", choices=[*rt.MODELS, "both"], required=True)
    cli.add_argument("--store", type=Path, required=True)
    cli.add_argument("--download", action="store_true", help="Install and verify, with no inference")
    args = cli.parse_args()
    specs = list(rt.MODELS.values()) if args.model == "both" else [rt.MODELS[args.model]]
    for spec in specs:
        print(spec.filename, spec.size, "bytes", spec.digest)
    print("llama.cpp b13842 CPU only, plus license notices")
    if args.download:
        if sys.platform not in ARCHIVES or platform.machine().lower() not in {"amd64", "x86_64"}:
            cli.error("Requires Linux or Windows on x86-64.")
        try:
            install(args.store.absolute(), specs)
        except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
            raise SystemExit(
                f"Installation stopped ({type(exc).__name__}). Check free space, network, lock and pins."
            ) from None
        print("Verified. Models stay unloaded until an explicit review.")


if __name__ == "__main__":
    main()
