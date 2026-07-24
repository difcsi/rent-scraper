from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Listing:
    source: str
    url: str
    listing_id: str | None = None
    address: str | None = None
    price_pcm: int | None = None
    beds: int | None = None
    available_from: date | None = None
    deposit: int | None = None  # GBP
    furnish_type: str | None = None
    council_tax: str | None = None
    key_features: tuple[str, ...] = ()
    description: str | None = None


@dataclass(frozen=True)
class RankedListing:
    """A listing paired with an optional AI rating against the user's criteria.

    ``score`` is 1–10 (higher is a better match) and ``reflection`` is a short
    three-sentence review explaining it. Both are ``None`` when ranking is
    disabled, so the same digest path serves ranked and unranked runs alike.
    """

    listing: Listing
    score: int | None = None
    reflection: str | None = None
