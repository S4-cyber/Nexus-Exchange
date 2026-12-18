"""Suggest focused checks from local test names. Never import or execute matching files."""
import argparse
from contextlib import closing
from pathlib import Path
import re
import sqlite3


def terms(s):
    return re.findall("[a-z0-9]+", s.lower())


def find(folder, query):
    if len(query) > 160 or not terms(query):
        raise ValueError("enter a short topic with letters or digits")
    words = list(dict.fromkeys(terms(query)))
    index = []
    for path in sorted(folder.glob("test_*.py")):
        if path.is_symlink() or not path.is_file() or not re.fullmatch(r"test_[A-Za-z0-9_]+", path.stem):
            continue
        # Only index likely test names. Do not run collection, store fixtures or expose test bodies.
        data = path.read_text(encoding="utf-8")
        tests = re.findall(r"(?m)^[ \t]*(?:async +)?def +(test_[a-zA-Z0-9_]+)\(", data)
        index.append((path.stem, " ".join(terms(path.stem)), " ".join(terms(" ".join(tests)))))
    with closing(sqlite3.connect(":memory:")) as db:
        try:
            db.execute("CREATE VIRTUAL TABLE cases USING fts5(module UNINDEXED, title, names)")
        except sqlite3.OperationalError as exc:
            if "no such module: fts5" not in str(exc):
                raise
            matches = [(sum(w in title.split() for w in words), name)
                       for name, title, names in index if set(words) <= set((title+" "+names).split())]
            return [name for _, name in sorted(matches, key=lambda m: (-m[0], m[1]))[:5]]
        db.executemany("INSERT INTO cases VALUES(?,?,?)", index)
        expression = " AND ".join(f'"{w}"' for w in words)
        return [row[0] for row in db.execute(
            "SELECT module FROM cases WHERE cases MATCH ? ORDER BY bm25(cases,0,8,1), module LIMIT 5",
            (expression,))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("topic", nargs="+")
    args = parser.parse_args()
    try:
        matches = find(Path(__file__).resolve().parents[1] / "tests", " ".join(args.topic))
    except ValueError as exc:
        parser.error(str(exc))
    if not matches:
        parser.error("no matching modules, try fewer words")
    print("Suggested checks only. Run full regression before acceptance.")
    for module in matches:
        print(f"python -m tools.dev_checks --focus {module}")


if __name__ == "__main__":
    main()
