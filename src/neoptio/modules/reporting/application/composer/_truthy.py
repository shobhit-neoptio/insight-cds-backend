"""Single source of truth for boolean response interpretation (v1.1.0).

In v1.1.0 every screening response carries an integer ``score`` authored
into the question's ``responses[answer].score`` cell. We treat
``score >= 1`` as a positive ("Yes") answer and ``score == 0`` as
negative ("No"). The string-based fallbacks are retained only for
defensive use against legacy snapshot rows; they are never the primary
signal in v1.1.0.
"""

from __future__ import annotations

_YES_TOKENS: frozenset[str] = frozenset(
    {"true", "yes", "1", "y", "present", "positive"}
)
_NO_TOKENS: frozenset[str] = frozenset(
    {"false", "no", "0", "n", "absent", "negative"}
)


def is_yes(answer: str | None, score: int | None = None) -> bool:
    """Return True when the response reads as positive.

    Prefers the integer score when available (``>= 1``); falls back to a
    string-token match against the raw answer.
    """
    if isinstance(score, int):
        return score >= 1
    raw = (answer or "").strip().casefold()
    return raw in _YES_TOKENS


def is_no(answer: str | None, score: int | None = None) -> bool:
    """Return True when the response reads as negative."""
    if isinstance(score, int):
        return score == 0
    raw = (answer or "").strip().casefold()
    return raw in _NO_TOKENS


__all__ = ["is_yes", "is_no"]
