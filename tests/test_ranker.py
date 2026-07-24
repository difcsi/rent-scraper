from __future__ import annotations

from datetime import date
from typing import Any, cast

import anthropic
import pytest

import ranker
from models import Listing


def _listing(listing_id: str, price: int = 1800) -> Listing:
    return Listing(
        source="rightmove",
        url=f"https://rightmove.co.uk/{listing_id}",
        listing_id=listing_id,
        address=f"Flat {listing_id}, London",
        price_pcm=price,
        beds=1,
        available_from=date(2026, 9, 1),
        furnish_type="Furnished",
        key_features=("Balcony", "Near station"),
        description="A lovely bright flat.",
    )


# ── Fake Claude client ────────────────────────────────────────────────────────


class _FakeBlock:
    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text


class _FakeResponse:
    def __init__(self, text: str) -> None:
        self.content = [_FakeBlock(text)]


class _FakeMessages:
    """Returns a canned reply keyed by the listing id found in the prompt."""

    def __init__(self, replies: dict[str, str]) -> None:
        self.replies = replies
        self.calls = 0

    def create(self, **kwargs: Any) -> _FakeResponse:
        self.calls += 1
        prompt = kwargs["messages"][0]["content"]
        for key, reply in self.replies.items():
            if f"/{key}" in prompt or f"Flat {key}," in prompt:
                return _FakeResponse(reply)
        return _FakeResponse('{"score": 5, "reflection": "Default. Default. Default."}')


class _FakeClient:
    def __init__(self, replies: dict[str, str]) -> None:
        self.messages = _FakeMessages(replies)


def _client(replies: dict[str, str]) -> anthropic.Anthropic:
    return cast(anthropic.Anthropic, _FakeClient(replies))


# ── _parse_response ───────────────────────────────────────────────────────────


def test_parse_response_basic() -> None:
    score, reflection = ranker._parse_response('{"score": 8, "reflection": "Good. Bright. Close."}')
    assert score == 8
    assert reflection == "Good. Bright. Close."


def test_parse_response_clamps_high() -> None:
    score, _ = ranker._parse_response('{"score": 99, "reflection": "x"}')
    assert score == 10


def test_parse_response_clamps_low() -> None:
    score, _ = ranker._parse_response('{"score": 0, "reflection": "x"}')
    assert score == 1


def test_parse_response_ignores_surrounding_text() -> None:
    text = 'Here is my rating:\n{"score": 6, "reflection": "OK. Fine. Meh."}\nThanks!'
    score, reflection = ranker._parse_response(text)
    assert score == 6
    assert reflection == "OK. Fine. Meh."


def test_parse_response_no_json_raises() -> None:
    with pytest.raises(ValueError):
        ranker._parse_response("no json here")


# ── _listing_summary ──────────────────────────────────────────────────────────


def test_listing_summary_contains_fields() -> None:
    summary = ranker._listing_summary(_listing("1", price=2000))
    assert "Flat 1, London" in summary
    assert "£2,000 pcm" in summary
    assert "Balcony" in summary
    assert "A lovely bright flat." in summary


# ── score_listing ─────────────────────────────────────────────────────────────


def test_score_listing_returns_ranked() -> None:
    client = _client({"1": '{"score": 9, "reflection": "Great. Bright. Quiet."}'})
    ranked = ranker.score_listing(client, _listing("1"), "bright and quiet")
    assert ranked.score == 9
    assert ranked.reflection == "Great. Bright. Quiet."
    assert ranked.listing.listing_id == "1"


# ── rank_listings ─────────────────────────────────────────────────────────────


def test_rank_listings_sorts_descending() -> None:
    client = _client(
        {
            "1": '{"score": 3, "reflection": "Meh. Meh. Meh."}',
            "2": '{"score": 9, "reflection": "Top. Top. Top."}',
            "3": '{"score": 6, "reflection": "Mid. Mid. Mid."}',
        }
    )
    ranked = ranker.rank_listings(
        client, [_listing("1"), _listing("2"), _listing("3")], "criteria"
    )
    assert [r.score for r in ranked] == [9, 6, 3]
    assert [r.listing.listing_id for r in ranked] == ["2", "3", "1"]


def test_rank_listings_scores_every_listing() -> None:
    client = _client({"1": '{"score": 7, "reflection": "a. b. c."}'})
    fake = cast(Any, client)
    ranker.rank_listings(client, [_listing("1"), _listing("2")], "criteria")
    assert fake.messages.calls == 2


def test_rank_listings_bad_response_sorts_last() -> None:
    client = _client(
        {
            "1": "totally not json",
            "2": '{"score": 8, "reflection": "Good. Good. Good."}',
        }
    )
    ranked = ranker.rank_listings(client, [_listing("1"), _listing("2")], "criteria")
    assert ranked[0].listing.listing_id == "2"
    assert ranked[0].score == 8
    # The un-parseable one is kept, scored 0, and sorts last.
    assert ranked[-1].listing.listing_id == "1"
    assert ranked[-1].score == 0
    assert "failed" in (ranked[-1].reflection or "").lower()


def test_rank_listings_on_scored_callback() -> None:
    client = _client({"1": '{"score": 5, "reflection": "a. b. c."}'})
    seen: list[tuple[int, int]] = []
    ranker.rank_listings(
        client,
        [_listing("1"), _listing("2")],
        "criteria",
        on_scored=lambda done, total: seen.append((done, total)),
    )
    assert seen == [(1, 2), (2, 2)]
