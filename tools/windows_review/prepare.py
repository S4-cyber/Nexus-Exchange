"""Reproduce the native review runtime on a clean Ubuntu x64 build host.

Run with Python 3.12+. No package managers or executable downloads are
needed on the Windows review computer. The runner fetches test weights
separately. Only the two pinned local executables enter the CPU directory.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ENGINE = {
    "llama-completion.exe": "937ac2af94f8778edae4ef8e33ca2ecb82391d9c90ece42bab010e4f4a0f1774",
    "llama-avx2.exe": "e82d029324b767538de65e75c90dde9315ffdcb4f2fcedd6407fc99b94f6e7b6",
}
SYSTEM = {"kernel32.dll", "msvcrt.dll", "ws2_32.dll", "advapi32.dll"}


def fetch(dest, url, expected):
    if not url.startswith("https://"):
        raise ValueError("HTTPS required")
    subprocess.run(
        ["curl", "-fsSL", "--proto", "=https", "--max-time", "240", "--retry", "2",
         "--output", str(dest), url], check=True,
    )
    if hashlib.sha256(dest.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Unverified build input {dest.name}")


def toolchain(tmp, assets):
    for key, (url, digest) in assets.items():
        path = tmp / key
        fetch(path, url, digest)
        if key.endswith(".deb"):
            subprocess.run(["dpkg-deb", "-x", path, tmp / "devroot"], check=True)
        elif key == "llama.tar.gz":
            with tarfile.open(path) as archive:
                archive.extractall(tmp, filter="data")
        elif key == "cmake.whl":
            with zipfile.ZipFile(path) as wheel:
                wheel.extractall(tmp / "build-tools")
            for program in (tmp / "build-tools/cmake/data/bin").iterdir():
                program.chmod(0o755)
        elif key == "ninja.whl":
            ninja = tmp / "build-tools/bin/ninja"
            ninja.parent.mkdir(exist_ok=True, parents=True)
            with zipfile.ZipFile(path) as wheel:
                name, = (n for n in wheel.namelist() if n.endswith("/ninja"))
                ninja.write_bytes(wheel.read(name))
            ninja.chmod(0o755)
        else:
            raise ValueError(key)
    for name in ("gcc", "g++"):
        link = tmp / "devroot/usr/bin" / ("x86_64-w64-mingw32-" + name)
        link.symlink_to(link.name + "-posix")


def compile_cpu(tmp, destination):
    (tmp / "engine-win32").mkdir()
    subprocess.run(["bash", SCRIPTS / "compile.sh"], cwd=tmp, check=True)
    target = destination / "Nexus-models/engine-win32"
    target.mkdir(parents=True)
    for name, expected in ENGINE.items():
        binary = tmp / "engine-win32" / name
        data = subprocess.check_output(["objdump", "-p", binary], text=True)
        imports = {item.lower() for item in re.findall(r"DLL Name: (\S+)", data)}
        if imports != SYSTEM or "pei-x86-64" not in data:
            raise ValueError(f"Unexpected native dependencies for {name}")
        if hashlib.sha256(binary.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unreviewed CPU worker {name}")
        shutil.copyfile(binary, target / name)
    notices = destination / "licenses"
    notices.mkdir()
    source = tmp / "llama.cpp-b13842"
    shutil.copyfile(source / "LICENSE", notices / "llama.cpp.txt")
    shutil.copyfile(source / "licenses/LICENSE-jsonhpp", notices / "jsonhpp.txt")
    for name in ("mingw-w64-common", "gcc-mingw-w64-base"):
        shutil.copyfile(tmp / "devroot/usr/share/doc" / name / "copyright", notices / (name + ".txt"))


def runtime(tmp, destination, assets):
    root = destination / "runtime-win"
    for name, (url, digest) in assets.items():
        path = tmp / name
        fetch(path, url, digest)
        if name.endswith(".whl"):
            with zipfile.ZipFile(path) as wheel:
                if any(".data/" in key or key.endswith(".pth") for key in wheel.namelist()):
                    raise ValueError(f"Unexpected installation layout in {name}")
                wheel.extractall(root / "Lib/site-packages")
        elif name == "python.tar.gz":
            with tarfile.open(path) as archive:
                for member in archive:
                    relative = Path(member.name).relative_to("python")
                    if (".." in relative.parts or not member.isfile()
                            or relative.parts[0] in ("include", "libs", "Scripts")
                            or relative.parts[:2] in (("Lib", "site-packages"), ("Lib", "ensurepip"))):
                        continue
                    target = root / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    content = archive.extractfile(member)
                    if content is None:
                        raise ValueError("Missing runtime file")
                    with content, target.open("xb") as stream:
                        shutil.copyfileobj(content, stream)
        else:
            raise ValueError(name)


def build(output):
    assets = json.loads((SCRIPTS / "assets.json").read_text(encoding="utf-8"))
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(prefix="nexus-win-") as scratch:
        tmp = Path(scratch)
        runtime(tmp, output, assets["windows"])
        toolchain(tmp, assets["build"])
        compile_cpu(tmp, output)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
