"""Explicit local Atlas receipt recall; no source reads or commercial authority."""
from datetime import datetime, timezone
import re

from .opportunity_archive import OpportunityArchive
from .organization_memory import recall_compiled_claims


def review_claim_receipt(*, compiled_archive_path, opportunity_key, manifest_sha256,
                         approved=None, halt_check, clock=None):
    """Recall a single exact receipt using a fresh, read-only archive snapshot."""
    def check():
        if approved is not True or halt_check() is not False:
            raise PermissionError("ORGANIZATION_MEMORY_CONSENT_REQUIRED_OR_HALTED")
    check()
    if compiled_archive_path is None:
        raise ValueError("COMPILED_ARCHIVE_REQUIRED")
    for digest in (opportunity_key, manifest_sha256):
        if type(digest) is not str or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("INVALID_ORGANIZATION_DIGEST")
    now = datetime.now(timezone.utc) if clock is None else clock()
    check()
    with OpportunityArchive.open_read_only(compiled_archive_path) as archive:
        check()
        result = recall_compiled_claims(archive=archive, opportunity_key=opportunity_key,
            manifest_sha256=manifest_sha256, now=now, approved=True, halted=False)
    check()
    return result


def claim_receipt_text(receipt):
    if receipt is None:
        return "Receipt unavailable (missing, expired or superseded). No claims recalled."
    lines = ["HISTORICAL STORED CLAIMS ONLY — NO INDEPENDENT VERIFICATION OR AUTHORITY",
             "Opportunity key: " + receipt.opportunity_key,
             "Manifest SHA-256: " + receipt.manifest_sha256,
             "Saved observation SHA-256: " + receipt.observation_sha256,
             "Captured UTC: " + receipt.captured_at.isoformat(),
             "Identity, capacity and commercial suitability require independent evidence.", ""]
    lines.extend(role + " / " + scheme + " / " + key for key, scheme, role in receipt.claims)
    return "\n".join(lines)
