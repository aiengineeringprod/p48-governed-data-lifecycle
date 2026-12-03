"""Governance rule: redaction of derived excerpts.

A redacted excerpt is still a derived copy, so it stays inside the lifecycle and is deleted at
disposal. Redaction reduces what the excerpt reveals; it does not exempt the copy from disposal.
"""

from .classification_rules import find_identifiers


def redact(text: str) -> str:
    """Replace every identifier span with a labelled placeholder, keeping the rest of the text."""
    pieces: list[str] = []
    cursor = 0
    for start, end, rule_id in find_identifiers(text):
        # Keywords describe the content; only identifiers are redacted.
        if start < cursor or rule_id == "R5-INTERNAL-KEYWORD":
            continue
        pieces.append(text[cursor:start])
        pieces.append(f"[REDACTED:{rule_id}]")
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def excerpt(text: str, limit: int = 120) -> str:
    """Short preview returned by the API. It is always redacted first."""
    cleaned = redact(text)
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 3] + "..."
