"""Curated offline revenue-research lanes, not opportunities or permission grants."""
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ResearchSource:
    source_id: str
    documentation: str
    jurisdiction: str
    lane: str
    economic_kind: str
    capital_required: str
    priority: int
    access_mode: str
    limitation: str
    runtime_enabled: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    terms_verified: bool = field(default=False, init=False)


# Capital classification refers only to a hypothetical research service, not
# fulfilling a procurement contract. Costs, eligibility and terms are unverified.
_SOURCES = (
    ResearchSource('erate', 'https://www.usac.org/e-rate/resources/tools/', 'US',
                   'service', 'potential_service_revenue', 'no', 5, 'public_metadata_review',
                   'Form 470 demand research; procurement independence and privacy review required.'),
    ResearchSource('cal_eprocure', 'https://caleprocure.ca.gov/', 'US-CA',
                   'service', 'potential_service_revenue', 'no', 5, 'public_metadata_review',
                   'Research deliverables only; actual bids and performance need separate qualification.'),
    ResearchSource('ramp_la', 'https://www.rampla.org/', 'US-CA',
                   'service', 'potential_service_revenue', 'no', 5, 'public_metadata_review',
                   'Research deliverables only; verify portal access and current notices.'),
    ResearchSource('treasury_direct', 'https://www.treasurydirect.gov/', 'US',
                   'treasury', 'investment_return', 'yes', 3, 'public_metadata_review',
                   'Public instrument information only; no accounts, investment or payment actions.'),
    ResearchSource('treasury_auctions', 'https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/', 'US',
                   'treasury', 'investment_return', 'yes', 3, 'public_metadata_review',
                   'Auction observations are not earned revenue or executable investment instructions.'),
    ResearchSource('sec_ng_dividends', 'https://marketdevelopment.sec.gov.ng/e-dividends', 'NG',
                   'asset_recovery', 'owner_asset_recovery', 'unknown', 3, 'owner_manual_only',
                   'Shareholder and registrar verification; no name harvesting or claim automation.'),
    ResearchSource('sec_us_distributions', 'https://www.sec.gov/enforcement-litigation/distributions-harmed-investors', 'US',
                   'asset_recovery', 'owner_asset_recovery', 'unknown', 3, 'owner_manual_only',
                   'Case-specific eligibility; no assumption of dividend or fee entitlement.'),
    ResearchSource('ca_unclaimed', 'https://claimit.ca.gov/', 'US-CA',
                   'asset_recovery', 'owner_asset_recovery', 'unknown', 3, 'owner_manual_only',
                   'Free direct claims; commercial investigators require separate legal review.'),
    ResearchSource('fdic_unclaimed', 'https://closedbanks.fdic.gov/funds/', 'US',
                   'asset_recovery', 'owner_asset_recovery', 'unknown', 2, 'owner_manual_only',
                   'Verify actual ownership and failed-bank program eligibility.'),
    ResearchSource('court_unclaimed', 'https://ucf.uscourts.gov/', 'US',
                   'asset_recovery', 'owner_asset_recovery', 'unknown', 2, 'owner_manual_only',
                   'Manual authorized lookup only; no restricted access or challenge bypass.'),
)


def planning_sources(*, lane=None, zero_capital_service_only=False):
    """Rank fixed research candidates; no network, private inputs or authority.

    Zero-capital means no assumed asset purchase for a research deliverable,
    not a promise of zero expenses, customer demand or a viable contract.
    """
    if lane is not None and (type(lane) is not str or lane not in ('service', 'treasury', 'asset_recovery')):
        raise ValueError('invalid research lane')
    if type(zero_capital_service_only) is not bool:
        raise ValueError('invalid research filter')
    return tuple(sorted((r for r in _SOURCES
                         if (lane is None or r.lane == lane)
                         and (not zero_capital_service_only or
                              (r.economic_kind == 'potential_service_revenue' and r.capital_required == 'no'))),
                        key=lambda r: (-r.priority, r.source_id)))
