"""Unit tests: classification rules and redaction. Pure functions, no database."""

from app.governance.classification_rules import decide, detect, find_identifiers, luhn_valid
from app.governance.redaction import excerpt, redact


def test_email_is_confidential_by_rule_r3():
    result = detect("Write to priya.n@example.com today")
    assert result.label == "confidential"
    assert result.matched_rules == ("R3-EMAIL",)


def test_luhn_valid_card_is_restricted_and_invalid_card_is_not():
    assert luhn_valid("4111111111111111") is True
    assert luhn_valid("4111111111111112") is False
    assert detect("card 4111 1111 1111 1111").label == "restricted"
    assert "R1-PAYMENT-CARD" in detect("card 4111-1111-1111-1111").matched_rules
    assert detect("reference 4111 1111 1111 1112").label == "public"


def test_card_length_boundaries_thirteen_is_card_twelve_is_not():
    # 4222222222222 is a well-known 13 digit Luhn-valid test number.
    assert luhn_valid("4222222222222") is True
    assert detect("ref 4222222222222").label == "restricted"
    # 12 digits is below the card minimum, so no card rule fires (it may still look like a phone number).
    assert "R1-PAYMENT-CARD" not in detect("ref 422222222222").matched_rules


def test_national_id_is_restricted_and_not_double_counted_as_phone():
    identifiers = find_identifiers("SSN 123-45-6789 on file")
    assert [rule for _, _, rule in identifiers] == ["R2-NATIONAL-ID"]
    assert detect("SSN 123-45-6789").label == "restricted"


def test_phone_requires_nine_to_fifteen_digits():
    assert detect("call +44 20 7946 0958").label == "confidential"
    assert detect("extension 2026").label == "public"
    assert detect("order 2026-12-03").label == "public"


def test_internal_keywords_are_whole_word_matches():
    assert detect("Q3 roadmap for pricing").label == "internal"
    assert detect("Internal only: headcount plan").label == "internal"
    assert detect("roadmapping is a verb here").label == "public"


def test_no_pattern_means_public_with_no_rules():
    result = detect("Thanks for the quick reply about the invoice.")
    assert result.label == "public"
    assert result.matched_rules == ()


def test_highest_label_wins_when_several_rules_match():
    result = detect("salary note for priya.n@example.com, card 4111 1111 1111 1111")
    assert result.label == "restricted"
    assert set(result.matched_rules) >= {"R1-PAYMENT-CARD", "R3-EMAIL", "R5-INTERNAL-KEYWORD"}


def test_declared_label_cannot_lower_the_detected_label():
    decision = decide("card 4111 1111 1111 1111 for the plan", declared="public")
    assert decision.label == "restricted"
    assert decision.detected == "restricted"
    assert "lower than detected" in decision.reason


def test_declared_label_can_raise_the_label():
    decision = decide("Thanks for the reply", declared="confidential")
    assert decision.label == "confidential"
    assert "raised" in decision.reason


def test_declared_label_equal_to_detected_is_recorded_as_match():
    decision = decide("Q3 roadmap", declared="internal")
    assert decision.label == "internal"
    assert decision.reason == "declared label matches detection"


def test_redact_replaces_identifiers_and_keeps_other_text():
    text = "Mail priya.n@example.com, card 4111 1111 1111 1111, ssn 123-45-6789."
    redacted = redact(text)
    assert "priya.n@example.com" not in redacted
    assert "4111 1111 1111 1111" not in redacted
    assert "123-45-6789" not in redacted
    assert "[REDACTED:R3-EMAIL]" in redacted
    assert "[REDACTED:R1-PAYMENT-CARD]" in redacted
    assert redacted.startswith("Mail ") and redacted.endswith(".")


def test_excerpt_is_redacted_and_truncated_to_the_limit():
    long_text = "a" * 300 + " priya.n@example.com"
    preview = excerpt(long_text, limit=120)
    assert len(preview) == 120
    assert preview.endswith("...")
    assert "priya" not in preview


def test_keywords_are_not_redacted_but_identifiers_are():
    redacted = redact("Q3 roadmap for priya.n@example.com")
    assert "roadmap" in redacted
    assert "[REDACTED:R3-EMAIL]" in redacted
