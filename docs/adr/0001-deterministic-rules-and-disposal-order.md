# ADR 0001: Deterministic classification and disposal order

**Status:** accepted for this lab slice.

## Context
The PRD requires classification, retention, holds, lineage and a verified disposal certificate, with personal data kept no longer than needed. A model-based classifier would be harder to test offline and to explain to an auditor.

## Decision
1. Classification is a fixed, ordered set of pattern rules (Luhn-checked card numbers, national ID pattern, email, phone, internal keywords). Each decision names the rules that matched. A declared label can raise, never lower.
2. A dataset is kept for the shortest period among its item labels (data minimisation). Each dataset stores the schedule version it was retained under.
3. Disposal deletes copies first (derived artifacts), then the edges that point at them, then the source items, and recounts residue inside the same transaction. Any residue rolls the transaction back.
4. Disposal refusals (hold, retention) are audited and returned with a status code. Nothing is deleted on refusal.

## Consequences
- Every decision is reproducible from the text and the schedule version, so tests can pin the behaviour.
- Pattern rules miss sensitive content that matches no pattern. This is documented as a limitation and is a reason to add a reviewed second classifier later.
- Simulated dates exist only for the lab and are recorded on every decision.

## Alternatives considered
- An LLM classifier: rejected for this slice because it needs a paid endpoint and gives non-repeatable labels.
- Soft-deleting rows: rejected because it leaves residue that the PRD requires to be zero.
