"""Opt-in exact extracted preview layout check; no execution or mutation."""
import stat


def _reparse(info):
    return bool(getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def check_exact_layout(path, expected):
    """Reject extra, missing, case-mismatched and nonregular entries.

    The caller supplies a fixed trusted set of filenames. This is a snapshot
    check, not an atomic filesystem lock or protection after verification.
    """
    try:
        root = path.lstat()
        if not stat.S_ISDIR(root.st_mode) or _reparse(root):
            raise ValueError("preview directory layout invalid")
        remaining = set(expected)
        for entry in path.iterdir():
            if entry.name not in remaining:
                raise ValueError("preview directory layout contains unexpected entries")
            info = entry.lstat()
            if not stat.S_ISREG(info.st_mode) or _reparse(info):
                raise ValueError("preview directory layout requires regular files")
            remaining.remove(entry.name)
        if remaining:
            raise ValueError("preview directory layout missing required files")
    except OSError:
        raise ValueError("preview directory layout unavailable") from None
