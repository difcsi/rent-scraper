"""Rate and rank listings against the user's criteria using the Claude API.

Each listing is scored 1–10 (higher is a better match) with a short
three-sentence reflection, then the batch is sorted best-first before emailing.
The traits the user cares about live in ``config.yaml`` under ``ranking.criteria``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

import anthropic

from models import Listing, RankedListing

DEFAULT_MODEL = "claude-opus-4-8"

_SYSTEM = (
    "You are a lettings assistant helping someone decide which rental listings "
    "are worth their time. You are given the traits they care about and the "
    "details of one listing. Rate how well the listing matches their "
    "requirements on a scale of 1 to 10 (10 = perfect match) and write a "
    "concise three-sentence reflection reviewing the property against those "
    "requirements. Be honest and specific; note both strengths and drawbacks. "
    'Respond with ONLY a JSON object of the form '
    '{"score": <integer 1-10>, "reflection": "<three sentences>"} and nothing else.'
)


def _listing_summary(lst: Listing) -> str:
    """Render the listing fields the model should reason about."""
    lines = [
        f"Address: {lst.address or 'Unknown'}",
        f"Price: £{lst.price_pcm:,} pcm" if lst.price_pcm else "Price: unknown",
        f"Bedrooms: {lst.beds}" if lst.beds is not None else "Bedrooms: unknown",
        (
            f"Available from: {lst.available_from}"
            if lst.available_from
            else "Available from: unknown"
        ),
    ]
    if lst.furnish_type:
        lines.append(f"Furnishing: {lst.furnish_type}")
    if lst.council_tax:
        lines.append(f"Council tax: {lst.council_tax}")
    if lst.deposit:
        lines.append(f"Deposit: £{lst.deposit:,}")
    if lst.key_features:
        lines.append("Key features: " + "; ".join(lst.key_features))
    if lst.description:
        lines.append("Description: " + lst.description)
    return "\n".join(lines)


def _parse_response(text: str) -> tuple[int, str]:
    """Pull ``score`` (clamped to 1–10) and ``reflection`` out of the model reply."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match is None:
        raise ValueError(f"no JSON object found in model response: {text!r}")
    data = json.loads(match.group(0))
    score = max(1, min(10, int(data["score"])))
    reflection = str(data["reflection"]).strip()
    return score, reflection


def score_listing(
    client: anthropic.Anthropic,
    listing: Listing,
    criteria: str,
    model: str = DEFAULT_MODEL,
) -> RankedListing:
    """Score a single listing against *criteria* via the Claude API."""
    prompt = (
        f"Traits the user is looking for:\n{criteria.strip()}\n\n"
        f"Listing details:\n{_listing_summary(listing)}"
    )
    response = client.messages.create(
        model=model,
        max_tokens=1024,
        system=_SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    text = ""
    for block in response.content:
        if block.type == "text":
            text = block.text
            break
    score, reflection = _parse_response(text)
    return RankedListing(listing=listing, score=score, reflection=reflection)


def rank_listings(
    client: anthropic.Anthropic,
    listings: list[Listing],
    criteria: str,
    *,
    model: str = DEFAULT_MODEL,
    on_scored: Callable[[int, int], None] | None = None,
) -> list[RankedListing]:
    """Score every listing and return them sorted by score, best first.

    A listing whose scoring fails is kept with a score of 0 so it sorts last
    rather than silently vanishing from the digest.
    """
    ranked: list[RankedListing] = []
    for i, lst in enumerate(listings, 1):
        try:
            ranked.append(score_listing(client, lst, criteria, model))
        except Exception as exc:  # noqa: BLE001 — never drop a listing over a bad score
            ranked.append(
                RankedListing(
                    listing=lst,
                    score=0,
                    reflection=f"Automatic rating failed ({exc}). Review this listing manually.",
                )
            )
        if on_scored is not None:
            on_scored(i, len(listings))
    ranked.sort(key=lambda r: r.score or 0, reverse=True)
    return ranked
