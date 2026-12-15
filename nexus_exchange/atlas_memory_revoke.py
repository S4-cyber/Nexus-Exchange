"""Explicit owner-confirmed logical removal of a local Atlas claim receipt."""
import re

from .governor import Action, decide
from .organization_memory_write import open_existing_archive, revoke_exact


def revoke_selected_receipt(*, compiled_archive_path, opportunity_key, manifest_sha256,
                            approved=None, halt_check):
    """Remove one exact receipt in the existing trusted application archive.

    The caller must own the local runtime and provide fresh confirmation and
    halt/busy state. Consent is not derived from a document or agent. The
    transaction checks permission again before mutation and commit. No secure
    erasure, source access, archive creation or commercial authority.
    """
    def check():
        if approved is not True or not decide(Action.RESEARCH_LOCAL, halted=halt_check()).allowed:
            raise PermissionError('ORGANIZATION_MEMORY_CONSENT_REQUIRED_OR_HALTED')

    check()
    if compiled_archive_path is None:
        raise ValueError('COMPILED_ARCHIVE_REQUIRED')
    for digest in (opportunity_key, manifest_sha256):
        if type(digest) is not str or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('INVALID_ORGANIZATION_DIGEST')
    check()
    with open_existing_archive(compiled_archive_path) as db:
        # Do not report a new denial after an already committed deletion.
        return revoke_exact(db, opportunity_key, manifest_sha256, check_active=check)
