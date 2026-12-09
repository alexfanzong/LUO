"""Transport-independent LUO v2 contribution accounting vocabulary."""

from enum import StrEnum


class ContributionKind(StrEnum):
    """Value attributed to a contribution during verification."""

    DISCOVERY = "Discovery"
    EVIDENCE_UPGRADE = "Evidence Upgrade"
    CONFIRMATION = "Confirmation"
