"""Governance rule: sensitivity classification.

Rules are deterministic and ordered by severity. A text gets the highest label of every rule it
matches, and public when nothing matches. A label supplied by the source system can raise the
label but never lower it: a source that declares "public" for a text with a card number still
gets "restricted", and the reason records that the declaration was overridden.
"""

import re
from dataclasses import dataclass

from ..contracts import LABEL_RANK, Label


@dataclass(frozen=True)
class Rule:
    id: str
    label: Label
    description: str
    evidence: str


RULES: tuple[Rule, ...] = (
    Rule(
        id="R1-PAYMENT-CARD",
        label="restricted",
        description="A 13 to 19 digit number that passes the Luhn check is a payment card number.",
        evidence="Digit groups with optional spaces or hyphens, Luhn-valid.",
    ),
    Rule(
        id="R2-NATIONAL-ID",
        label="restricted",
        description="A nine digit national identifier written as 000-00-0000.",
        evidence="Pattern ddd-dd-dddd, not part of a longer number.",
    ),
    Rule(
        id="R3-EMAIL",
        label="confidential",
        description="An email address identifies a person directly.",
        evidence="local@domain.tld with a two letter or longer top-level domain.",
    ),
    Rule(
        id="R4-PHONE",
        label="confidential",
        description="A telephone number with 9 to 15 digits identifies a person.",
        evidence="Optional plus sign, digits with spaces or hyphens. Spans already matched by R1 or R2 are ignored.",
    ),
    Rule(
        id="R5-INTERNAL-KEYWORD",
        label="internal",
        description="Words that mark unreleased or internal business material.",
        evidence="Whole-word match of: internal only, roadmap, salary, unreleased, headcount.",
    ),
)

RULE_BY_ID: dict[str, Rule] = {rule.id: rule for rule in RULES}

_LUHN_CANDIDATE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_NATIONAL_ID = re.compile(r"(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<![\w+])\+?\d[\d -]{7,18}\d(?!\w)")
_KEYWORDS = re.compile(r"\b(?:internal only|roadmap|salary|unreleased|headcount)\b", re.IGNORECASE)


def luhn_valid(digits: str) -> bool:
    """Luhn checksum over a string of decimal digits."""
    if not digits.isdigit():
        return False
    total = 0
    parity = len(digits) % 2
    for index, char in enumerate(digits):
        value = int(char)
        if index % 2 == parity:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def find_identifiers(text: str) -> list[tuple[int, int, str]]:
    """Return (start, end, rule_id) for every identifier span, card and ID spans first.

    Phone matches that overlap a card or national ID span are dropped, so one number is
    counted once and redacted once.
    """
    spans: list[tuple[int, int, str]] = []
    for match in _LUHN_CANDIDATE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and luhn_valid(digits):
            spans.append((match.start(), match.end(), "R1-PAYMENT-CARD"))
    for match in _NATIONAL_ID.finditer(text):
        spans.append((match.start(), match.end(), "R2-NATIONAL-ID"))
    strong = [(start, end) for start, end, _ in spans]

    def overlaps_strong(start: int, end: int) -> bool:
        return any(start < s_end and s_start < end for s_start, s_end in strong)

    for match in _PHONE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if 9 <= len(digits) <= 15 and not overlaps_strong(match.start(), match.end()):
            spans.append((match.start(), match.end(), "R4-PHONE"))
    for match in _EMAIL.finditer(text):
        spans.append((match.start(), match.end(), "R3-EMAIL"))
    for match in _KEYWORDS.finditer(text):
        spans.append((match.start(), match.end(), "R5-INTERNAL-KEYWORD"))
    return sorted(spans)


@dataclass(frozen=True)
class Detection:
    label: Label
    matched_rules: tuple[str, ...]


def detect(text: str) -> Detection:
    """Detected label is the highest label among matched rules, or public."""
    rule_ids = sorted({rule_id for _, _, rule_id in find_identifiers(text)})
    label: Label = "public"
    for rule_id in rule_ids:
        candidate = RULE_BY_ID[rule_id].label
        if LABEL_RANK[candidate] > LABEL_RANK[label]:
            label = candidate
    return Detection(label=label, matched_rules=tuple(rule_ids))


@dataclass(frozen=True)
class Decision:
    label: Label
    detected: Label
    matched_rules: tuple[str, ...]
    reason: str


def decide(text: str, declared: Label | None) -> Decision:
    """Combine the detected label with an optional source declaration. Never lowers the label."""
    detection = detect(text)
    detected = detection.label
    if declared is None:
        reason = "detected by rules" if detection.matched_rules else "no sensitive pattern found"
        return Decision(detected, detected, detection.matched_rules, reason)
    if LABEL_RANK[declared] >= LABEL_RANK[detected]:
        reason = (
            "declared label matches detection"
            if declared == detected
            else "declared label raised the detected label"
        )
        return Decision(declared, detected, detection.matched_rules, reason)
    return Decision(
        detected,
        detected,
        detection.matched_rules,
        "declared label was lower than detected; detected label kept",
    )


def highest_label(labels: list[Label]) -> Label | None:
    """Most sensitive label in the list, or None for an empty list."""
    if not labels:
        return None
    return max(labels, key=lambda label: LABEL_RANK[label])
