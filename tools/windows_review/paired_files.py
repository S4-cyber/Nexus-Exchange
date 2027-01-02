"""Bind the Windows cross-app rehearsal to the reviewed package manifest.

Only run in a disposable staging directory. The expected hashes below
cover sorted UTF-8 lines from SHA256SUMS.txt, with LF line endings.
"""
import hashlib
from pathlib import Path
import sys

OPERATIVE = "2ac60d44f5ef3584ab55c356737e05869542cd4e"
EXCHANGE = "2addea02d6801c283e9c42f79a3b57d3353e58c5"
PINS = {
    "Nexus-Operative": (1548, "a17d1855b9d99551dd0b55bed37ba979d6ff805a250cacc199f9fc110360557d"),
    "Nexus-Exchange": (930, "1679a7f27ed6024b7b32fa7310d747ba78ba0d168c2e6ee16a01eba57cda416a"),
    "runtime-win": (2920, "609768573f0ee9e11db4a98fe1d71c97d46ab9035dd56233a48fba47cc728e81"),
    "cmd": (6, "e409cc8666749128c921ad463964c1e091e879f50d52a0931c25bd4d8851dd71"),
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
