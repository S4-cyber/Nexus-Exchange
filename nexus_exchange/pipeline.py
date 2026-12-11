"""Offline screening composition; no network or commercial dispatch."""
from dataclasses import dataclass
from .governor import Action, decide
from .ocds_snapshots import select_snapshots
from .ocds_adapter import map_active_tender, TenderObservation
from .council_screen import screen, Screening

@dataclass(frozen=True, slots=True)
class Review:
    observation: TenderObservation
    screening: Screening
    # Optional source-asserted (contracting process, release ID), not authority.
    lineage: tuple[str, str] | None = None

def evaluate_snapshots(publisher, releases, source_url, retrieved_at, *, now, halted=None, include_lineage=False):
    """Fail closed on denied policy or invalid batch; return review candidates only."""
    for action in (Action.RESEARCH_LOCAL, Action.EVALUATE):
        decision = decide(action, halted=halted)
        if not decision.allowed:
            raise PermissionError(decision.reason)
    snapshots = select_snapshots(publisher, releases)
    reviews = []
    for release in snapshots:
        observation = map_active_tender(publisher, release, source_url, retrieved_at)
        lineage = (release["ocid"], release["id"]) if include_lineage else None
        reviews.append(Review(observation, screen(observation.opportunity, now=now), lineage))
    return tuple(reviews)
