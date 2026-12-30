"""Lexical Windows component checks shared by storage and portable exports."""
import re


def reserved_component(name: str) -> bool:
    """Apply the same device and stream rules on Python 3.10 through 3.13."""
    stem = name.partition(".")[0].rstrip(" ").upper()
    return (not name or name.endswith((".", " "))
            or any(ord(c) < 32 or c in '<>:"|?*/\\' for c in name)
            or stem in ("CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$")
            or re.fullmatch(r"(COM|LPT)[1-9\u00b9\u00b2\u00b3]", stem) is not None)
