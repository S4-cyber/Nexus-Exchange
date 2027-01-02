"""Bind the Windows cross-app rehearsal to the reviewed package manifest.

Only run in a disposable staging directory. The expected hashes below
cover sorted UTF-8 lines from SHA256SUMS.txt, with LF line endings.
"""
import hashlib
from pathlib import Path
import sys

OPERATIVE = "550d04199677ed2ae5b09206f4b457a2b51edad8"
EXCHANGE = "3af2ecf46d7cfad976fbde4fddc1abaf197b7c11"
PINS = {
    "Nexus-Operative": (1552, "f77ff7027841803f01a3dd346265be3f142059de6380f619ec87d19fd5a8e909"),
    "Nexus-Exchange": (931, "081fdca2ace6b2d7afd8d891e9b87bd9f7a1fe9010b105a499ffede4ccfb2d34"),
    "runtime-win": (2920, "609768573f0ee9e11db4a98fe1d71c97d46ab9035dd56233a48fba47cc728e81"),
    "cmd": (7, "1040e0d7e1c39977b1401d0f2a9071ff6fe4100401066c67d70156a63444b0d5"),
    "Nexus-models": (7, "bbc29b1b002f24d1e3bfbeab249dba2e8b2ca231e9491d7a539a3685dce63881"),
}


def verify(group, entries):
    count, expected = PINS[group]
    payload = "".join(digest+"  "+name+"\n" for name,digest in sorted(entries))
    if len(entries) != count or hashlib.sha256(payload.encode()).hexdigest() != expected:
        raise ValueError("Package content changed in "+group)
    print("Verified", count, "files in", group)


def main(folder, mode):
    if mode not in {"apps", "weights"}:
        raise ValueError("Choose apps or weights")
    groups = ["Nexus-models"] if mode == "weights" else list(PINS)[:-1]
    for group in groups:
        paths = folder.glob("*.cmd") if group == "cmd" else (folder/group).rglob("*")
        rows = []
        for path in paths:
            if path.is_symlink():
                raise ValueError("Unexpected link")
            if path.is_dir() or path == folder / "Nexus-models/.review.lock":
                continue
            with path.open("rb") as stream:
                hasher = hashlib.sha256()
                while block := stream.read(1024**2):
                    hasher.update(block)
                digest = hasher.hexdigest()
            rows.append((path.relative_to(folder).as_posix(),digest))
        verify(group,rows)
    if mode == "apps":
        info = folder / "REVISIONS.txt"
        if info.read_text(encoding="ascii").split() != ["Nexus-Exchange", EXCHANGE]:
            raise ValueError("Unexpected runtime artifact")
        info.write_text(f"Nexus-Operative   {OPERATIVE}\nNexus-Exchange   {EXCHANGE}\n", encoding="ascii")
        print("Paired Operative", OPERATIVE)
        print("Paired Exchange", EXCHANGE)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(strict=True), sys.argv[2])
