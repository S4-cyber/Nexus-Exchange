"""Explicit local receipt preview and confirmed, pin-bound retention."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256

from .deliverable_files import read_selected_csv
from .digital_deliverable import JSON_SOURCE
from .governor import Action, decide
from .ocds_parties import inspect_archived_organization_batch
from .opportunity_archive import OpportunityArchive
from .organization_memory import _digest, _encode_claims, retain_compiled_claims
from .organization_memory_write import open_existing_archive


@dataclass(frozen=True, slots=True)
class ReceiptPreview:
    """Minimal immutable projection for a trusted local confirmation surface."""
    opportunity_key: str
    manifest_sha256: str
    observation_sha256: str
    claims: tuple[tuple[str, str, str], ...]
    independently_verified: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)

    def __post_init__(self):
        for digest in (self.opportunity_key, self.manifest_sha256, self.observation_sha256):
            _digest(digest)
        _encode_claims(self.claims)
        if self.claims != tuple(sorted(self.claims, key=lambda c: (c[2], c[0]))):
            raise ValueError('NONCANONICAL_ORGANIZATION_PREVIEW')


def _active(halt_check):
    if not decide(Action.RESEARCH_LOCAL, halted=halt_check()).allowed:
        raise PermissionError('ORGANIZATION_MEMORY_CONSENT_REQUIRED_OR_HALTED')


def _read(path, halt_check):
    _active(halt_check)
    raw = read_selected_csv(path, halted=False, halt_check=halt_check, source_format=JSON_SOURCE)
    _active(halt_check)
    return raw


def preview_selected_receipts(path, *, compiled_archive_path, halt_check, clock=None):
    """Read and match all selected compiled observations; never persist claims."""
    _active(halt_check)
    if compiled_archive_path is None:
        raise ValueError('COMPILED_ARCHIVE_REQUIRED')
    raw = _read(path, halt_check)
    now = datetime.now(timezone.utc) if clock is None else clock()
    _active(halt_check)
    with OpportunityArchive.open_read_only(compiled_archive_path) as archive:
        _active(halt_check)
        rows = inspect_archived_organization_batch(raw, archive=archive, now=now, halted=False)
        _active(halt_check)
        previews = tuple(ReceiptPreview(row.opportunity_key, row.manifest_sha256,
            row.archive_observation_sha256, tuple((c.organization_key, c.scheme, c.role) for c in row.claims))
            for row in rows)
    if not previews or len({p.opportunity_key for p in previews}) != len(previews):
        raise ValueError('INVALID_ORGANIZATION_PREVIEW_SCOPE')
    if any(p.manifest_sha256 != sha256(raw).hexdigest() for p in previews):
        raise ValueError('ORGANIZATION_RETENTION_PREVIEW_CHANGED')
    _active(halt_check)
    return previews


def retain_selected_receipt(path, *, compiled_archive_path, preview, approved=None,
                            halt_check, clock=None):
    """Retain one reviewed receipt; fresh bytes and observation pins must match.

    The trusted caller supplies explicit confirmation and the live halt/busy
    predicate. No path or raw document is stored, no archive is created or
    migrated, and the confirmation grants no external commercial authority.
    """
    if approved is not True:
        raise PermissionError('ORGANIZATION_MEMORY_CONSENT_REQUIRED_OR_HALTED')
    _active(halt_check)
    if type(preview) is not ReceiptPreview or compiled_archive_path is None:
        raise ValueError('INVALID_ORGANIZATION_RETENTION_SCOPE')
    raw = _read(path, halt_check)
    if sha256(raw).hexdigest() != preview.manifest_sha256:
        raise ValueError('ORGANIZATION_RETENTION_PREVIEW_CHANGED')
    now = datetime.now(timezone.utc) if clock is None else clock()
    _active(halt_check)
    with open_existing_archive(compiled_archive_path) as db:
        _active(halt_check)
        # Adopt the existing connection without invoking schema-creating __init__.
        # The opener owns the connection and closes it even on rollback/errors.
        archive = OpportunityArchive.__new__(OpportunityArchive)
        archive.db = db
        return retain_compiled_claims(raw, opportunity_key=preview.opportunity_key,
            archive=archive, now=now, approved=approved, halted=False,
            expected_manifest_sha256=preview.manifest_sha256,
            expected_observation_sha256=preview.observation_sha256, halt_check=halt_check)
