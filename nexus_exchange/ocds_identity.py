"""Offline OCDS release identity; no network or action authority."""
import hashlib
import json
from .scout import _text

def release_identity(publisher, release):
    if type(release) is not dict:
        raise ValueError("invalid release")
    parts=[publisher,release.get("ocid"),release.get("id")]
    # Validate the original identity before hashing; a digest can otherwise
    # conceal malformed source text that never reaches Scout normalization.
    # Do not trim identifiers or change existing valid digests.
    if any(_text(part, 256) != part for part in parts):
        raise ValueError("noncanonical identity")
    if "#" in parts[2]:
        raise ValueError("invalid release id")
    return hashlib.sha256(json.dumps(parts,ensure_ascii=True,separators=(",",":")).encode()).hexdigest()
